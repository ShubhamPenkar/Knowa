"""What Knowa knows because it remembers: who changed, and whether warnings came true."""

import uuid
from datetime import timedelta

import numpy as np
import pytest

from app.db.models import ProjectPrediction, ScoringRun
from app.insights.changes import clocks, differences
from tests.test_owner_view import sample
from tests.test_routine import _age_lists, gym, sheet  # noqa: F401  (fixtures)

LINK = {"source_url": "https://x.example/s.csv", "id_column": "member"}


def risks(api, run_id):
    with api.Session() as db:
        return {p.entity_id: p.probability for p in db.query(ProjectPrediction).filter_by(scoring_run_id=run_id)}


def test_things_that_tick_for_everyone_are_not_changes():
    pairs = [({"months": i, "visits": 9}, {"months": i + 1, "visits": 2 if i == 3 else 9}) for i in range(30)]
    assert clocks(pairs) == {"months"}
    changed = differences(*pairs[3], first=["visits"], skip={"months"})
    assert changed == [{"label": "Visits", "before": "9", "now": "2"}]
    # The same value read as text from a sheet is not a change
    assert differences({"fee": 30.0, "plan": "A"}, {"fee": "30", "plan": "A"}, first=[], skip=set()) == []


def test_someone_who_changes_is_noticed(api, gym, sheet):  # noqa: F811
    path, df = gym["path"], gym["df"].assign(left="No").reset_index(drop=True)
    sheet["df"] = df
    api.call("PUT", f"{path}/routine", json=LINK)
    first = api.call("POST", f"{path}/routine/sync", json={})
    assert api.call("GET", f"{path}/briefing")["worse"]["total"] == 0

    # Nothing changed: every score stays the same, week after week
    _age_lists(api, 7)
    second = api.call("POST", f"{path}/routine/sync", json={})
    a, b = risks(api, first["new_list"]["id"]), risks(api, second["new_list"]["id"])
    assert all(np.isclose(a[m], b[m]) for m in a)

    # Monthly members who came often stop coming. Most were in the training file,
    # whose scores used to be frozen however much the person changed.
    fell = df.index[(df["plan"] == "Monthly") & (df["visits"] >= 14)]
    _age_lists(api, 7)
    changed = df.copy()
    changed.loc[fell, "visits"] = 1
    sheet["df"] = changed
    third = api.call("POST", f"{path}/routine/sync", json={})
    c = risks(api, third["new_list"]["id"])
    members = df.loc[fell, "member"]
    assert np.mean([c[m] - b[m] for m in members]) > 0.2
    assert np.mean([c[m] > b[m] for m in members]) > 0.95

    worse = api.call("GET", f"{path}/briefing")["worse"]
    assert 0 < worse["total"] <= len(fell) and len(worse["customers"]) <= 20
    assert {x["entity_id"] for x in worse["customers"]} <= set(members)
    assert all(x["changed"][0]["label"] == "Visits" and x["changed"][0]["now"] == "1" for x in worse["customers"])
    with api.Session() as db:  # nobody left alone for comparison is named
        ids = [x["prediction_id"] for x in worse["customers"]]
        assert db.query(ProjectPrediction).filter(ProjectPrediction.id.in_(ids), ProjectPrediction.arm == "holdout").count() == 0


def test_warnings_are_checked_against_what_happened(api, gym):  # noqa: F811
    path = gym["path"]
    run = api.call("POST", f"{path}/lists/from-first-file", json={"capacity": 20})
    assert api.call("GET", f"{path}/track-record") is None

    def settle(outcome):
        with api.Session() as db:
            rows = db.query(ProjectPrediction).filter_by(scoring_run_id=run["id"]).order_by(ProjectPrediction.probability.desc()).all()
            for i, r in enumerate(rows):
                r.actual_outcome = outcome(i, len(rows))
            db.commit()

    settle(lambda i, n: "positive" if i < n // 5 else "negative")
    assert api.call("GET", f"{path}/track-record") is None  # not finished yet
    with api.Session() as db:
        db.get(ScoringRun, run["id"]).created_at -= timedelta(days=61)
        db.commit()
    record = api.call("GET", f"{path}/track-record")
    assert record["verdict"] == "right" and record["riskiest"] > 0.9 and record["rest"] < 0.05
    # It admits being wrong
    settle(lambda i, n: "positive" if i > n * 0.9 else "negative")
    assert api.call("GET", f"{path}/track-record")["verdict"] == "wrong"
    # A gap that could be luck is not worth telling anyone
    settle(lambda i, n: "positive" if i % 9 == 0 or i == 1 else "negative")
    assert api.call("GET", f"{path}/track-record") is None
    # Leavers are recorded first; judging before the stayers are in would mislead
    settle(lambda i, n: "positive" if i < n // 5 else None)
    assert api.call("GET", f"{path}/track-record") is None


@pytest.fixture
def late(api):
    api.signup(f"late-{uuid.uuid4().hex[:8]}")
    df, y = sample(600)
    df = df.drop(columns="planCopy").assign(member=[f"M{i}" for i in range(600)], late=y.map({1: "Yes", 0: "No"}))
    data = api.upload("/datasets", df, name="bills")
    project = api.call(
        "POST", "/projects",
        json={
            "name": "bills", "dataset_id": data["id"], "target_column": "late",
            "target_positive_label": "Yes", "target_description": "late payment",
            "outcome_direction": "prevent", "feature_columns": ["plan", "visits", "noise"],
        },
    )
    path = f"/projects/{project['id']}"
    api.call("POST", f"{path}/train")
    return path, df


def test_someone_who_paid_late_before_stays_on_the_list(api, late, sheet):  # noqa: F811
    path, df = late
    n_late = int((df["late"] == "Yes").sum())
    assert api.call("GET", f"{path}/first-file")["still_customers"] == 600
    run = api.call("POST", f"{path}/lists/from-first-file", json={})
    assert run["n_scored"] == 600
    assert any(f"{n_late:,} of these customers paid late before" in w for w in run["warnings"])
    page = api.call("GET", f"{path}/lists/{run['id']}/customers?arm=treat&limit=200")["customers"]
    was_late = set(df.loc[df["late"] == "Yes", "member"])
    assert any(c["entity_id"] in was_late for c in page)
    assert all((c["signs"][:1] == ["Paid late before"]) == (c["entity_id"] in was_late) for c in page)

    # An old late payment still in the sheet isn't a new one. A fresh one is.
    fresh = df.loc[df["late"] == "No", "member"].iloc[0]
    sheet["df"] = df.assign(late=[("yes" if m == fresh or v == "Yes" else "No") for m, v in zip(df["member"], df["late"])])
    api.call("PUT", f"{path}/routine", json=LINK)
    result = api.call("POST", f"{path}/routine/sync", json={"new_list": True})
    assert result["left"] == 1 and result["current_customers"] == 600


def test_rounding_noise_never_moves_a_risk():
    from app.ml.probability_calibration import ProbabilityCalibrator

    rng = np.random.default_rng(1)
    raw = rng.random(300)
    calibrator = ProbabilityCalibrator(method="venn_abers").fit((rng.random(300) < raw).astype(int), raw)
    for noise in (3e-16, -3e-16):
        assert np.allclose(calibrator.transform(raw), calibrator.transform(raw + noise))
