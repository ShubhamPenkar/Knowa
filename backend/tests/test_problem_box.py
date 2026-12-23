"""Typing a problem: what gets chosen, what gets refused, and what Claude can see."""

import json
import uuid

import pandas as pd
import pytest

from app.assistant import planner, service
from app.assistant.client import AssistantUnavailable
from app.assistant.planner import shareable
from app.insights.problems import PROBLEMS, cannot, match
from app.recommendations import detect_domain
from app.recommendations.action_catalog import get_catalog
from tests.test_owner_view import sample


@pytest.mark.parametrize(
    "text, key",
    [
        ("Members keep cancelling after a few months", "churn"),
        ("why am I losing customers", "churn"),
        ("How do I keep my customers?", "churn"),
        ("Who won't come back to buy again?", "stopped buying"),
        ("people buy once and don’t come back", "stopped buying"),
        ("Who is likely to pay late?", "late payment"),
        ("customers keep paying late", "late payment"),
        ("Which borrowers won't pay the loan back", "default"),
        ("people keep sending products back", "product return"),
        ("too many patients miss their appointments", "missed appointment"),
        ("lots of no-shows", "missed appointment"),
        ("who will buy the new plan", "purchase"),
        ("help me with bananas", None),
        ("they complain and then they leave", None),  # two problems: ask
    ],
)
def test_matches_the_problem_or_asks(text, key):
    found = match(text)
    assert (found.key if found else None) == key


@pytest.mark.parametrize("text", ["Why are sales dropping?", "forecast next quarter", "How much will they spend?"])
def test_says_what_it_cannot_do(text):
    assert cannot(text) and match(text) is None


def test_examples_on_screen_are_understood():
    assert all(match(t) for t in ("Why are customers leaving?", "Who is likely to pay late?"))


def test_nobody_who_may_miss_a_payment_is_offered_a_discount():
    for key in ("default", "late payment", "missed appointment"):
        actions = get_catalog(detect_domain(target_description=key, feature_columns=["tenure", "contract", "techsupport"]))
        assert "tailored_offer" not in actions and "early_reminder" in actions
    assert detect_domain(target_description="churn") == "generic"


def test_claude_never_sees_people():
    n = 100
    df = pd.DataFrame(
        {
            "customer_name": [f"Priya {i}" for i in range(n)],
            "account_manager": ["Ravi", "Meena"] * 50,
            "handled": ["a@b.com", "c@d.com"] * 50,
            "referred": ["Asha"] + ["None", "Shop"] * 49 + ["None"],
            "fee": range(n),
            "late": ["Yes", "No"] * 50,
        }
    )
    seen = shareable(df)
    text = json.dumps(seen)
    assert not any(x in text for x in ("Priya", "Ravi", "@", "Asha"))
    assert seen["late"] == {"answers": ["Yes", "No"]}


@pytest.fixture
def bills(api):
    api.signup(f"bills-{uuid.uuid4().hex[:8]}")
    df, y = sample(600)
    df = df.drop(columns="planCopy").assign(
        customer_id=[f"SECRET{i}" for i in range(600)], late=y.map({1: "Yes", 0: "No"})
    )
    return api.upload("/datasets", df, name="bills"), df, y


def ask(api, data, problem):
    return api.call("POST", f"/datasets/{data['id']}/plan", json={"problem": problem})


def test_rules_plan_without_ai(api, bills, monkeypatch):
    def off(*a, **k):
        raise AssistantUnavailable("off")

    monkeypatch.setattr(service, "write", off)
    data, _, y = bills
    plan = ask(api, data, "Who is likely to pay late?")
    assert (plan["problem"], plan["column"], plan["answer"]) == ("late payment", "late", "Yes")
    assert (plan["happened"], plan["customers"], plan["source"]) == (int(y.sum()), 600, "rules")
    # The right problem but no column for it: ask, never guess
    assert ask(api, data, "why do people leave")["column"] is None
    assert ask(api, data, "")["problem"] == "churn"
    refused = ask(api, data, "Why are sales dropping?")
    assert not refused["supported"] and "over time" in refused["message"]


def test_ai_can_only_pick_what_is_in_the_file(api, bills, monkeypatch):
    data, _, _ = bills
    sent, reply = [], {}

    def fake(system, prompt, **kwargs):
        sent.append(prompt)
        return dict(reply)

    monkeypatch.setattr(service, "write", fake)
    reply.update(problem="late payment", column="late", answer="Yes")
    assert ask(api, data, "cash comes in weeks after I invoice")["source"] == "ai"
    assert "SECRET" not in sent[0]
    reply.update(column="made_up")
    assert ask(api, data, "x")["column"] is None
    reply.update(column="late", answer="Maybe")
    assert ask(api, data, "x")["answer"] is None
    reply.update(problem="none")
    assert ask(api, data, "write me a poem")["supported"] is False


def test_late_payers_from_question_to_contact_list(api, bills):
    data, df, y = bills
    project = api.call(
        "POST",
        "/projects",
        json={
            "name": "bills",
            "dataset_id": data["id"],
            "target_column": "late",
            "target_positive_label": "Yes",
            "target_description": "late payment",
            "description": "Who is likely to pay late?",
            "outcome_direction": "prevent",
            "feature_columns": [c for c in df if c != "late"],
        },
    )
    path = f"/projects/{project['id']}"
    api.call("POST", f"{path}/train")
    story = api.call("GET", f"{path}/story")
    assert story["words"] == {"past": "paid late", "present": "pay late"}
    assert story["problem"] == "Who is likely to pay late?"
    run = api.call("POST", f"{path}/lists/from-first-file", json={"capacity": 20})
    assert run["name"].startswith("From your first file")
    page = api.call("GET", f"{path}/lists/{run['id']}/customers?arm=treat")
    actions = {c["action_name"] for c in page["customers"]}
    assert actions and not actions & {"Tailored offer", "Personal call or message"}


def test_every_problem_reads_as_a_sentence():
    for p in PROBLEMS.values():
        assert p.past != p.present or p.key in ("default",)
        assert not p.past.startswith(("did", "were"))
