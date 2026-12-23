"""Probability calibration after scoring.

The default, ``venn_abers``, gives each case a calibrated probability *and* a
range for that probability. For a new score it asks: what would isotonic
calibration say if this case turned out "no", and if it turned out "yes"? Those
two answers bound the range, so it is narrow where calibration data is dense and
wide where it is sparse. Unlike a residual interval it never has to stretch to
cover the 0/1 outcome itself, which made the old ranges close to 0-100%.

``isotonic`` and ``sigmoid`` remain for models saved by earlier versions.
"""

from __future__ import annotations

import os
from typing import Literal, Optional

import joblib
import numpy as np
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression


CalibrationMethod = Literal["venn_abers", "isotonic", "sigmoid", "none"]


SCORE_DECIMALS = 9


class ProbabilityCalibrator:
    """Maps raw scores/probabilities to calibrated probabilities."""

    def __init__(self, method: CalibrationMethod = "isotonic"):
        self.method: CalibrationMethod = method if method in ("venn_abers", "isotonic", "sigmoid", "none") else "isotonic"
        self.model = None
        self.is_fitted = False

    def fit(self, y_true: np.ndarray, y_pred: np.ndarray) -> "ProbabilityCalibrator":
        y_true = np.asarray(y_true, dtype=float).ravel()
        y_pred = np.asarray(y_pred, dtype=float).ravel()
        if self.method == "none" or len(y_true) < 10 or len(np.unique(y_true)) < 2:
            self.is_fitted = False
            self.model = None
            return self

        if self.method == "venn_abers":
            self.model = _venn_abers_table(y_pred, y_true)
        elif self.method == "isotonic":
            # Requires sorted unique-ish support; isotonic handles duplicates
            iso = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0)
            iso.fit(y_pred, y_true)
            self.model = iso
        else:
            # Platt scaling: logistic on 1-d score
            lr = LogisticRegression(C=1e3, solver="lbfgs", max_iter=1000)
            lr.fit(y_pred.reshape(-1, 1), y_true.astype(int))
            self.model = lr

        self.is_fitted = True
        return self

    def transform(self, y_pred: np.ndarray) -> np.ndarray:
        y_pred = np.asarray(y_pred, dtype=float).ravel()
        if not self.is_fitted or self.model is None or self.method == "none":
            return np.clip(y_pred, 0.0, 1.0)

        if self.method == "venn_abers":
            p0, p1 = self.interval(y_pred)
            # Minimax merge of the two answers for log loss
            out = p1 / np.maximum(1.0 - p0 + p1, 1e-12)
        elif self.method == "isotonic":
            out = self.model.predict(y_pred)
        else:
            out = self.model.predict_proba(y_pred.reshape(-1, 1))[:, 1]
        return np.clip(np.asarray(out, dtype=float).ravel(), 0.0, 1.0)

    def interval(self, y_pred: np.ndarray) -> Optional[tuple[np.ndarray, np.ndarray]]:
        """Lower and upper calibrated probability, or None if the method has no range."""
        if self.method != "venn_abers" or not self.is_fitted or self.model is None:
            return None
        # The same customer can come back with noise in the 16th decimal, because trees
        # are summed in any order. Without rounding that misses the exact match below
        # and moves their risk by several points.
        scores = np.round(np.asarray(y_pred, dtype=float).ravel(), SCORE_DECIMALS)
        # Slot 2i+1 is an exact match with knot i, slot 2i the gap just before it
        knots = np.round(self.model["knots"], SCORE_DECIMALS)
        left = np.searchsorted(knots, scores, side="left")
        exact = (left < len(knots)) & (knots[np.minimum(left, len(knots) - 1)] == scores)
        slot = 2 * left + exact.astype(int)
        return self.model["p0"][slot], self.model["p1"][slot]

    def save(self, path: str) -> None:
        joblib.dump(
            {
                "method": self.method,
                "model": self.model,
                "is_fitted": self.is_fitted,
            },
            path,
        )

    def load(self, path: str) -> "ProbabilityCalibrator":
        if not os.path.exists(path):
            self.is_fitted = False
            return self
        data = joblib.load(path)
        self.method = data.get("method", "isotonic")
        self.model = data.get("model")
        self.is_fitted = bool(data.get("is_fitted", False))
        return self


MAX_KNOTS = 400


def _venn_abers_table(scores: np.ndarray, labels: np.ndarray) -> dict[str, np.ndarray]:
    """Precompute (p0, p1) for every position a new score can take.

    The answer depends only on where a score falls among the calibration scores,
    so a lookup table replaces two isotonic fits per prediction.
    """
    scores = np.asarray(scores, dtype=float)
    labels = np.asarray(labels, dtype=float)
    if len(np.unique(scores)) > MAX_KNOTS:
        # Merge neighbouring scores so large calibration sets stay fast
        edges = np.unique(np.quantile(scores, np.linspace(0, 1, MAX_KNOTS + 1)))
        bins = np.clip(np.searchsorted(edges, scores, side="right") - 1, 0, len(edges) - 2)
    else:
        bins = np.unique(scores, return_inverse=True)[1].ravel()
    weight = np.bincount(bins)
    filled = weight > 0
    weight = weight[filled].astype(float)
    positives = np.bincount(bins, weights=labels)[filled]
    knots = (np.bincount(bins, weights=scores)[filled]) / weight
    if len(np.unique(scores)) <= MAX_KNOTS:
        knots = np.unique(scores)  # keep exact values so ties match

    n = len(knots)
    p0 = np.empty(2 * n + 1)
    p1 = np.empty(2 * n + 1)
    iso = IsotonicRegression(y_min=0.0, y_max=1.0)
    order = np.arange(n, dtype=float)
    for slot in range(2 * n + 1):
        i, exact = divmod(slot, 2)
        for label, out in ((0.0, p0), (1.0, p1)):
            if exact:
                w, pos, x, at = weight.copy(), positives.copy(), order, i
                w[i] += 1
                pos[i] += label
            else:
                w = np.insert(weight, i, 1.0)
                pos = np.insert(positives, i, label)
                x, at = np.arange(n + 1, dtype=float), i
            out[slot] = iso.fit(x, pos / w, sample_weight=w).predict([float(at)])[0]
    return {"knots": knots, "p0": p0, "p1": p1}
