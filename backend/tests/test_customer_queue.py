"""Upload customers, act on them, log outcomes, measure lift, retrain."""

import numpy as np
import pytest

from app.db.models import ProjectPrediction, TrainedModel
from scripts.sample_data import FEATURES, make_customers, with_outcomes

N_LIVE = 1500


@pytest.fixture(scope="module")
def world(api):
    api.signup()
    history, risk = make_customers(1500, seed=1)
    dataset = api.upload("/datasets", with_outcomes(history, risk, 1), name="History")
    project = api.call(
        "POST",
        "/projects",
        json={
            "name": "Cancellations",
            "dataset_id": dataset["id"],
            "target_column": "cancelled",
            "target_positive_label": "Yes",
            "target_description": "cancelling",
            "feature_columns": [*FEATURES, "age"],
        },
    )
    api.call("POST", f"/projects/{project['id']}/train")
    live, live_risk = make_customers(N_LIVE, seed=2, first_id=50_000, drift=1.0)
    path = f"/projects/{project['id']}"
    run = api.upload(
        f"{path}/lists",
        live,
        id_column="customer_id",
        value_column="yearly_value",
        name="January",
        holdout_fraction="0.5",
    )
    return {"path": path, "run": run, "live": live, "risk": live_risk}


def rows(api, world, arm, limit=200):
    out, offset = [], 0
    while True:
        page = api.call(
            "GET",
            f"{world['path']}/lists/{world['run']['id']}/customers",
            params={"arm": arm, "limit": limit, "offset": offset},
        )
        out += page["customers"]
        offset += limit
        if offset >= page["total"]:
            return out


def test_training_reports_honest_evaluation(api, world):
    model = api.call("GET", world["path"])["active_model"]
    evaluation = model["evaluation"]
    assert evaluation["useful"] is True
    assert evaluation["calibration_error"] < 0.1
    assert evaluation["excluded_sensitive"] == ["age"]
    # Age is left out of training but still checked for unequal treatment
    assert [f["attribute"] for f in evaluation["fairness"]] == ["age"]


def test_groups_are_split_as_asked(world):
    groups = world["run"]["groups"]
    assert sum(g["customers"] for g in groups.values()) == N_LIVE
    assert abs(groups["treat"]["customers"] - groups["holdout"]["customers"]) <= 1
    assert groups["treat"]["customers"] > 50


def test_queue_is_ranked_by_expected_net_value(api, world):
    queue = rows(api, world, "treat")
    nets = [c["expected_net_value"] for c in queue]
    assert nets == sorted(nets, reverse=True)
    assert all(n > 0 for n in nets)
    assert all(c["action_code"] not in ("discount_10", "monitor_only") for c in queue)


def test_opening_a_list_customer_explains_them(api, world):
    customer = rows(api, world, "treat")[0]
    case = api.call("GET", f"{world['path']}/predictions/{customer['prediction_id']}")
    assert case["arm"] == "treat"
    assert case["explanations"]["drivers"]
    assert case["recommendations"]


def test_holdout_customers_are_protected(api, world):
    held = rows(api, world, "holdout")[0]
    body = {"action_code": "personal_outreach", "prediction_id": held["prediction_id"]}
    error = api.call("POST", f"{world['path']}/decisions", 409, json=body)
    assert error["detail"]["code"] == "holdout"
    done = api.call(
        "POST",
        f"{world['path']}/lists/{world['run']['id']}/follow-ups",
        json={"prediction_ids": [held["prediction_id"]]},
    )
    assert done == {"created": 0, "skipped": 1, "prediction_ids": []}


def test_bulk_follow_ups_do_not_repeat(api, world):
    url = f"{world['path']}/lists/{world['run']['id']}/follow-ups"
    assert api.call("POST", url, json={"top_n": 10})["created"] == 10
    treated = rows(api, world, "treat")
    assert [bool(c["follow_up"]) for c in treated[:12]] == [True] * 10 + [False] * 2
    again = api.call("POST", url, json={"prediction_ids": [treated[0]["prediction_id"]]})
    assert again["created"] == 0


def test_second_list_keeps_customers_in_their_group(api, world):
    before = {c["entity_id"]: c["arm"] for a in ("treat", "holdout") for c in rows(api, world, a)}
    second = api.upload(
        f"{world['path']}/lists", world["live"], id_column="customer_id", name="Again"
    )
    with api.Session() as db:
        again = db.query(ProjectPrediction).filter_by(scoring_run_id=second["id"]).all()
    carried = [p for p in again if p.entity_id in before]
    assert {p.entity_id: p.arm for p in carried} == before
    assert not any(p.newly_randomized for p in carried)
    world["second"] = second


def test_outcomes_give_lift_and_then_a_better_model(api, world):
    """Contact really halves the risk here, so the app should find that out."""
    arms = {c["entity_id"]: c["arm"] for a in ("treat", "holdout") for c in rows(api, world, a)}
    treated = world["live"]["customer_id"].map(arms).eq("treat").to_numpy()
    risk = np.where(treated, world["risk"] * 0.4, world["risk"])
    outcomes = with_outcomes(world["live"], risk, 3)[["customer_id", "cancelled"]]
    url = f"{world['path']}/lists/{world['run']['id']}/outcomes"
    result = api.upload(url, outcomes, id_column="customer_id", outcome_column="cancelled")
    assert result["matched"] == N_LIVE
    assert result["follow_ups_closed"] == 10

    report = api.call("GET", f"{world['path']}/results")
    overall = report["overall"]
    assert overall["verdict"] == "works"
    assert overall["low"] < overall["lift"] < overall["high"]
    # Carried-over customers count once, on the list that first assigned them
    for run in (world["run"], world["second"]):
        part = api.call("GET", f"{world['path']}/results", params={"list_id": run["id"]})
        assert part["customers_so_far"] == (len(arms) if run is world["run"] else N_LIVE - len(arms))

    status = api.call("GET", f"{world['path']}/retraining")
    assert status["ready"]
    # Contacted customers are not evidence of natural risk
    assert status["usable_outcomes"] <= N_LIVE - treated.sum()
    verdict = api.call("POST", f"{world['path']}/retraining")
    # The live customers behave differently from the history, so new data should win
    assert verdict["promoted"] is True
    assert verdict["challenger_brier"] < verdict["champion_brier"]
    with api.Session() as db:
        active = db.query(TrainedModel).filter_by(is_active=True).all()
        assert [m.version for m in active] == [verdict["challenger_version"]]
    assert not api.call("GET", f"{world['path']}/retraining")["ready"]
    api.call("POST", f"{world['path']}/retraining", 400)


def test_bad_files_are_explained(api, world):
    url = f"{world['path']}/lists"
    error = api.upload(url, world["live"].drop(columns=["plan"]), 400, id_column="customer_id")
    assert "plan" in error["detail"]
    messy = world["live"].head(20).copy()
    messy["customer_id"] = [f"N{i}" for i in range(20)]
    messy.loc[1, "customer_id"] = "N0"
    messy.loc[2, "customer_id"] = None
    messy.loc[3, FEATURES] = None
    run = api.upload(url, messy, id_column="customer_id")
    assert (run["n_scored"], run["n_skipped"]) == (17, 3)
    assert len(run["warnings"]) == 3


def test_other_organisations_see_nothing(api, world):
    mine = api.headers
    try:
        api.signup("rival")
        api.call("GET", f"{world['path']}/results", 404)
        api.call("GET", f"{world['path']}/lists/{world['run']['id']}/customers", 404)
    finally:
        api.headers = mine


def test_blank_fields_can_be_shown(api, world):
    """Past records and file previews with gaps used to fail: NaN isn't valid JSON."""
    past = api.call("GET", f"{world['path']}/test-data", params={"limit": 200})["rows"]
    assert any(v is None for row in past for v in row.values())


def test_results_say_when_the_plan_was_not_followed(api, world):
    """Ten follow-ups can't explain a difference across a whole list."""
    report = api.call(
        "GET", f"{world['path']}/results", params={"list_id": world["run"]["id"]}
    )
    assert any(w.startswith("Only 10 of") for w in report["overall"]["warnings"])
