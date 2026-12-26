"""AI help: what reaches the model, and what the owner sees when it can't answer."""

import uuid

import pytest

from app.assistant import client, service
from app.assistant.client import AssistantUnavailable
from tests.test_owner_view import sample


@pytest.fixture
def sent(monkeypatch):
    """Record each request instead of calling Claude."""
    class Calls(list):
        pass

    calls = Calls()

    def fake(system, prompt, **kwargs):
        calls.append({"system": system, "prompt": prompt, **kwargs})
        return "Hi [first name], how are things?"

    def no_chat(*a, **k):
        raise AssertionError("asked the AI")

    monkeypatch.setattr(service, "write", fake)
    monkeypatch.setattr(service, "open_chat", no_chat)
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


def test_strangers_and_bad_input(api, gym, sent):
    c = gym["customer"]
    api.call("POST", f"{gym['path']}/ask", 422, json={"question": "x"})
    api.signup(f"stranger-{uuid.uuid4().hex[:8]}")
    api.call("POST", f"{gym['path']}/customers/{c['prediction_id']}/draft", 404, json={"channel": "email"})
    api.call("POST", f"{gym['path']}/ask", 404, json={"question": "Why do they leave?"})
    assert sent == []


def test_status_and_switch(api, monkeypatch):
    monkeypatch.setattr(client.get_settings(), "assistant_provider", "claude")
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
    monkeypatch.setattr(client.get_settings(), "assistant_provider", "claude")
    monkeypatch.setattr(client.get_settings(), "assistant_model", "")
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
    monkeypatch.setattr(client.get_settings(), "assistant_provider", "claude")
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    # Also hide any saved sign-in, so this never makes a real, billed request
    for name in ("ANTHROPIC_CONFIG_DIR", "HOME", "USERPROFILE", "XDG_CONFIG_HOME", "APPDATA"):
        monkeypatch.setenv(name, str(tmp_path))
    with pytest.raises(AssistantUnavailable, match="isn't set up"):
        client.write("s", "p")
