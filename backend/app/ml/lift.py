"""Did an action work? Compare contacted customers with a random untouched group.

Counting how many contacted customers stayed says little, because most would have
stayed anyway. Here every customer is first given a planned action, then a coin
flip decides whether they are contacted ("treat") or left alone ("holdout"). The
two groups differ only by that flip, so the gap in bad outcomes is the effect.

Customers are always counted in the group they were assigned to, even if the team
never reached them or contacted a holdout by mistake. Moving them would put the
bias back.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Iterable, Optional

Z95 = 1.959964
MIN_KNOWN_PER_ARM = 30
# Share of a group's outcomes that should be known before trusting the gap
MIN_COVERAGE = 0.8
MAX_COVERAGE_GAP = 0.1
# How wrong the assumed effect could plausibly be, as a share of the base rate
PRIOR_SD = 0.1


@dataclass
class Arm:
    assigned: int = 0
    known: int = 0
    bad: int = 0

    @property
    def rate(self) -> float:
        return self.bad / self.known if self.known else 0.0

    @property
    def coverage(self) -> float:
        return self.known / self.assigned if self.assigned else 0.0

    def __add__(self, other: "Arm") -> "Arm":
        return Arm(
            self.assigned + other.assigned, self.known + other.known, self.bad + other.bad
        )


@dataclass
class Lift:
    """Drop in the bad-outcome rate caused by contacting customers (0.05 = 5 points)."""

    verdict: str  # works | harms | unclear | not_enough_data
    lift: Optional[float]
    low: Optional[float]
    high: Optional[float]
    treated: dict[str, Any]
    holdout: dict[str, Any]
    warnings: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def wilson(bad: int, n: int) -> tuple[float, float]:
    """95% interval for a proportion that behaves at small n and near 0 or 1."""
    if n == 0:
        return 0.0, 1.0
    p, z2 = bad / n, Z95**2
    centre = (p + z2 / (2 * n)) / (1 + z2 / n)
    half = Z95 * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def newcombe(treated: Arm, holdout: Arm) -> tuple[float, float, float]:
    """Difference in rates (holdout minus treated) with its 95% interval."""
    pt, ph = treated.rate, holdout.rate
    lt, ut = wilson(treated.bad, treated.known)
    lh, uh = wilson(holdout.bad, holdout.known)
    diff = ph - pt
    return (
        diff,
        diff - math.sqrt((ph - lh) ** 2 + (ut - pt) ** 2),
        diff + math.sqrt((uh - ph) ** 2 + (pt - lt) ** 2),
    )


def measure(strata: Iterable[tuple[Arm, Arm]]) -> Lift:
    """Pool (treated, holdout) pairs into one verdict.

    Each pair must share one holdout share. Adding up runs with different shares
    would mix their different base rates into the comparison, so those are kept
    apart and combined by weight.
    """
    strata = list(strata)
    treated = sum((t for t, _ in strata), Arm())
    holdout = sum((h for _, h in strata), Arm())
    usable = [(t, h) for t, h in strata if t.known and h.known]

    lift = low = high = None
    if usable:
        weights = [t.known * h.known / (t.known + h.known) for t, h in usable]
        total = sum(weights)
        parts = [(w / total, *newcombe(t, h)) for w, (t, h) in zip(weights, usable)]
        lift = sum(w * d for w, d, _, _ in parts)
        low = lift - math.sqrt(sum((w * (d - lo)) ** 2 for w, d, lo, _ in parts))
        high = lift + math.sqrt(sum((w * (hi - d)) ** 2 for w, d, _, hi in parts))

    enough = min(treated.known, holdout.known) >= MIN_KNOWN_PER_ARM and lift is not None
    if not enough:
        verdict = "not_enough_data"
    elif low > 0:
        verdict = "works"
    elif high < 0:
        verdict = "harms"
    else:
        verdict = "unclear"

    warnings = []
    if treated.known and holdout.known:
        if abs(treated.coverage - holdout.coverage) > MAX_COVERAGE_GAP:
            warnings.append(
                f"Outcomes are known for {treated.coverage:.0%} of contacted customers but "
                f"{holdout.coverage:.0%} of the holdout. Upload outcomes for both groups, "
                "or this comparison can mislead."
            )
        elif min(treated.coverage, holdout.coverage) < MIN_COVERAGE:
            warnings.append(
                "Many outcomes are still missing. Customers who leave are often recorded "
                "first, so wait for the rest before relying on this."
            )

    def describe(arm: Arm) -> dict[str, Any]:
        return {**asdict(arm), "rate": arm.rate if arm.known else None}

    return Lift(verdict, lift, low, high, describe(treated), describe(holdout), warnings)


def blended_reduction(
    assumed: float,
    treated: Arm,
    holdout: Arm,
    expected_rate: float,
    observed_lift: Optional[float],
) -> float:
    """Best guess at an action's relative reduction in bad outcomes.

    Starts at the assumed value and moves towards the measured one as holdout data
    accumulates. ``expected_rate`` (the model's average probability for these
    customers) steadies the base rate while groups are small.
    """
    if observed_lift is None or not treated.known or not holdout.known:
        return assumed
    prior_n = 20

    def smooth(arm: Arm) -> float:
        rate = (arm.bad + prior_n * expected_rate) / (arm.known + prior_n)
        return min(0.99, max(0.01, rate))

    base, treated_rate = smooth(holdout), smooth(treated)
    variance = (
        treated_rate * (1 - treated_rate) / treated.known + base * (1 - base) / holdout.known
    )
    prior_variance = (PRIOR_SD * base) ** 2
    weight = prior_variance / (prior_variance + variance)
    return max(-1.0, min(1.0, (1 - weight) * assumed + weight * observed_lift / base))


def customers_needed(base_rate: float, reduction: float, holdout_fraction: float) -> int:
    """Customers to include for an 80% chance of confirming a given relative reduction."""
    p1 = base_rate
    p2 = base_rate * (1 - reduction)
    if not 0 < p1 < 1 or p1 == p2:
        return 0
    h = holdout_fraction
    variance = p1 * (1 - p1) / h + p2 * (1 - p2) / (1 - h)
    return math.ceil((Z95 + 0.8416) ** 2 * variance / (p1 - p2) ** 2)
