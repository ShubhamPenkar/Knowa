"""Names and contact details in a customer file.

A name is for the owner to recognise someone by. It says nothing about what they will
do, so names, emails, phone numbers and addresses are never used to predict anything,
never given as a reason, and never sent to the AI.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Optional

import pandas as pd

from app.ml.dataset_profiler import normalize_col_name

BOTH = " + "  # "First name + Last name" stands for the two columns together
MAX_NAME = 200

_WHO = "customer|client|member|guest|patient|student|tenant|buyer|person"
_ORG = "company|business|account|organi[sz]ation"
# Best first: what an owner would call this customer
_WHOLE = (
    rf"^(full|({_WHO})(_full)?|display)_?names?$",
    r"^names?$",
    rf"^({_ORG})_?name$",
    r"^(contact|billing|shipping|parent)_?name$",
    rf"^({_WHO})$",
)
_FIRST = rf"^(({_WHO}|billing|shipping)_)?(first|given)_?name$|^forename$"
_LAST = rf"^(({_WHO}|billing|shipping)_)?(last|family)_?name$|^surname$"
_NAME = "|".join([*_WHOLE, _FIRST, _LAST, r"^middle_?name$"])
_PHONE = r"(^|_)(phone|mobile|telephone|tel|cell|whatsapp)(_|\d|$)"
_ADDRESS = r"(^|_)(address|street)(_|\d|$)"

_NOT_NAMES = {"yes", "no", "true", "false", "y", "n", "none", "unknown", "n/a"}


def is_personal(column: str, value: Any) -> bool:
    """Is this cell someone's name, email, phone number or address?"""
    if value is None or pd.isna(value):
        return False
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text, name = str(value).strip(), normalize_col_name(column)
    if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", text):
        return True
    if re.search(_NAME, name):
        return _reads_as_name(text)
    if re.search(_PHONE, name):
        return bool(re.fullmatch(r"[\d\s()+./x-]+", text)) and sum(c.isdigit() for c in text) >= 7
    if re.search(_ADDRESS, name):
        return len(text) > 6 and " " in text
    return False


def _reads_as_name(text: str) -> bool:
    return (
        any(c.isalpha() for c in text)
        and not any(c.isdigit() for c in text)
        and text.lower() not in _NOT_NAMES
    )


def _mostly(values: Iterable[bool]) -> bool:
    values = list(values)
    return bool(values) and sum(values) >= 0.6 * len(values)


def personal_columns(df: pd.DataFrame, columns: Optional[Iterable[str]] = None) -> list[str]:
    """Columns that say who a customer is rather than anything about how they behave."""
    return [
        c
        for c in (df.columns if columns is None else columns)
        if c in df.columns
        and (_mostly(is_personal(c, v) for v in df[c].dropna().head(200)) or _is_code(df[c]))
    ]


def _is_code(values: pd.Series) -> bool:
    """A different code on every row, like M1001: a customer ID, whatever the column is called."""
    values = values.dropna()
    return (
        len(values) >= 20
        and not pd.api.types.is_numeric_dtype(values)
        and values.is_unique
        and all(re.fullmatch(r"(?=.*[A-Za-z])(?=.*\d)[\w-]+", str(v).strip()) for v in values.head(200))
    )


def guess_name_column(df: pd.DataFrame) -> Optional[str]:
    """The column to call customers by, or first and last name together."""

    def find(pattern: str) -> Optional[str]:
        return next(
            (
                str(c)
                for c in df.columns
                if re.search(pattern, normalize_col_name(c))
                and _mostly(_reads_as_name(str(v).strip()) for v in df[c].dropna().head(200))
            ),
            None,
        )

    for pattern in _WHOLE:
        if found := find(pattern):
            return found
    parts = [c for c in (find(_FIRST), find(_LAST)) if c]
    return BOTH.join(parts) or None


def name_parts(df: pd.DataFrame, choice: Optional[str]) -> list[str]:
    """The real columns behind a choice, or none if the file doesn't have them."""
    if not choice:
        return []
    if choice in df.columns:
        return [choice]
    parts = choice.split(BOTH)
    return parts if len(parts) == 2 and all(p in df.columns for p in parts) else []


def names(df: pd.DataFrame, choice: Optional[str]) -> list[Optional[str]]:
    """What to call each row's customer. None where the file doesn't say."""
    parts = name_parts(df, choice)
    if not parts:
        return [None] * len(df)
    rows = df[parts].itertuples(index=False, name=None)
    return [
        " ".join(" ".join(str(v).split()) for v in row if not pd.isna(v)).strip()[:MAX_NAME] or None
        for row in rows
    ]
