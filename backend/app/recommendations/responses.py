"""How to carry out each suggested response, and a message ready to send.

``together`` means one message suits everyone who needs this response, so the
owner can clear the whole group at once. The rest need a conversation of their
own: a mass message to people with an unsolved problem would do harm.

Messages say nothing about risk or about being picked, and claim nothing Knowa
can't know. Anything only the owner knows is left in [brackets].
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional


@dataclass(frozen=True)
class Response:
    together: bool = False
    message: Optional[str] = None
    how: Optional[str] = None  # plainer than the catalog's own description


def _note(body: str) -> str:
    return f"Hi [first name],\n\n{body}\n\n[your name]"


RESPONSES: dict[str, Response] = {
    "early_reminder": Response(True, _note(
        "A friendly reminder that your {thing} is coming up on [date]. "
        "If anything about it doesn't work for you, just reply and we'll sort it out.")),
    "easier_arrangement": Response(True, _note(
        "Your {thing} is coming up on [date]. If {easier} would be easier, reply and tell me "
        "what would suit you.")),
    "discount_10": Response(True, _note(
        "Thank you for being a customer. We'd like to give you 10% off until [end date]. "
        "Reply \"yes\" and we'll add it for you."),
        "Offer about 10% off for a short time, with a clear end date."),
    "discount_20": Response(True, _note(
        "Thank you for being a customer. We'd like to give you 20% off until [end date]. "
        "Reply \"yes\" and we'll add it for you."),
        "Offer about 20% off for a short time, with a clear end date."),
    "plan_optimization": Response(True, _note(
        "We'd like to check you're on the plan that suits you best, and not paying for anything "
        "you don't use. Would you like us to take a look? Just reply \"yes\"."),
        "Offer to check whether a different plan would suit them better."),
    "upgrade_contract_1yr": Response(True, _note(
        "If you're planning to stay with us, a 1-year plan comes with [what they get]. There's no "
        "pressure, but if you'd like the details, just reply."),
        "Offer something worthwhile in return for a 1-year plan."),
    "upgrade_contract_2yr": Response(True, _note(
        "If you're planning to stay with us, a 2-year plan comes with [what they get]. There's no "
        "pressure, but if you'd like the details, just reply."),
        "Offer something worthwhile in return for a 2-year plan."),
    "add_tech_support": Response(True, _note(
        "We'd like you to try our tech support free until [end date], so there's someone to call "
        "when something isn't working. Reply \"yes\" to start."),
        "Offer a free trial of tech support."),
    "add_security": Response(True, _note(
        "We'd like you to try our online security free until [end date]. Reply \"yes\" to start."),
        "Offer a free trial of online security."),
    "autopay_incentive": Response(True, _note(
        "Would you like to pay automatically, so there's one less thing to remember? "
        "Set it up here: [link]. If you'd like a hand, just reply."),
        "Invite them to pay automatically."),
    "engagement_campaign": Response(True, _note(
        "Is there anything we could do to make [your product or service] more useful to you? "
        "I'm happy to show you a few things in a quick call. Just reply with a time that suits."),
        "Remind them what you offer, and offer to help them use it."),
    "re_engagement_help": Response(True, _note(
        "I'd like to help you get more out of [your product or service]. Would a short session "
        "with one of us be useful? Reply with a day that suits and we'll set it up.")),
    "loyalty_program": Response(True, _note(
        "Thank you for staying with us. As a small thank-you, we'd like to give you "
        "[your thank-you]. Nothing to do on your side."),
        "Thank them for staying, without making it about a discount."),
    "check_in_light": Response(True, _note(
        "I just wanted to check in. How are things going with us? "
        "If anything could be better, reply and tell me."),
        "A short, friendly message asking how things are going."),
    "resolve_open_issue": Response(False, _note(
        "I'm following up on [their problem]. I'll be looking after it myself, and I'll update you "
        "by [date]. Is there anything I should know?")),
    "personal_outreach": Response(False, _note(
        "I wanted to ask you personally how things are going with us, and whether anything is "
        "getting in the way. When would be a good time for a quick call?")),
    "proactive_support_call": Response(False, _note(
        "I'd like to give you a quick call to see how things are going and whether we can help "
        "with anything. When would suit you?"),
        "Call them to ask how things are going and what you can fix."),
    "tailored_offer": Response(False, _note(
        "Thank you for being a customer. We've put together an offer we think will suit you: "
        "[the offer]. It's open until [end date]. Shall I set it up for you?"),
        "Make an offer that fits what these people have in common, with an end date."),
    "vip_upgrade": Response(False, _note(
        "You're an important customer to us, so from now on you can contact me directly: "
        "[your number]. Is there anything I can help with today?"),
        "Give them someone to contact directly, and put their requests first."),
}

# These have to fit the person, so people are grouped by what they have in common
SPLIT_BY_SIGN = ("tailored_offer",)

NONE = Response()  # an owner's own action, or one about staff: no ready message


_PAYMENT = {"thing": "payment", "easier": "another date, or paying in smaller parts,"}
_WORDS = {
    "default": _PAYMENT,
    "late payment": _PAYMENT,
    "missed appointment": {"thing": "appointment", "easier": "another day or time"},
}
_UNKNOWN = {"thing": "[payment or appointment]", "easier": "another date"}


def response(code: Optional[str], problem: Optional[str] = None) -> Response:
    """The response, worded for the owner's problem when it is a known one."""
    r = RESPONSES.get(code or "", NONE)
    if not r.message:
        return r
    words = _WORDS.get((problem or "").strip().lower(), _UNKNOWN)
    return replace(r, message=r.message.format(**words))
