# Does a holdout pick better actions?

Knowa used to learn by counting: if contacted customers stayed, the action was a success and moved up the ranking. It now compares them with a random group left alone. This study checks whether that change leads to better choices.

It uses simulated customers, because the true effect of an action has to be known to tell whether a rule found it. It says nothing about any real business.

Run it with `python scripts/ranking_study.py` from `backend/`.

## Setup

Each of 2,000 made-up businesses has four actions. Each action truly cuts bad outcomes by somewhere between 0% and 30%, unrelated to what the catalog assumes. After one round of outcomes, each rule names the action it believes is best. The holdout is 20%.

"Share of benefit" compares the chosen action's true effect with the best available one. Picking at random would average about 60%, because some choices are nearly as good as the best.

## When actions go to different kinds of customers

This is the usual case: discounts go to one group and calls to another.

| Customers per action | Catalog guess | Counting successes | Holdout |
|---|---|---|---|
| 100 | 64% of benefit | 67% | 67% |
| 300 | 62% | 65% | 73% |
| 1,000 | 64% | 66% | 84% |
| 3,000 | 61% | 65% | 93% |

Counting barely improves with more data. It mostly rewards whichever action was given to customers who were going to stay. The holdout rule keeps improving.

The result is much the same when every action goes to the same kind of customer. There the old rule stays near 62% because it only let history move the catalog guess part of the way.

## Praise for an action that does nothing

| Customers per action | Counting: "favorable" | Holdout: "working" |
|---|---|---|
| 100 | 69% | 0.0% |
| 300 | 67% | 3.1% |
| 1,000 | 67% | 3.1% |
| 3,000 | 67% | 2.9% |

Counting praises a useless action about two times in three, because most customers stay anyway. The holdout rule is wrong about 3% of the time, close to the 2.5% its 95% interval is meant to allow.

## Limits

- With 100 customers per action, the holdout rule chooses no better than counting. Its advantage there is that it says "too early to tell".
- A holdout has a cost: while you measure, those customers don't get the benefit of being contacted.
- The holdout rule is given each group's true average risk as its starting estimate. A real model's estimate would be a little off.
- The simulation assumes effects stay constant, outcomes are complete, and the team follows the list. Real campaigns are messier.
