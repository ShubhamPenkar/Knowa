"""Sensitive personal attributes: spot them, and check how a model treats groups."""

from __future__ import annotations

import re
from typing import Any, Iterable

import numpy as np
import pandas as pd

from app.ml.dataset_profiler import normalize_col_name

_PATTERNS = (
    r"^(customer_|client_|employee_|user_|person_)?age(_(group|band|range|years|bucket))?$",
    r"^over_?18$",
    r"(^|_)(gender|sex)(_|$)",
    r"(^|_)(race|ethnic|ethnicity)(_|$)",
    r"(^|_)(religion|religious)(_|$)",
    r"(^|_)(nationality|citizenship|immigration)(_|$)",
    r"^(marital_?status|married)$",
    r"(^|_)(disability|disabled|pregnant|pregnancy)(_|$)",
    r"^senior_?citizen$",
    r"(^|_)sexual_orientation(_|$)",
)

MIN_GROUP_ROWS = 30
MAX_GROUPS = 8


def is_sensitive(column: str) -> bool:
    name = normalize_col_name(column)
    return any(re.search(p, name) for p in _PATTERNS)


def sensitive_columns(columns: Iterable[str]) -> list[str]:
    return [c for c in columns if is_sensitive(c)]


def _groups(series: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(series) and series.nunique() > MAX_GROUPS:
        bands = pd.qcut(series, 4, duplicates="drop")
        low = series.groupby(bands, observed=True).transform("min")
        high = series.groupby(bands, observed=True).transform("max")
        labels = low.map("{:g}".format) + " to " + high.map("{:g}".format)
        return labels.where(series.notna(), "missing")
    return series.astype(str).where(series.notna(), "missing")


def group_report(
    rows: pd.DataFrame, y_true: np.ndarray, flagged: np.ndarray
) -> list[dict[str, Any]]:
    """Compare how often each group is flagged, and how often true cases are caught.

    Runs on held-out rows, including for attributes the model never saw: other
    columns can stand in for them.
    """
    y_true = np.asarray(y_true).astype(int)
    flagged = np.asarray(flagged).astype(int)
    report = []
    for column in sensitive_columns(rows.columns):
        groups = _groups(rows[column].reset_index(drop=True))
        stats = []
        for name in sorted(groups.unique())[:MAX_GROUPS]:
            mask = (groups == name).to_numpy()
            if mask.sum() < MIN_GROUP_ROWS:
                continue
            positives = y_true[mask] == 1
            stats.append(
                {
                    "group": name,
                    "n": int(mask.sum()),
                    "flagged_rate": round(float(flagged[mask].mean()), 4),
                    "actual_rate": round(float(y_true[mask].mean()), 4),
                    "caught_rate": (
                        round(float(flagged[mask][positives].mean()), 4)
                        if positives.sum() >= 10
                        else None
                    ),
                }
            )
        if len(stats) < 2:
            continue
        caught = [s["caught_rate"] for s in stats if s["caught_rate"] is not None]
        gap = round(max(caught) - min(caught), 4) if len(caught) > 1 else None
        report.append(
            {
                "attribute": column,
                "groups": stats,
                "caught_rate_gap": gap,
                "review": gap is not None and gap > 0.1,
            }
        )
    return report
