"""What a file says about one yes/no question, before anything is trained."""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Any, Optional

import pandas as pd

from app.insights import who_left
from app.insights.findings import find, outcome_words, readable
from app.insights.people import personal_columns
from app.insights.problems import PROBLEMS
from app.ml.dataset_profiler import normalize_col_name
from app.ml.giveaway import as_numbers, giveaway_columns


def _is_a_problem(column: str) -> bool:
    """Something that happens to customers, such as paying late, rather than what they are like."""
    name = normalize_col_name(column)
    return any(re.search(p.column, name) for p in PROBLEMS.values())


def _question(df: pd.DataFrame, column: str, project) -> tuple[str, dict[str, str]]:
    """The answer to count, and how to say it: the owner's own setup first, then what is clear."""
    if project and project.target_column == column:
        return str(project.target_positive_label), outcome_words(project)
    guessed = who_left.guess(df)
    if guessed["column"] == column:
        return guessed["left"], {"past": "left", "present": "leave"}
    label = who_left.what_happened(df[column])[1]
    asked = SimpleNamespace(target_column=column, target_positive_label=label, target_description=None)
    words = outcome_words(asked)
    if words["past"].startswith("were "):  # "had “Deposit: yes”" reads better in a sentence
        words = {"past": f"had {words['past'][5:]}", "present": f"have {words['present'][4:]}"}
    return label, words


def stands_out(df: pd.DataFrame, outcome: Optional[str] = None, project=None) -> dict[str, Any]:
    """The biggest differences between groups. ``outcome`` is None when the owner has to choose."""
    people = set(personal_columns(df))
    choices = [
        c for c in df.columns
        if (project and c == project.target_column)
        or (c not in people and df[c].nunique() >= 2 and who_left.what_happened(df[c]) is not None)
    ]
    if outcome is not None and outcome not in choices:
        raise ValueError("Choose a column with a yes or no answer")
    known = project.target_column if project else who_left.guess(df)["column"]
    known = known if known in choices else None
    if known:  # "Has phone service" is a yes or no, but nobody needs it explained
        choices = [c for c in choices if c == known or _is_a_problem(c)]
    column = outcome or known
    result = {
        "outcome": column,
        "choices": [{"column": c, "label": readable(c)} for c in choices],
    }
    if column is None:
        return result

    df = df[df[column].notna()].reset_index(drop=True)
    label, words = _question(df, column, project)
    y = df[column].astype(str) == label
    others = [c for c in df.columns if c != column and c not in people]
    # Call length says who bought only once the call is over. If that is even possible, leave it out.
    unsure = {g["column"] for g in giveaway_columns(df[others].apply(as_numbers), y)} if others else set()
    return {
        **result,
        "words": words,
        "customers": len(df),
        "had_outcome": int(y.sum()),
        "rate": float(y.mean()),
        "findings": find(df, y, [c for c in others if c not in unsure]),
    }
