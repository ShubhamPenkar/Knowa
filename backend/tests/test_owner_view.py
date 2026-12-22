"""What a business owner sees: plain findings, a careful guess at who left, the home page."""

import numpy as np
import pandas as pd
import pytest

from app.insights.findings import find, readable, signs
from app.insights.who_left import guess


@pytest.mark.parametrize(
    "name,answers,left",
    [
        ("Churn", ["Yes", "No"], "Yes"),
        ("left", ["No", "Yes"], "Yes"),
        ("is_active", [1, 0], "0"),
        ("Exited", [1.0, 0.0], "1.0"),
        ("Status", ["Active", "Cancelled", "Paused"], "Cancelled"),
        ("renewed", ["yes", "no"], "no"),
    ],
)
def test_finds_who_left(name, answers, left):
    df = pd.DataFrame({"fee": [10, 20, 30] * 20, name: (answers * 60)[:60]})
    found = guess(df)
    assert (found["column"], found["left"]) == (name, left)


@pytest.mark.parametrize(
    "columns",
    [
        {"yearly_value": [588, 468, 708, 348]},
        {"days_left": [1, 2, 3, 4]},
        {"seats_left": [0, 1, 0, 1]},
        {"status": ["Gold", "Silver", "Gold", "Bronze"]},
        {"cancel_reason": ["Price", "Moved", "Price", "Other"]},
    ],
)
def test_asks_instead_of_guessing(columns):
    assert guess(pd.DataFrame(columns))["column"] is None


def sample(n=2000):
    rng = np.random.default_rng(3)
    plan = rng.choice(["Monthly", "Yearly"], n)
    visits = rng.integers(0, 20, n)
    y = pd.Series((rng.random(n) < 0.1 + 0.4 * (plan == "Monthly") * (visits < 10)).astype(int))
    df = pd.DataFrame(
        {"plan": plan, "planCopy": plan, "visits": visits, "noise": rng.normal(size=n)}
    )
    return df, y


def test_findings_are_real_counts_said_once():
    df, y = sample()
    found = {f["column"]: f for f in find(df, y, df.columns)}
    assert "noise" not in found
    assert len({"plan", "planCopy"} & set(found)) == 1
    plan = found.get("plan") or found["planCopy"]
    assert plan["highest"]["text"] == "Monthly"
    assert plan["highest"]["rate"] == pytest.approx(y[df.plan == "Monthly"].mean(), abs=1e-4)
    # Small groups are too shaky to show
    assert find(df.head(40), y.head(40), df.columns) == []


def test_signs_match_the_customer():
    df, y = sample()
    found = find(df, y, ["plan", "visits"])
    assert any(s.startswith("Plan: Monthly") for s in signs({"plan": "Monthly", "visits": 1}, found))
    assert signs({"plan": "Yearly", "visits": 19}, found) == []
    assert signs({"plan": None}, found) == []
    # The detail behind the suggested action comes first, even if it isn't a finding
    assert signs({"plan": "Monthly", "complaints": 1.0}, found, first=["complaints"])[0] == "Complaints: 1"


def test_column_names_are_readable():
    assert readable("MonthlyCharges") == "Monthly charges"
    assert readable("visits_per_month") == "Visits per month"


def test_home_page_story(api):
    api.signup("story")
    df, y = sample(600)
    df = df.drop(columns="planCopy").assign(
        customer_id=[f"C{i}" for i in range(600)], left=y.map({1: "Yes", 0: "No"})
    )
    data = api.upload("/datasets", df, name="members")
    found = api.call("GET", f"/datasets/{data['id']}/who-left")
    assert (found["column"], found["left"]) == ("left", "Yes")
    project = api.call(
        "POST",
        "/projects",
        json={
            "name": "members",
            "dataset_id": data["id"],
            "target_column": "left",
            "target_positive_label": "Yes",
            "target_description": "churn",
            "feature_columns": [c for c in df if c != "left"],
        },
    )
    path = f"/projects/{project['id']}"
    assert api.call("GET", f"{path}/story")["supported"] is False
    api.call("POST", f"{path}/train")
    story = api.call("GET", f"{path}/story")
    assert (story["customers"], story["had_outcome"]) == (600, int(y.sum()))
    assert story["words"] == {"past": "left", "present": "leave"}
    assert story["findings"] and story["top_fifth"]["n"] > 0

    run = api.upload(f"{path}/lists", df.drop(columns="left"), id_column="customer_id")
    page = api.call("GET", f"{path}/lists/{run['id']}/customers?arm=treat")
    assert any(c["signs"] for c in page["customers"])

    # One customer, from the list to a closed follow-up
    chosen = next(c for c in page["customers"] if c["signs"])
    url = f"{path}/customers/{chosen['prediction_id']}"
    one = api.call("GET", url)
    assert one["entity_id"] == chosen["entity_id"]
    assert [f"{r['label']}: {r['value']}" for r in one["reasons"]][:3] == chosen["signs"]
    assert one["follow_up"] is None
    api.call(
        "POST",
        f"{path}/lists/{run['id']}/follow-ups",
        json={"prediction_ids": [chosen["prediction_id"]]},
    )
    follow_up = api.call("GET", url)["follow_up"]
    assert follow_up["open"]
    api.call(
        "POST",
        f"{path}/decisions/{follow_up['id']}/check-in",
        json={"actual_outcome": "negative", "close": True, "notes": "Happy again"},
    )
    after = api.call("GET", url)
    assert after["actual_outcome"] == "negative"
    assert not after["follow_up"]["open"] and "Happy again" in after["follow_up"]["notes"]

    api.signup("stranger")
    api.call("GET", url, 404)
    api.call("GET", f"{path}/story", 404)
