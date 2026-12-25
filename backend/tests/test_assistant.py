"""AI help: what reaches the model, and what the owner sees when it can't answer."""

import json
import uuid

import pytest

from app.assistant import client, service
from app.assistant.client import OFF, AssistantUnavailable
from tests.test_owner_view import sample


@pytest.fixture
def sent(monkeypatch):
    """Record each request instead of calling Claude."""
    class Calls(list):
        pass

    calls = Calls()

    def fake(system, prompt, **kwargs):
        calls.append({"system": system, "prompt": prompt, **kwargs})
        if kwargs.get("schema"):
            return {"answer": "Monthly members leave most.", "charts": pick}
        return "Hi [first name], how are things?"

    pick = ["made-up", "ranking", "ranking"]
    calls.pick = pick  # tests can change what the "model" picks

    monkeypatch.setattr(service, "write", fake)
    return calls


@pytest.fixture
def gym(api):
    api.signup(f"ai-{uuid.uuid4().hex[:8]}")
    df, y = sample(600)
    df = df.drop(columns="planCopy").assign(
        customer_id=[f"SECRET{i}" for i in range(600)], left=y.map({1: "Yes", 0: "No"})
    )
    data = api.upload("/datasets", df, name="members")
    project = api.call(
        "POST",
        "/projects",
        json={
            "name": "members",
            "dataset_id": data["id"],
            "target_column": "left",
            "target_positive_label": "Yes",
            "target_description": "churn",
            "feature_columns": [c for c in df if c != "left"],
        },
    )
    path = f"/projects/{project['id']}"
    api.call("POST", f"{path}/train")
    run = api.upload(f"{path}/lists", df.drop(columns="left"), id_column="customer_id")
    page = api.call("GET", f"{path}/lists/{run['id']}/customers?arm=treat")
    chosen = next(c for c in page["customers"] if c["signs"])
    return {"path": path, "customer": chosen}


def test_draft_sends_facts_but_not_who(api, gym, sent):
    c = gym["customer"]
    r = api.call("POST", f"{gym['path']}/customers/{c['prediction_id']}/draft", json={"channel": "text"})
    assert r["text"].startswith("Hi [first name]")
    assert r["based_on"][:3] == c["signs"]
    prompt = sent[0]["prompt"]
    assert "SECRET" not in prompt and c["prediction_id"] not in prompt
    assert all(s in prompt for s in c["signs"])
    assert "text message" in prompt


def test_answer_uses_calculated_numbers(api, gym, sent):
    api.call("POST", f"{gym['path']}/ask", json={"question": "Why do people leave?"})
    prompt = sent[0]["prompt"]
    facts = json.loads(prompt.split("Fact sheet:\n")[1].split("\n\nThe owner asks")[0])
    assert facts["past_customers"]["uploaded"] == 600
    assert facts["groups that differ most"]
    # Nothing is clear yet, so there are no half-results to repeat
    assert set(facts["did contacting work"]) == {"verdict", "customers needed for a clear answer"}
    assert "SECRET" not in prompt
    assert prompt.endswith("Why do people leave?")
    assert "Never do arithmetic" in sent[0]["system"]


def test_answer_charts_come_from_knowa(api, gym, sent):
    r = api.call("POST", f"{gym['path']}/ask", json={"question": "Does the ranking work?"})
    assert r["text"] == "Monthly members leave most."
    # Unknown and repeated picks are dropped; the numbers are Knowa's own
    assert [c["id"] for c in r["charts"]] == ["ranking"]
    story = api.call("GET", f"{gym['path']}/story")
    bars = r["charts"][0]["bars"]
    assert bars[0]["value"] == story["top_fifth"]["rate"]
    assert bars[1]["value"] == story["top_fifth"]["everyone"]

    schema = sent[0]["schema"]["properties"]["charts"]["items"]
    finding = story["findings"][0]
    assert "ranking" in schema["enum"] and f"group:{finding['column']}" in schema["enum"]

    sent.pick[:] = [f"group:{finding['column']}"]
    chart = api.call("POST", f"{gym['path']}/ask", json={"question": "Who leaves?"})["charts"][0]
    assert [b["label"] for b in chart["bars"]] == [g["text"] for g in finding["groups"]]
    assert chart["reference"]["value"] == story["rate"]


def test_plain_message_when_ai_is_off(api, gym, monkeypatch):
    def off(*a, **k):
        raise AssistantUnavailable(OFF)

    monkeypatch.setattr(service, "write", off)
    monkeypatch.setattr(service.get_settings(), "assistant_daily_limit", 1)
    for _ in range(3):  # failed requests don't use up the allowance
        r = api.call("POST", f"{gym['path']}/ask", 503, json={"question": "Why?!"})
    assert r["detail"] == OFF


def test_daily_limit(api, gym, sent, monkeypatch):
    monkeypatch.setattr(service.get_settings(), "assistant_daily_limit", 2)
    for _ in range(2):
        api.call("POST", f"{gym['path']}/ask", json={"question": "What now?"})
    assert "today's 2" in api.call("POST", f"{gym['path']}/ask", 429, json={"question": "And now?"})["detail"]
    assert len(sent) == 2


def test_strangers_and_bad_input(api, gym, sent):
    c = gym["customer"]
    api.call("POST", f"{gym['path']}/ask", 422, json={"question": "x"})
    api.signup(f"stranger-{uuid.uuid4().hex[:8]}")
    api.call("POST", f"{gym['path']}/customers/{c['prediction_id']}/draft", 404, json={"channel": "email"})
    api.call("POST", f"{gym['path']}/ask", 404, json={"question": "Why do they leave?"})
    assert sent == []


def test_status_and_switch(api, monkeypatch):
    api.signup(f"status-{uuid.uuid4().hex[:8]}")
    assert api.call("GET", "/assistant")["available"] is True
    monkeypatch.setattr(client.get_settings(), "assistant_enabled", False)
    assert api.call("GET", "/assistant")["available"] is False
    with pytest.raises(AssistantUnavailable, match="isn't set up"):
        client.write("s", "p")


def test_refusal_and_auth_errors_become_sentences(monkeypatch):
    import anthropic

    class Block:
        type, text = "text", "ok"

    class Reply:
        def __init__(self, stop):
            self.stop_reason, self.content = stop, [Block()]

    seen = {}

    class Fake:
        def __init__(self, **kw):
            self.beta = self
            self.messages = self

        def create(self, **kw):
            seen.update(kw)
            return outcome()

    monkeypatch.setattr(anthropic, "Anthropic", Fake)
    outcome = lambda: Reply("end_turn")  # noqa: E731
    assert client.write("s", "p") == "ok"
    assert seen["model"] == "claude-opus-5-5" and seen["fallbacks"] == "default"
    outcome = lambda: Reply("refusal")  # noqa: E731
    with pytest.raises(AssistantUnavailable, match="can't write"):
        client.write("s", "p")

    def no_key():
        raise anthropic.CredentialsError("no credentials")

    outcome = no_key
    with pytest.raises(AssistantUnavailable, match="isn't set up"):
        client.write("s", "p")


def test_no_credentials_at_all(monkeypatch, tmp_path):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    # Also hide any saved sign-in, so this never makes a real, billed request
    for name in ("ANTHROPIC_CONFIG_DIR", "HOME", "USERPROFILE", "XDG_CONFIG_HOME", "APPDATA"):
        monkeypatch.setenv(name, str(tmp_path))
    with pytest.raises(AssistantUnavailable, match="isn't set up"):
        client.write("s", "p")
