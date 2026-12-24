"""Plain facts about who had the outcome, for someone who has never met a model.

Every number is a simple count from the uploaded records. Groups are compared
one column at a time, so a finding shows what goes together, not what causes it.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Optional

import numpy as np
import pandas as pd

from app.insights.people import is_personal
from app.insights.problems import get as known_problem
from app.ml.dataset_profiler import coerce_numeric_series

MIN_GROUP = 30
MIN_GROUP_SHARE = 0.02
MAX_CATEGORIES = 12
MIN_GAP = 0.05
MIN_Z = 3.0  # strict, because many columns are tried
SAME_PEOPLE = 0.7

_WORDS = (
    (r"churn|attrition|cancel|unsubscrib|\bleft\b|\bleave|\bexited?\b|\blost\b", "left", "leave"),
    (r"\bdefault", "defaulted", "default"),
    (r"purchas|bought|\bbuy|convert|conversion", "bought", "buy"),
    (r"renew", "renewed", "renew"),
)


def outcome_words(project) -> dict[str, str]:
    """How to say the outcome in a sentence: "27 in 100 left"."""
    if problem := known_problem(project.target_description):
        return {"past": problem.past, "present": problem.present}
    text = f"{project.target_column} {project.target_description or ''}".replace("_", " ").lower()
    label = str(project.target_positive_label)
    negated = label.strip().lower() in {"0", "no", "false", "n"}
    if not negated:
        for pattern, past, present in _WORDS:
            if re.search(pattern, text):
                return {"past": past, "present": present}
    marked = f'“{readable(project.target_column)}: {label}”'
    return {"past": f"were {marked}", "present": f"are {marked}"}


def readable(column: str) -> str:
    """MonthlyCharges and monthly_charges both become "Monthly charges"."""
    words = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(column))
    words = re.sub(r"[_\s]+", " ", words).strip()
    parts = [w if w.isupper() and len(w) > 1 else w.lower() for w in words.split(" ")]
    text = " ".join(parts)
    return text[:1].upper() + text[1:]


def _number(value: float) -> str:
    return f"{value:,.0f}" if float(value).is_integer() or abs(value) >= 100 else f"{value:,.2f}"


def _groups(series: pd.Series) -> list[dict[str, Any]]:
    """Split a column into a few groups a person would recognise."""
    numbers = coerce_numeric_series(series)
    filled = series.notna()
    is_number = filled.any() and numbers[filled].notna().mean() > 0.95
    if is_number and set(numbers.dropna().unique()) <= {0, 1}:
        return [
            {"text": "Yes", "values": ["1"], "mask": numbers == 1},
            {"text": "No", "values": ["0"], "mask": numbers == 0},
        ]
    if is_number and numbers.nunique() > 5:
        edges = sorted({float(q) for q in numbers.quantile([0.25, 0.5, 0.75])})
        groups, low = [], None
        for high in [*edges, None]:
            mask = numbers.notna()
            if low is not None:
                mask &= numbers > low
            if high is not None:
                mask &= numbers <= high
            if low is None:
                text = f"{_number(high)} or less"
            elif high is None:
                text = f"More than {_number(low)}"
            else:
                text = f"{_number(low)} to {_number(high)}"
            groups.append({"text": text, "above": low, "up_to": high, "mask": mask})
            low = high
        return groups
    text = series.astype(str).str.strip()
    counts = text[filled].value_counts()
    if len(counts) > MAX_CATEGORIES:
        return []
    return [{"text": v, "values": [v], "mask": (text == v) & filled} for v in counts.index]


def _overlap(a: pd.Series, b: pd.Series) -> float:
    either = int((a | b).sum())
    return int((a & b).sum()) / either if either else 0.0


def _clear_gap(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a["rate"] - b["rate"] < MIN_GAP:
        return False
    pooled = (a["rate"] * a["n"] + b["rate"] * b["n"]) / (a["n"] + b["n"])
    spread = np.sqrt(pooled * (1 - pooled) * (1 / a["n"] + 1 / b["n"]))
    return bool(spread > 0 and (a["rate"] - b["rate"]) / spread >= MIN_Z)


def find(
    df: pd.DataFrame, y: pd.Series, columns: Iterable[str], *, limit: int = 5
) -> list[dict[str, Any]]:
    """The columns that best separate who had the outcome, strongest first."""
    df, y = df.reset_index(drop=True), y.reset_index(drop=True).astype(int)
    need = max(MIN_GROUP, MIN_GROUP_SHARE * len(df))
    overall = float(y.mean()) if len(y) else 0.0
    candidates = []
    for column in columns:
        groups = []
        for g in _groups(df[column]):
            n = int(g["mask"].sum())
            if n >= need:
                groups.append({**g, "n": n, "rate": float(y[g["mask"]].mean())})
        if len(groups) < 2:
            continue
        strength = sum(g["n"] * (g["rate"] - overall) ** 2 for g in groups) / len(df)
        candidates.append((strength, column, groups))

    found: list[dict[str, Any]] = []
    used: list[pd.Series] = []
    for _, column, groups in sorted(candidates, key=lambda c: c[0], reverse=True):
        # "No internet" turns up in many columns. Saying it once is enough.
        fresh = [g for g in groups if all(_overlap(g["mask"], m) < SAME_PEOPLE for m in used)]
        if len(fresh) < 2:
            continue
        high = max(fresh, key=lambda g: g["rate"])
        low = min(fresh, key=lambda g: g["rate"])
        if not _clear_gap(high, low):
            continue
        used += [high["mask"], low["mask"]]
        found.append(
            {
                "column": column,
                "label": readable(column),
                "highest": _public(high),
                "lowest": _public(low),
                "groups": [_public(g) for g in fresh],
            }
        )
        if len(found) == limit:
            break
    return found


def _public(group: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in group.items() if k != "mask"}
    return {**out, "rate": round(out["rate"], 4)}


def _shown(value: Any) -> str:
    number = coerce_numeric_series(pd.Series([value])).iloc[0]
    return str(value) if pd.isna(number) else _number(float(number))


def _in_group(value: Any, group: dict[str, Any]) -> bool:
    number = coerce_numeric_series(pd.Series([value])).iloc[0]
    if "values" in group:
        return str(value).strip() in group["values"] or (
            group["values"] in (["0"], ["1"]) and number == float(group["values"][0])
        )
    return bool(
        not pd.isna(number)
        and (group["above"] is None or number > group["above"])
        and (group["up_to"] is None or number <= group["up_to"])
    )


def _usable(features: Optional[dict[str, Any]]) -> dict[str, Any]:
    """What can be given as a reason. Models trained before names were left out may hold them."""
    return {
        k: v
        for k, v in (features or {}).items()
        if v is not None and not pd.isna(v) and not is_personal(k, v)
    }


def reasons(
    features: Optional[dict[str, Any]],
    findings: list[dict[str, Any]],
    *,
    first: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """Which high-rate groups this customer is in, after the columns behind the advice.

    ``group`` and ``rate`` describe past customers like them, when that is known.
    """
    features = _usable(features)
    matched = {
        f["column"]: f["highest"]
        for f in findings
        if f["column"] in features and _in_group(features[f["column"]], f["highest"])
    }
    out = []
    for column in dict.fromkeys([*first, *matched]):
        if column not in features:
            continue
        group = matched.get(column)
        yes_no = group and group["text"] in ("Yes", "No")
        out.append(
            {
                "label": readable(column),
                "value": group["text"] if yes_no else _shown(features[column]),
                "group": group["text"] if group else None,
                "rate": group["rate"] if group else None,
            }
        )
    return out


def main_sign(
    features: Optional[dict[str, Any]], findings: list[dict[str, Any]]
) -> Optional[dict[str, Any]]:
    """The strongest finding whose high-rate group this customer is in, if any."""
    features = _usable(features)
    return next(
        (f for f in findings if f["column"] in features and _in_group(features[f["column"]], f["highest"])),
        None,
    )


def signs(
    features: Optional[dict[str, Any]],
    findings: list[dict[str, Any]],
    *,
    first: Iterable[str] = (),
    limit: int = 3,
) -> list[str]:
    """The same reasons as short text, for a list."""
    return [f"{r['label']}: {r['value']}" for r in reasons(features, findings, first=first)][:limit]


def details(features: Optional[dict[str, Any]]) -> list[dict[str, str]]:
    """Everything on file about a customer, readable."""
    return [
        {"label": readable(k), "value": _shown(v)}
        for k, v in (features or {}).items()
        if v is not None and not pd.isna(v)
    ]
