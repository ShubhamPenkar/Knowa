"""Suggested comparisons of a yes/no column must give a rate, however yes and no are written."""

import pandas as pd
import pytest

from app.insights.who_left import what_happened
from app.ml.dynamic_intelligence import AnalysisExecutionEngine, DynamicInsightEngine

OPP = {"id": "o", "analysis_type": "comparative", "title": "Churn Rate by Partner", "secondary_column": "Partner"}


def compare(column, yes, no, size=100):
    df = pd.DataFrame({
        column: [yes] * (size * 2 // 5) + [no] * (size * 3 // 5) + [yes] * (size // 10) + [no] * (size * 9 // 10),
        "Partner": ["No"] * size + ["Yes"] * size,
    })
    return AnalysisExecutionEngine.execute_analysis({**OPP, "primary_column": column}, df)


@pytest.mark.parametrize("column,yes,no", [
    ("Churn", "Yes", "No"),
    ("churn", "Churned", "Stayed"),
    ("Exited", 1, 0),
    ("Exited", 1.0, 0.0),
    ("left", True, False),
    ("status", "Cancelled", "Active"),
])
def test_rates_are_right_however_yes_is_written(column, yes, no):
    stats = compare(column, yes, no)["summary_stats"]
    assert stats["is_target_rate"]
    assert (stats["top_segment"], stats["top_segment_value"]) == ("No", 40.0)
    assert (stats["bottom_segment"], stats["bottom_segment_value"]) == ("Yes", 10.0)
    assert stats["overall_rate_pct"] == 25.0


def test_more_churn_is_never_called_outperforming():
    [insight] = DynamicInsightEngine.generate_insights_from_analysis(compare("Churn", "Yes", "No"))
    assert insight["title"] == "Churn is 4.0x higher when Partner is 'No' than 'Yes'"


def test_a_handful_of_people_is_not_a_finding():
    assert DynamicInsightEngine.generate_insights_from_analysis(compare("Churn", "Yes", "No", size=10)) == []


def test_the_biggest_gap_is_found_and_kept(api):
    api.signup("gaps")
    n = 600
    df = pd.DataFrame({f"extra_{i}": [["a", "b"][(r >> i) & 1] for r in range(n)] for i in range(7)})
    df["First name"] = [["Asha", "Ben", "Chloe"][r % 3] for r in range(n)]
    df["contract"] = ["monthly"] * 300 + ["yearly"] * 300
    df["Churn"] = ["Yes"] * 150 + ["No"] * 150 + ["Yes"] * 15 + ["No"] * 285
    path = f"/datasets/{api.upload('/datasets', df, name='c')['id']}"

    top = api.call("GET", f"{path}/insights")["top_insights"]
    assert top[0]["title"] == "Churn is 10.0x higher when contract is 'monthly' than 'yearly'"

    options = api.call("GET", f"{path}/analysis-opportunities")["opportunities"]
    assert not [o for o in options if "First name" in (o["primary_column"], o["secondary_column"])]
    other = next(o for o in options if "Extra 0" in o["title"])
    api.call("POST", f"{path}/analyze", json={"opportunity_ids": [other["id"]], "refresh": True})
    assert api.call("GET", f"{path}/insights")["top_insights"] == top


def test_text_that_is_not_yes_or_no_is_not_guessed():
    assert what_happened(pd.Series(["Gold", "Silver", "Bronze"], name="plan")) is None
    assert compare("notes", "blue", "green")["status"] == "unavailable"
