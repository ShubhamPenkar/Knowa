"""Spots columns that may only be filled in once the outcome is already known."""

import numpy as np
import pandas as pd
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.tree import DecisionTreeClassifier

MAX_ROWS = 5_000
ALMOST_PERFECT = 0.95
STRONG = 0.78  # real causes reach about 0.75 alone (contract type); call length scores 0.80
CLEAR_LEAD = 0.1


def as_numbers(column: pd.Series) -> pd.Series:
    """Numbers stay as they are; words become codes, with blanks as -1."""
    if pd.api.types.is_numeric_dtype(column):
        return column.astype(float).fillna(-1)
    return pd.Series(pd.factorize(column.astype(str))[0], index=column.index).astype(float)


def giveaway_columns(X: pd.DataFrame, y: pd.Series) -> list[dict]:
    """Columns that predict the outcome suspiciously well on their own.

    Flags anything almost perfect, or one strong column far ahead of the rest.
    Call length is the classic case: it is only known after the call. A flag is not
    proof, but Knowa only uses what it is sure about, so callers leave these out.
    """
    X, y = X.reset_index(drop=True), y.reset_index(drop=True).astype(int)
    if len(X) > MAX_ROWS:
        rows = np.random.default_rng(0).choice(len(X), MAX_ROWS, replace=False)
        X, y = X.iloc[rows], y.iloc[rows]
    if y.value_counts().min() < 10 or y.nunique() < 2:
        return []
    folds = StratifiedKFold(5, shuffle=True, random_state=0)
    tree = DecisionTreeClassifier(max_depth=3, min_samples_leaf=20, random_state=0)
    strength = {
        col: float(cross_val_score(tree, X[[col]], y, cv=folds, scoring="roc_auc").mean())
        for col in X.columns
        if not col.endswith("__is_missing")
    }
    ranked = sorted(strength.items(), key=lambda kv: kv[1], reverse=True)
    runner_up = ranked[1][1] if len(ranked) > 1 else 0.5
    return [
        {"column": col, "auc_alone": round(auc, 3)}
        for i, (col, auc) in enumerate(ranked)
        if auc >= ALMOST_PERFECT or (i == 0 and auc >= STRONG and auc - runner_up >= CLEAR_LEAD)
    ]
