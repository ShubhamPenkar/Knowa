#!/usr/bin/env python
"""Does learning from a holdout pick better actions than counting successes?

    python scripts/ranking_study.py

Simulated campaigns, so the true effect of every action is known. Each made-up
business has four actions whose real effect has nothing to do with what the catalog
assumes. After one round of outcomes, each rule names the action it thinks is best.

- catalog: the built-in guess, no learning
- success rate: the rule Knowa used before, where contacted customers who stayed
  count as successes
- holdout: the rule Knowa uses now

This tests the ranking rules only. It says nothing about any real business.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np

from app.ml.lift import Arm, blended_reduction, measure
from app.recommendations.impact_calculator import assumed_reduction

WORLDS = 2000
CATALOG = np.array([0.35, 0.5, 0.6, 0.7])  # impact_potential of the four actions
LARGEST_EFFECT = 0.3  # true relative cut in bad outcomes is drawn between 0 and this
HOLDOUT = 0.2
SIZES = (100, 300, 1000, 3000)
RULES = ("catalog", "success rate", "holdout")
MAX_HISTORY_BLEND = 0.4  # the old rule's cap on how far history could pull the catalog


def simulate(per_action: int, same_customers: bool, seed: int = 0) -> dict[str, float]:
    rng = np.random.default_rng(seed)
    assumed = np.array([assumed_reduction(c) for c in CATALOG])
    best = {r: 0 for r in RULES}
    captured = {r: 0.0 for r in RULES}
    possible = 0.0
    n_hold = round(per_action * HOLDOUT)
    n_treat = per_action - n_hold
    for _ in range(WORLDS):
        effect = rng.uniform(0, LARGEST_EFFECT, 4)
        # Teams rarely give every action to the same kind of customer
        base = np.full(4, 0.3) if same_customers else rng.uniform(0.15, 0.45, 4)
        # The old rule had no holdout, so it learns from everyone contacted
        stayed = 1 - rng.binomial(per_action, base * (1 - effect)) / per_action
        bad_treat = rng.binomial(n_treat, base * (1 - effect))
        bad_hold = rng.binomial(n_hold, base)

        learned = []
        for i in range(4):
            treated = Arm(n_treat, n_treat, int(bad_treat[i]))
            held = Arm(n_hold, n_hold, int(bad_hold[i]))
            lift = measure([(treated, held)]).lift
            learned.append(blended_reduction(assumed[i], treated, held, base[i], lift))
        scores = {
            "catalog": CATALOG,
            "success rate": (1 - MAX_HISTORY_BLEND) * CATALOG + MAX_HISTORY_BLEND * stayed,
            "holdout": np.array(learned),
        }
        possible += effect.max()
        for rule, score in scores.items():
            pick = int(np.argmax(score))
            best[rule] += pick == int(np.argmax(effect))
            captured[rule] += effect[pick]
    return {r: (best[r] / WORLDS, captured[r] / possible) for r in RULES}


def worthless_actions(per_action: int, seed: int = 1) -> tuple[float, float]:
    """How often each rule praises an action that does nothing at all."""
    rng = np.random.default_rng(seed)
    n_hold = round(per_action * HOLDOUT)
    n_treat = per_action - n_hold
    old = new = 0
    for base in rng.uniform(0.15, 0.45, WORLDS):
        # The old rule called an action "favorable, ranking boosted" from 65% up
        old += 1 - rng.binomial(per_action, base) / per_action >= 0.65
        treated = Arm(n_treat, n_treat, int(rng.binomial(n_treat, base)))
        held = Arm(n_hold, n_hold, int(rng.binomial(n_hold, base)))
        new += measure([(treated, held)]).verdict == "works"
    return old / WORLDS, new / WORLDS


def main() -> None:
    for same, title in (
        (False, "Actions go to different kinds of customers"),
        (True, "Every action goes to the same kind of customer"),
    ):
        print(f"\n{title}\n")
        print("| Customers per action | " + " | ".join(RULES) + " |")
        print("|---|" + "---|" * len(RULES))
        for size in SIZES:
            result = simulate(size, same)
            cells = [f"{hit:.0%} best pick, {got:.0%} of benefit" for hit, got in result.values()]
            print(f"| {size} | " + " | ".join(cells) + " |")
    print("\nPraise for an action that does nothing\n")
    print("| Customers per action | success rate | holdout |\n|---|---|---|")
    for size in SIZES:
        old, new = worthless_actions(size)
        print(f"| {size} | {old:.0%} | {new:.1%} |")


if __name__ == "__main__":
    main()
