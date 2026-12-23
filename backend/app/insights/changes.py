"""What changed about a customer between two lists. Needs memory, not a model."""

from __future__ import annotations

from collections import Counter
from typing import Any, Iterable, Optional

import pandas as pd

from app.insights.findings import _shown, readable

BIG_RISE = 0.10
MIN_FOR_CLOCKS = 20


def _number(value: Any) -> Optional[float]:
    n = pd.to_numeric(value, errors="coerce")
    return None if pd.isna(n) else float(n)


def _same(a: Any, b: Any) -> bool:
    x, y = _number(a), _number(b)
    if x is not None and y is not None:
        return abs(x - y) < 1e-9
    return str(a).strip() == str(b).strip()


def clocks(pairs: list[tuple[dict, dict]]) -> set[str]:
    """Columns that move by the same amount for nearly everyone, like months as a customer."""
    if len(pairs) < MIN_FOR_CLOCKS:
        return set()
    out = set()
    for column in {c for _, new in pairs for c in new}:
        steps = Counter()
        for old, new in pairs:
            a, b = _number(old.get(column)), _number(new.get(column))
            if a is not None and b is not None and a != b:
                steps[round(b - a, 6)] += 1
        moved = sum(steps.values())
        if moved > 0.5 * len(pairs) and steps.most_common(1)[0][1] >= 0.8 * moved:
            out.add(column)
    return out


def differences(old: dict, new: dict, *, first: Iterable[str], skip: set[str]) -> list[dict[str, str]]:
    """The details that differ, the ones that matter most for this problem first."""
    order = dict.fromkeys([*(c for c in first if c in new), *new])
    return [
        {"label": readable(c), "before": _shown(old[c]), "now": _shown(new[c])}
        for c in order
        if c not in skip
        and old.get(c) is not None
        and new.get(c) is not None
        and not pd.isna(old[c])
        and not pd.isna(new[c])
        and not _same(old[c], new[c])
    ]
