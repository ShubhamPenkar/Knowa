"""Made-up subscription customers whose true risk is known.

Used by the demo seed, the tests and the simulation study. Because the data is
generated, we can check the app's answers against the truth.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

FEATURES = [
    "plan",
    "months_subscribed",
    "monthly_spend",
    "logins_last_30_days",
    "open_complaints",
    "days_since_contact",
]


def make_customers(
    n: int, seed: int = 0, *, first_id: int = 1, drift: float = 0.0
) -> tuple[pd.DataFrame, np.ndarray]:
    """Customers without outcomes, plus each one's true chance of cancelling.

    ``drift`` changes how the business works: at 1.0, logins stop predicting
    anything and spend starts to matter instead.
    """
    rng = np.random.default_rng(seed)
    df = pd.DataFrame(
        {
            "customer_id": [f"C{first_id + i:06d}" for i in range(n)],
            "plan": rng.choice(["monthly", "annual", "family"], size=n, p=[0.55, 0.3, 0.15]),
            "months_subscribed": rng.exponential(20, n).clip(1, 96).round(),
            "monthly_spend": rng.gamma(5, 12, n).clip(10, 250).round(2),
            "logins_last_30_days": rng.poisson(rng.gamma(2, 5, n)),
            "open_complaints": rng.poisson(0.4, n),
            "days_since_contact": rng.exponential(45, n).clip(0, 365).round(),
            "age": rng.integers(18, 80, n),
        }
    )
    # What keeping the customer for another year is worth
    df["yearly_value"] = (df["monthly_spend"] * 12).round(2)
    logit = (
        -1.0
        + 0.9 * (df["plan"] == "monthly")
        - 0.025 * df["months_subscribed"]
        - (1 - drift) * 0.12 * (df["logins_last_30_days"] - 10)
        + 0.6 * df["open_complaints"]
        + drift * 0.03 * (df["monthly_spend"] - 60)
    )
    # Real exports have gaps
    df.loc[rng.random(n) < 0.04, "days_since_contact"] = np.nan
    return df, (1 / (1 + np.exp(-logit))).to_numpy()


def with_outcomes(df: pd.DataFrame, risk: np.ndarray, seed: int = 0) -> pd.DataFrame:
    """Add what happened to each customer."""
    left = np.random.default_rng(seed + 10_000).random(len(df)) < risk
    return df.assign(cancelled=np.where(left, "Yes", "No"))
