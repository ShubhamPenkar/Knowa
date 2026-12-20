"""The statistics behind "did it work?", checked against known truths."""

import random

import numpy as np
import pytest

from app.ml.lift import Arm, blended_reduction, customers_needed, measure, newcombe, wilson
from app.ml.probability_calibration import ProbabilityCalibrator
from app.services.project.retraining import compare
from app.services.queue_service import assign_arms, clean_id


def test_newcombe_matches_published_example():
    """Newcombe (1998), method 10: 56/70 versus 48/80 gives 0.0524 to 0.3339."""
    diff, low, high = newcombe(treated=Arm(80, 80, 48), holdout=Arm(70, 70, 56))
    assert diff == pytest.approx(0.2)
    assert (low, high) == (pytest.approx(0.0524, abs=1e-4), pytest.approx(0.3339, abs=1e-4))


def test_wilson_handles_extremes():
    assert wilson(0, 0) == (0.0, 1.0)
    assert wilson(0, 20)[0] == 0.0 and 0.1 < wilson(0, 20)[1] < 0.2


def test_verdict_needs_enough_people_in_both_groups():
    assert measure([(Arm(500, 500, 50), Arm(29, 29, 15))]).verdict == "not_enough_data"
    assert measure([(Arm(500, 500, 50), Arm(100, 100, 30))]).verdict == "works"
    assert measure([(Arm(500, 500, 150), Arm(100, 100, 10))]).verdict == "harms"
    assert measure([(Arm(500, 500, 100), Arm(100, 100, 21))]).verdict == "unclear"
    assert measure([]).lift is None


def test_lists_with_different_holdout_shares_are_not_mixed_up():
    """Two lists with no effect at all, but different base rates and shares."""
    easy = (Arm(900, 900, 90), Arm(100, 100, 10))  # 10% leave either way
    hard = (Arm(500, 500, 250), Arm(500, 500, 250))  # 50% leave either way
    assert measure([easy, hard]).lift == pytest.approx(0.0)
    naive = newcombe(easy[0] + hard[0], easy[1] + hard[1])[0]
    assert naive > 0.15


def test_missing_outcomes_raise_a_warning():
    lopsided = measure([(Arm(100, 95, 20), Arm(100, 40, 20))])
    assert "both groups" in lopsided.warnings[0]


def test_intervals_cover_the_truth_about_95_percent_of_the_time():
    rng = np.random.default_rng(0)
    hits = 0
    for _ in range(2000):
        t, h = rng.binomial(400, 0.2), rng.binomial(60, 0.28)
        _, low, high = newcombe(Arm(400, 400, int(t)), Arm(60, 60, int(h)))
        hits += low <= 0.08 <= high
    assert 0.93 < hits / 2000 < 0.98


def test_estimate_moves_from_assumption_to_evidence():
    def blend(n):
        t, h = Arm(n, n, int(0.3 * n)), Arm(n, n, int(0.3 * n))
        return blended_reduction(0.2, t, h, 0.3, 0.0)

    assert blended_reduction(0.2, Arm(), Arm(), 0.3, None) == 0.2
    assert 0.2 > blend(50) > blend(500) > blend(20_000) >= 0.0
    assert blend(20_000) < 0.02


def test_sample_size_agrees_with_simulated_power():
    n = customers_needed(0.3, 0.3, 0.2)
    rng = np.random.default_rng(1)
    n_h = round(n * 0.2)
    wins = 0
    for _ in range(1000):
        t = Arm(n - n_h, n - n_h, int(rng.binomial(n - n_h, 0.21)))
        h = Arm(n_h, n_h, int(rng.binomial(n_h, 0.30)))
        wins += newcombe(t, h)[1] > 0
    assert 0.75 < wins / 1000 < 0.85


def test_holdout_assignment_is_fair_and_exact():
    counts = np.zeros(37)
    for seed in range(4000):
        arms = assign_arms(list(range(37)), 0.1, random.Random(seed))
        held = [i for i, arm in arms.items() if arm == "holdout"]
        assert len(held) in (3, 4)
        counts[held] += 1
    # Everyone has the same 10% chance
    assert np.abs(counts / 4000 - 0.1).max() < 0.02
    assert set(assign_arms([1, 2, 3], 0.0, random.Random(0)).values()) == {"treat"}


def test_challenger_must_be_clearly_better():
    rng = np.random.default_rng(0)
    truth = rng.random(400)
    y = (rng.random(400) < truth).astype(int)
    vague = np.full(400, 0.5) + rng.normal(0, 0.01, 400)
    assert compare(y, vague, truth, 0.9)["promoted"] is True
    assert compare(y, truth, vague, 0.9)["promoted"] is False
    assert compare(y, truth, truth, 0.9)["promoted"] is False


def test_probability_ranges_are_narrow_with_data_and_contain_the_truth():
    rng = np.random.default_rng(0)
    score = rng.random(3000)
    y = (rng.random(3000) < score**2).astype(int)  # raw scores are badly calibrated
    calibrator = ProbabilityCalibrator(method="venn_abers").fit(y, score)
    grid = np.linspace(0.05, 0.95, 19)
    low, high = calibrator.interval(grid)
    point = calibrator.transform(grid)
    assert np.all((low <= point) & (point <= high))
    assert (high - low).max() < 0.15
    assert np.abs(point - grid**2).mean() < 0.05


def test_ids_survive_spreadsheets():
    assert [clean_id(v) for v in (1001.0, 1001, " A7 ", None, "")] == [
        "1001", "1001", "A7", None, None,
    ]
