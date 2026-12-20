"""Rules that keep the model's claims honest."""

import numpy as np
import pandas as pd
import pytest

from app.ml.feature_validation import FeatureValidationError, validate_required_features
from app.ml.sensitive import group_report, is_sensitive
from app.services.project.lifecycle import infer_direction
from app.services.project.training import TrainingMixin, evaluate_probabilities


@pytest.mark.parametrize(
    "name", ["age", "Age", "customer_age", "age_group", "Gender", "SeniorCitizen", "marital_status"]
)
def test_sensitive_columns_are_spotted(name):
    assert is_sensitive(name)


@pytest.mark.parametrize("name", ["account_age_months", "usage", "page_views", "average_spend", "essex_branch"])
def test_ordinary_columns_are_not(name):
    assert not is_sensitive(name)


def test_unequal_treatment_is_flagged():
    rng = np.random.default_rng(0)
    rows = pd.DataFrame({"gender": rng.choice(["f", "m"], 2000)})
    y = rng.integers(0, 2, 2000)
    fair = group_report(rows, y, rng.random(2000) < 0.5)
    unfair = group_report(rows, y, (rows["gender"] == "f").to_numpy())
    assert fair[0]["review"] is False
    assert unfair[0]["review"] is True and unfair[0]["caught_rate_gap"] == 1.0


def test_a_model_that_only_knows_the_average_is_not_useful():
    y = np.random.default_rng(0).random(1000) < 0.3
    flat = evaluate_probabilities(y.astype(int), np.full(1000, 0.3), base_rate=0.3, threshold=0.5)
    assert flat["useful"] is False
    assert flat["calibration_error"] < 0.1


def test_time_split_tests_on_the_newest_rows():
    df = pd.DataFrame({"when": pd.date_range("2025-01-01", periods=100)[::-1].astype(str)})
    project = type("P", (), {"time_column": "when", "problem_type": "binary_classification"})()
    train, calib, test = TrainingMixin._split(None, project, df, pd.Series([0, 1] * 50))
    when = pd.to_datetime(df["when"])
    assert when[train].max() < when[calib].min() <= when[calib].max() < when[test].min()


def test_blank_fields_are_allowed_but_missing_columns_are_not():
    columns = ["a", "b", "c"]
    assert validate_required_features({"a": 1, "b": None, "c": 2}, columns, allow_blank=True) == ["b"]
    for bad in ({"a": 1, "b": 2}, {"a": 1, "b": None, "c": ""}):
        with pytest.raises(FeatureValidationError):
            validate_required_features(bad, columns, allow_blank=True)


@pytest.mark.parametrize(
    "texts,direction",
    [
        (("Customer churn", "Churn"), "prevent"),
        (("Trial conversion", "converted"), "encourage"),
        (("Cancelled subscription", "subscribed"), "prevent"),
        (("Loan default", "status"), "prevent"),
        (("Outcome", "target"), "prevent"),
    ],
)
def test_outcome_direction_is_inferred(texts, direction):
    assert infer_direction(*texts) == direction
