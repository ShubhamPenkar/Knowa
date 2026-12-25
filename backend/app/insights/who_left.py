"""Find the column that says which customers left, or admit it isn't clear.

A wrong guess is worse than none: someone would click through and get nonsense.
So a column needs a name about leaving or staying *and* answers that fit it.
"""

from __future__ import annotations

import re
from typing import Any, Optional

import pandas as pd

from app.ml.dataset_profiler import normalize_col_name, suggest_positive_label

MAX_ANSWERS = 10

_LEAVING = re.compile(
    r"churn|cancel|unsubscrib|attrition|terminat|lapse|^(has_|is_|customer_|member_)?(left|exit(ed)?|quit|lost)$"
)
_STAYING = re.compile(r"(^|_)(active|retained|renewed|subscribed|stayed|is_customer|is_member)$")
_STATUS = re.compile(r"(^|_)(status|state|outcome|result)$")

_YES = {"yes", "y", "true", "t", "1"}
_NO = {"no", "n", "false", "f", "0"}
_GONE = re.compile(
    r"^(churn|cancel|left|leaver|exited|inactive|lapsed|expired|terminated|unsubscribed|lost|quit|closed|former|not renewed)"
)


def _plain(answer: str) -> str:
    return re.sub(r"\.0$", "", answer.strip().lower())


def _who_left(name: str, answers: list[str]) -> Optional[str]:
    plain = {a: _plain(a) for a in answers}
    gone = [a for a, p in plain.items() if _GONE.match(p)]
    about = _LEAVING.search(name) or _STAYING.search(name) or _STATUS.search(name)
    if about and len(gone) == 1:
        return gone[0]
    if len(answers) != 2 or not set(plain.values()) <= _YES | _NO:
        return None
    wanted = _YES if _LEAVING.search(name) else _NO if _STAYING.search(name) else None
    match = [a for a, p in plain.items() if wanted and p in wanted]
    return match[0] if len(match) == 1 else None


def answers_in(series: pd.Series) -> list[str]:
    return series.dropna().astype(str).value_counts().index.tolist()


def what_happened(series: pd.Series) -> Optional[tuple[pd.Series, str]]:
    """Which rows it happened to, and the answer that says so. None if the column isn't yes/no."""
    if series.nunique() > MAX_ANSWERS:
        return None
    answers = answers_in(series)
    plain = {a: _plain(a) for a in answers}
    if answers and set(plain.values()) <= _YES | _NO:
        label = next((a for a in answers if plain[a] in _YES), "Yes")
    else:
        label = _who_left(normalize_col_name(str(series.name)), answers)
        if label is None and len(answers) == 2:
            label = suggest_positive_label(answers)
    if label is None:
        return None
    return series.astype(str) == label, label


def guess(df: pd.DataFrame) -> dict[str, Any]:
    """The column, its possible answers, and the one that means "left". All may be empty."""
    for rule in (_LEAVING, _STAYING, _STATUS):
        for column in df.columns:
            name = normalize_col_name(column)
            if not rule.search(name) or not 2 <= df[column].nunique() <= MAX_ANSWERS:
                continue
            answers = answers_in(df[column])
            left = _who_left(name, answers)
            if left is not None:
                return {"column": column, "answers": answers, "left": left}
    return {"column": None, "answers": [], "left": None}
