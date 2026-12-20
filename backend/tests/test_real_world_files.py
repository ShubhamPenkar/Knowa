"""Problems first seen when running real churn and marketing files."""

import numpy as np
import pandas as pd
import pytest

from app.ml.dataset_profiler import is_likely_leakage_column
from app.ml.giveaway import giveaway_columns
from app.recommendations.action_catalog import _number
from app.services.dataset_service import blank_out_spaces
from app.services.project.lifecycle import infer_direction


def test_a_space_counts_as_blank():
    df = blank_out_spaces(
        pd.DataFrame({"total": ["29.85", " ", "10"], "plan": ["a", "  ", "b"], "ok": ["x", "y", "z"]})
    )
    assert df["total"].dtype == float and df["total"].isna().tolist() == [False, True, False]
    assert df["plan"].isna().tolist() == [False, True, False]
    assert df["ok"].tolist() == ["x", "y", "z"]


@pytest.mark.parametrize(
    "raw,expected",
    [(" ", None), ("", None), ("n/a", None), (None, None), (float("nan"), None), ("$1,200.50", 1200.5), (7, 7.0)],
)
def test_rules_read_messy_numbers(raw, expected):
    assert _number({"TotalCharges": raw}, "total_charges") == expected


def test_a_list_with_blank_amounts_can_be_scored(api):
    api.signup("blanks")
    rng = np.random.default_rng(0)
    n = 400
    tenure = rng.integers(0, 60, n)
    df = pd.DataFrame(
        {
            "customerID": [f"C{i:04d}" for i in range(n)],
            "tenure": tenure,
            "MonthlyCharges": rng.uniform(20, 110, n).round(2),
            "Contract": rng.choice(["Month-to-month", "One year"], n),
            "Churn": np.where(rng.random(n) < 1 / (1 + np.exp(tenure / 12 - 2)), "Yes", "No"),
        }
    )
    total = (df.tenure * df.MonthlyCharges).round(2).astype(str)
    df["TotalCharges"] = total.mask(df.tenure == 0, " ")
    df.loc[0, "TotalCharges"] = " "
    dataset = api.upload("/datasets", df, name="telco")
    project = api.call(
        "POST",
        "/projects",
        json={
            "name": "telco",
            "dataset_id": dataset["id"],
            "target_column": "Churn",
            "target_positive_label": "Yes",
            "feature_columns": ["tenure", "MonthlyCharges", "Contract", "TotalCharges"],
        },
    )
    api.call("POST", f"/projects/{project['id']}/train")
    run = api.upload(
        f"/projects/{project['id']}/lists", df.drop(columns="Churn"), id_column="customerID"
    )
    assert run["n_scored"] == n

    # Values too small to cover any action leave an empty list, which needs a reason
    pennies = df.drop(columns="Churn").assign(customerID=[f"P{i}" for i in range(n)], worth=0.01)
    run = api.upload(
        f"/projects/{project['id']}/lists", pennies, id_column="customerID", value_column="worth"
    )
    assert run["groups"]["treat"]["customers"] == 0
    assert any("Nobody is worth contacting" in w for w in run["warnings"])


def test_one_column_far_ahead_is_questioned():
    rng = np.random.default_rng(1)
    y = pd.Series(rng.integers(0, 2, 1500))
    X = pd.DataFrame({f"x{i}": y * 0.5 + rng.normal(size=1500) for i in range(4)})
    assert giveaway_columns(X, y) == []
    X["duration"] = y * 1.6 + rng.normal(size=1500)
    assert [g["column"] for g in giveaway_columns(X, y)] == ["duration"]


def test_names_are_not_misread():
    assert not is_likely_leakage_column("poutcome")
    assert is_likely_leakage_column("outcome") and is_likely_leakage_column("final_outcome")
    assert infer_direction("bank", "deposit", "outcome", "yes") == "encourage"
    assert infer_direction("bank", "default", "outcome", "yes") == "prevent"
