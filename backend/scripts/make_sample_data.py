#!/usr/bin/env python
"""Write the made-up gym members behind "Try it with sample data".

    python scripts/make_sample_data.py ../frontend/public/samples
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd


def members(n: int, rng: np.random.Generator, first_id: int) -> pd.DataFrame:
    months = np.ceil(rng.exponential(16, n)).clip(1, 72).astype(int)
    plan = rng.choice(["Monthly", "Yearly"], n, p=[0.65, 0.35])
    visits = rng.poisson(rng.gamma(2.2, 2.6, n)).clip(0, 25)
    complaints = rng.poisson(0.5, n)
    trainer = rng.choice(["Yes", "No"], n, p=[0.3, 0.7])
    fee = np.where(plan == "Monthly", rng.choice([39, 49, 59], n), rng.choice([29, 35, 42], n))
    z = (
        -1.1
        + 1.3 * (plan == "Monthly")
        - 0.22 * visits
        + 0.55 * complaints
        - 0.03 * months
        - 0.5 * (trainer == "Yes")
        + rng.normal(0, 0.5, n)
    )
    return pd.DataFrame(
        {
            "member_id": [f"M{first_id + i}" for i in range(n)],
            "plan": plan,
            "months_as_member": months,
            "visits_per_month": visits,
            "complaints": complaints,
            "personal_trainer": trainer,
            "monthly_fee": fee,
            "yearly_value": fee * 12,
            "left": np.where(rng.random(n) < 1 / (1 + np.exp(-z)), "Yes", "No"),
        }
    )


def main() -> None:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(42)
    members(2000, rng, 1000).to_csv(out / "past-members.csv", index=False)
    members(500, rng, 5000).drop(columns="left").to_csv(out / "current-members.csv", index=False)


if __name__ == "__main__":
    main()
