"""The question box: what the AI can look up, and which answers are allowed through."""

import json
import uuid
from types import SimpleNamespace as NS

import numpy as np
import pandas as pd
import pytest

from app.assistant import agent, client, service
from app.assistant.agent import BadLookup, Lookups, unsupported, work_out
from app.assistant.client import FAILED, OFF, AssistantUnavailable, Call, Tool, Turn
from tests.test_assistant import gym  # noqa: F401

WORDS = {"past": "left", "present": "leave"}


def say(text, *charts):
    return Turn("", [Call("a", "answer", {"text": text, "charts": list(charts)})])


def look(name, **args):
    return Turn("", [Call("l", name, args)])


class Script:
    """Stands in for the AI: replies in order, and keeps everything it was told."""

    def __init__(self, *turns):
        self.turns, self.told = list(turns), []

    def _reply(self):
        turn = self.turns.pop(0) if len(self.turns) > 1 else self.turns[0]
        if isinstance(turn, Exception):
            raise turn
        return turn

    def ask(self, text):
        self.told.append(text)
        return self._reply()

    def answer(self, results):
        self.told.append(json.dumps([r for _, r, _ in results], ensure_ascii=False))
        return self._reply()


@pytest.fixture
def lookups():
    """Monthly members leave more, but only the newer ones. Colour means nothing."""
    rng = np.random.default_rng(3)
    n = 2000
    plan = rng.choice(["Monthly", "Yearly"], n)
    new = rng.choice(["Yes", "No"], n)
    rate = np.where((plan == "Monthly") & (new == "Yes"), 0.6, 0.1)
    df = pd.DataFrame({"plan": plan, "newMember": new, "colour": rng.choice(["Red", "Blue"], n)})
    y = pd.Series((rng.random(n) < rate).astype(int))
    contacts = [
        {"left": 12, "action_name": "Call them", "how": "Ask how it's going", "shared": "Plan: Monthly", "key": "k"}
    ]
    return Lookups(df, y, ["plan", "newMember", "colour"], WORDS, {}, lambda: contacts)


def run(lookups, name, **args):
    return lookups.run(Call("1", name, args))


def test_digs_into_one_kind_of_customer(lookups):
    new = [{"detail": "New member", "group": "Yes"}]
    old = [{"detail": "New member", "group": "No"}]
    r = run(lookups, "compare_groups", detail="Plan", among=new)
    mask = lookups.df["newMember"] == "Yes"
    truth = lookups.y[mask & (lookups.df["plan"] == "Monthly")]
    assert f"Monthly: {round(truth.mean() * 100)} in 100 left (of {len(truth):,})" in r["groups"]
    chart = lookups.charts[r["chart"]]
    assert {b["label"]: b["n"] for b in chart["bars"]}["Monthly"] == len(truth)
    assert chart["subtitle"] == "Only customers with New member: Yes"
    # Among older members plan makes no difference, and the figures aren't handed over
    r = run(lookups, "compare_groups", detail="Plan", among=old)
    assert "No clear difference" in r["result"] and "groups" not in r and "chart" not in r
    found = run(lookups, "find_differences", among=new)["differences"]
    assert [f["detail"] for f in found] == ["Plan"]


def test_bad_lookups_are_explained_not_run(lookups):
    for name, args in [
        ("compare_groups", {"detail": "Salary", "among": []}),
        ("compare_groups", {"detail": "Plan", "among": [{"detail": "Plan", "group": "Weekly"}]}),
        ("compare_groups", {"detail": "Plan", "among": "everyone"}),
        ("compare_groups", {"wrong": 1}),
        ("find_differences", {"among": [{"detail": "Plan", "group": "Monthly"}] * 3}),
        ("delete_everything", {}),
    ]:
        with pytest.raises(BadLookup):
            run(lookups, name, **args)


def test_too_few_people_gives_no_figures(lookups):
    small = Lookups(lookups.df[:100], lookups.y[:100], ["plan", "newMember"], WORDS, {}, lambda: None)
    among = [{"detail": "Plan", "group": "Monthly"}, {"detail": "New member", "group": "Yes"}]
    r = run(small, "find_differences", among=among)
    assert set(r) == {"looking_at", "result"}
    assert "hasn't made" in run(small, "contact_list")["result"]


def test_looks_up_then_answers(lookups):
    new = [{"detail": "New member", "group": "Yes"}]
    figure = run(lookups, "compare_groups", detail="Plan", among=new)
    lookups.steps.clear()
    chat = Script(
        look("compare_groups", detail="Plan", among=new),
        look("contact_list"),
        say("New monthly members leave most. Start with the 12 people to call.", figure["chart"], "made-up"),
    )
    r = work_out(chat, lookups, {"rate": "35 in 100"}, "Why?")
    assert r["steps"] == ["Compared Plan among customers with New member: Yes", "Checked who is left to contact"]
    assert [c["id"] for c in r["charts"]] == [figure["chart"]] and r["links"] == ["customers"]
    assert figure["groups"][0] in chat.told[1]


def test_invented_numbers_never_reach_the_owner(lookups):
    assert unsupported("1. About 1,200 left\n2. That's 36%", ["1200 left"]) == ["36"]
    chat = Script(say("About 41% leave."), say("35 in 100 leave."))
    assert work_out(chat, lookups, {"rate": "35 in 100"}, "How many?")["text"] == "35 in 100 leave."
    assert "41" in chat.told[1]
    with pytest.raises(AssistantUnavailable, match="couldn't check") as e:
        work_out(Script(say("About 41% leave.")), lookups, {"rate": "35 in 100"}, "How many?")
    assert e.value.spent


def test_an_answer_sent_with_lookups_waits(lookups):
    both = Turn("", [look("contact_list").calls[0], say("99 to call").calls[0]])
    chat = Script(both, say("77 to call"), say("12 to call"))
    assert work_out(chat, lookups, {}, "Who?")["text"] == "12 to call"


def test_stops_after_a_few_rounds(lookups):
    chat = Script(look("contact_list"))
    with pytest.raises(AssistantUnavailable):
        work_out(chat, lookups, {}, "Who?")
    assert len(chat.told) == agent.MAX_TURNS
    assert "No lookups left" in chat.told[-1]


def test_through_the_app(api, gym, monkeypatch):  # noqa: F811
    """One project, start to finish: privacy, Knowa's own numbers, the daily limit and failures."""
    ask = lambda q, *a: api.call("POST", f"{gym['path']}/ask", *a, json={"question": q})  # noqa: E731
    story = api.call("GET", f"{gym['path']}/story")
    finding = story["findings"][0]
    seen = {}

    def script(*turns):
        chat = Script(*turns)

        def open_chat(system, tools, **k):
            seen.update(system=system, tools=tools, chat=chat)
            return chat

        monkeypatch.setattr(service, "open_chat", open_chat)

    pick = f"group:{finding['column']}"
    script(
        look("find_differences", among=[]),
        look("compare_groups", detail=finding["label"], among=[]),
        look("contact_list"),
        say("Monthly members leave most.", "made-up", pick, pick, "ranking"),
    )
    r = ask("Why do people leave?")
    assert [c["id"] for c in r["charts"]] == [pick, "ranking"]
    assert [b["label"] for b in r["charts"][0]["bars"]] == [g["text"] for g in finding["groups"]]
    assert r["charts"][0]["reference"]["value"] == story["rate"]
    assert r["charts"][1]["bars"][0]["value"] == story["top_fifth"]["rate"]
    assert len(r["steps"]) == 3

    told = " ".join([*seen["chat"].told, seen["system"], *(json.dumps(t.schema) + t.description for t in seen["tools"])])
    assert "SECRET" not in told and gym["customer"]["prediction_id"] not in told
    assert "customer_id" not in told and "Customer id" not in told
    facts = json.loads(seen["chat"].told[0].split("Fact sheet:\n")[1].split("\n\nThe owner asks")[0])
    assert facts["past_customers"]["uploaded"] == 600
    assert set(facts["did contacting work"]) == {"verdict", "customers needed for a clear answer"}

    # The question above counted once. One that got no reply doesn't count; one that failed midway does
    monkeypatch.setattr(service.get_settings(), "assistant_daily_limit", 2)
    for _ in range(3):
        script(AssistantUnavailable(OFF))
        assert ask("Why?!", 503)["detail"] == OFF
    script(look("contact_list"), AssistantUnavailable(FAILED))
    ask("Who next?", 503)
    script(say("Hello"))
    assert "today's 2" in ask("And now?", 429)["detail"]


TOOLS = [Tool("contact_list", "Who", {"type": "object", "properties": {}, "required": [], "additionalProperties": False})]


def test_claude_conversation(monkeypatch):
    import anthropic

    first = [NS(type="thinking", thinking="", signature="s"), NS(type="tool_use", id="t1", name="contact_list", input={})]
    replies = [NS(stop_reason="tool_use", content=first), NS(stop_reason="end_turn", content=[NS(type="text", text="Hi")])]
    sent = []

    class Fake:
        def __init__(self, **kw):
            self.beta = NS(messages=self)

        def create(self, **kw):
            sent.append({**kw, "messages": list(kw["messages"])})
            return replies.pop(0)

    monkeypatch.setattr(anthropic, "Anthropic", Fake)
    monkeypatch.setattr(client.get_settings(), "assistant_provider", "claude")
    chat = client.open_chat("sys", TOOLS)
    turn = chat.ask("Who?")
    assert turn.calls == [Call("t1", "contact_list", {})]
    assert chat.answer([(turn.calls[0], {"left": 3}, False)]).text == "Hi"
    assert sent[1]["messages"][1]["content"] is first  # thinking goes back unchanged
    result = sent[1]["messages"][2]["content"][0]
    assert result["tool_use_id"] == "t1" and json.loads(result["content"]) == {"left": 3}
    assert sent[0]["tools"][0]["strict"] and "tool_choice" not in sent[0]


@pytest.fixture
def google(monkeypatch):
    """Gemini with the network replaced, so the real library still checks what we send."""
    from google import genai

    settings = client.get_settings()
    monkeypatch.setattr(settings, "assistant_provider", "gemini")
    monkeypatch.setattr(settings, "assistant_model", "")
    monkeypatch.setattr(settings, "gemini_api_key", "test-only")
    state = NS(sent=[], replies=[], made={})

    class Fake:
        def __init__(self, **kw):
            state.made, self.models = kw, self

        def generate_content(self, **kw):
            state.sent.append({**kw, "contents": list(kw["contents"])})
            reply = state.replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

    monkeypatch.setattr(genai, "Client", Fake)
    return state


def reply(*parts, reason="STOP"):
    from google.genai import types

    content = types.Content(role="model", parts=list(parts))
    return types.GenerateContentResponse(candidates=[types.Candidate(content=content, finish_reason=reason)])


def test_gemini_conversation(google):
    from google.genai import types

    call = types.Part(function_call=types.FunctionCall(id="g1", name="contact_list", args={}), thought_signature=b"sig")
    google.replies = [reply(call), reply(types.Part(text="hmm", thought=True), types.Part(text="Hi"))]
    chat = client.open_chat("sys", TOOLS)
    turn = chat.ask("Who?")
    assert turn.calls == [Call("g1", "contact_list", {})]
    assert chat.answer([(turn.calls[0], {"left": 3}, False)]).text == "Hi"
    back = google.sent[1]["contents"]
    assert back[1].parts[0].thought_signature == b"sig"
    assert back[2].parts[0].function_response.id == "g1"
    assert back[2].parts[0].function_response.response == {"result": {"left": 3}}
    assert google.sent[0]["model"] == "gemini-3.8-flash" and google.made["api_key"] == "test-only"
    assert google.sent[0]["config"].automatic_function_calling.disable


def test_gemini_problems_become_sentences(google, monkeypatch):
    from google.genai import errors, types

    google.replies = [reply(types.Part(text='{"a": 1}'))]
    assert client.write("s", "p", schema={"type": "object"}) == {"a": 1}
    error = lambda code, text: errors.APIError(code, {"error": {"code": code, "message": text, "status": "X"}})  # noqa: E731
    for problem, sentence in [
        (error(400, "API key not valid"), "isn't set up"),
        (error(429, "quota"), "free use has run out"),
        (error(500, "oops"), "couldn't answer"),
        (ConnectionError("down"), "couldn't answer"),
        (reply(reason="SAFETY"), "can't write"),
        (reply(types.Part(text="half"), reason="MAX_TOKENS"), "couldn't answer"),
        (types.GenerateContentResponse(candidates=[]), "can't write"),
    ]:
        google.replies = [problem]
        with pytest.raises(AssistantUnavailable, match=sentence):
            client.write("s", "p")
    # A Claude key is no help when Gemini is chosen, and nothing switches by itself
    monkeypatch.setattr(client.get_settings(), "gemini_api_key", "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-only")
    assert client.available() is False
