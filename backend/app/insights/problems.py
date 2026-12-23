"""The kinds of problem Knowa can work on, and how to talk about each one.

This is the whole menu. A typed problem is matched to one entry here, so the
wording, the direction and the suggested actions are ours and never a model's.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, Optional


@dataclass(frozen=True)
class Problem:
    key: str  # kept as the project's target_description
    about: str  # shown to the owner and used to match
    past: str  # "20 in 100 customers ..." and "customers who have ..."
    present: str  # "likely to ..." and "customers who ..."
    direction: Literal["prevent", "encourage"]
    typed: str  # what an owner might write
    column: str  # what the column recording it is usually called
    opposite: Optional[str] = None  # columns where "No" means it happened
    repeats: bool = False  # can happen to the same customer again


PROBLEMS: dict[str, Problem] = {
    p.key: p
    for p in (
        Problem(
            "churn", "Customers leaving or cancelling", "left", "leave", "prevent",
            r"churn|attrition|cancel|unsubscrib|\bquit|\bleav(e|es|ing)\b|\bleft\b|los(e|ing) (my |our )?(customer|client|member|subscriber|patient|student)"
            r"|\bret(ain|ention)|\bkeep(ing)? (\w+ ){0,2}(customer|client|member|subscriber|patient|student)",
            r"churn|cancel|attrition|(^|_)(left|exited)$",
        ),
        Problem(
            "stopped buying", "Customers not coming back to buy again", "stopped buying", "stop buying", "prevent",
            r"(not|n't|never|stop\w*|rarely) (\w+ ){0,2}(com(e|ing) back|buy|return(ing)?$|order|purchas|shop)|repeat (purchase|order|customer|buyer)|one.time (buyer|customer)",
            r"(stopped|inactive_buyer|one_time)",
            r"repeat|repurchas|bought_again|ordered_again|purchased_again|returning_customer|second_(order|purchase)",
        ),
        Problem(
            "default", "Customers not paying back a loan or credit", "defaulted", "default", "prevent",
            r"\bdefault|pay(ing)? (\w+ ){0,3}back|repay|bad debt|delinquen",
            r"default|delinquen|bad_debt|charged_off",
            r"repaid|paid_back|fully_paid",
        ),
        Problem(
            "late payment", "Customers paying late", "paid late", "pay late", "prevent",
            r"(pay\w*|paid|invoice\w*|bill\w*) (\w+ ){0,3}(late|overdue)|(late|overdue) (pay|invoice|bill)|miss\w* (\w+ )?payment",
            r"late|overdue|missed_payment",
            r"on_time",
            repeats=True,
        ),
        Problem(
            "product return", "Customers sending products back", "returned something", "return something", "prevent",
            r"refund|(product|item|order|goods)s? (\w+ ){0,2}return|return\w* (\w+ ){0,3}(product|item|order|goods|purchase|clothes|shoes)|send\w* (\w+ ){0,2}back",
            r"(^|_)return(ed|s)?$|refund|^is_return",
            repeats=True,
        ),
        Problem(
            "missed appointment", "Customers not showing up", "missed an appointment", "miss an appointment", "prevent",
            r"no.?show|not (show|turn)\w* up|n't (show|turn)\w* up|miss\w* (\w+ ){0,2}(appointment|booking|session|class)",
            r"no_?show|missed_(appointment|booking|visit)",
            r"^(attended|showed_up|show_up)$",
            repeats=True,
        ),
        Problem(
            "complaint", "Customers complaining", "complained", "complain", "prevent",
            r"complain|unhappy|dissatisf",
            r"^(has_|is_)?complain(ed|t)?$",
            repeats=True,
        ),
        Problem(
            "purchase", "Which people will buy or sign up", "bought", "buy", "encourage",
            r"\bconver|who (will|would|might) (buy|purchase|order|sign)|likely to (buy|purchase|order|sign)|more sales|\b(my|new|which) leads?\b",
            r"convert|conversion|purchased|bought|signed_up|subscribed",
        ),
        Problem(
            "upgrade", "Which customers will upgrade", "upgraded", "upgrade", "encourage",
            r"upgrad|upsell|up-sell",
            r"upgrad|upsell",
        ),
    )
}


def get(key: Optional[str]) -> Optional[Problem]:
    return PROBLEMS.get((key or "").strip().lower())


def repeats(project) -> bool:
    known = get(project.target_description)
    return bool(known and known.repeats)


# Asked for often, and not something a yes-or-no analysis can answer
_CANNOT = (
    (
        r"forecast|next (month|quarter|year)|over time|\btrend|season|"
        r"(sales|revenue|profit|orders|income|footfall) (\w+ ){0,3}(drop|fall|fell|down|declin|decreas|slow)|"
        r"(drop|fall|declin|decreas)\w* (\w+ ){0,2}(sales|revenue|profit|orders)",
        "Knowa can't explain changes over time or forecast totals yet.",
    ),
    (
        r"how much|how many|average|lifetime value|\bltv\b",
        "Knowa can't estimate amounts here yet.",
    ),
    (r"what price|pricing|how .*price|set .*price", "Knowa can't work out what to charge."),
)

INSTEAD = (
    "It can find who is likely to do something and why, when your file records it for past "
    "customers. For example: who leaves, who stops buying, who pays late, or who misses appointments."
)


def cannot(text: str) -> Optional[str]:
    low = text.lower()
    return next((why for pattern, why in _CANNOT if re.search(pattern, low)), None)


def match(text: str) -> Optional[Problem]:
    """The one problem this describes, or None when it's none or could be several."""
    low = text.lower().replace("’", "'")
    found = [p for p in PROBLEMS.values() if re.search(p.typed, low)]
    if len(found) == 2 and {p.key for p in found} == {"churn", "stopped buying"}:
        found = [PROBLEMS["stopped buying"]]  # "keep customers buying again" says more than "keep"
    return found[0] if len(found) == 1 else None
