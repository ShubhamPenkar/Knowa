"""Clearing a list one response at a time."""

import csv
import io
import re
from urllib.parse import quote

from app.assistant import service
from app.db.models import ProjectPrediction
from app.recommendations.action_catalog import get_all_actions
from app.recommendations.responses import RESPONSES, response
from tests.test_routine import gym  # noqa: F401  (fixture)


def test_clear_a_whole_group_and_take_it_back(api, gym, monkeypatch):  # noqa: F811
    path = gym["path"]
    run = api.call("POST", f"{path}/lists/from-first-file", json={"capacity": 60})
    base = f"{path}/lists/{run['id']}"
    groups = lambda: api.call("GET", f"{base}/groups")  # noqa: E731
    before = groups()
    everyone = run["groups"]["treat"]["customers"]
    assert sum(g["left"] for g in before) == everyone
    for g in before:
        page = api.call("GET", f"{base}/customers?todo=true&group={quote(g['key'])}&limit=200")
        assert page["total"] == g["left"]
        assert {c["action_code"] for c in page["customers"]} == {g["action_code"]}
        assert g["message"] and g["how"]
    # The most urgent person is in the first group
    assert api.call("GET", f"{base}/customers?todo=true&limit=1")["customers"][0]["action_code"] == before[0]["action_code"]

    g = max(before, key=lambda g: g["left"])
    text = api.client.get(f"/api{base}/download?group={quote(g['key'])}", headers=api.headers).text
    assert len(list(csv.DictReader(io.StringIO(text)))) == g["left"]

    # The model hears about the response, never about the people
    sent = []
    monkeypatch.setattr(service, "write", lambda system, prompt, **_: sent.append(prompt) or "Hi [first name]")
    api.call("POST", f"{base}/draft", json={"group": g["key"], "channel": "text"})
    ids = {c["entity_id"] for c in api.call("GET", f"{base}/customers?limit=200")["customers"]}
    assert g["action_name"] in sent[0] and not any(re.search(rf"\b{re.escape(i)}\b", sent[0]) for i in ids)
    api.call("POST", f"{base}/draft", 404, json={"group": "made_up"})

    done = api.call("POST", f"{base}/follow-ups", json={"group": g["key"]})
    assert done["created"] == g["left"] == len(done["prediction_ids"])
    assert g["key"] not in {x["key"] for x in groups()}
    # Home counts everyone who is left, however many were cleared
    week = api.call("GET", f"{path}/briefing")["list"]
    assert week["left"] == everyone - g["left"]
    assert bool(week["top"]) == bool(week["left"])

    # Someone wrote a note on one of them, so that one stays contacted
    noted = done["prediction_ids"][0]
    follow_up = api.call("GET", f"{path}/customers/{noted}")["follow_up"]["id"]
    api.call("POST", f"{path}/decisions/{follow_up}/check-in", json={"notes": "Called", "schedule_next": False})
    back = api.call("POST", f"{base}/follow-ups/undo", json={"prediction_ids": done["prediction_ids"]})
    assert back == {"undone": g["left"] - 1, "kept": 1}
    assert sum(x["left"] for x in groups()) == everyone - 1


def test_messages_are_safe_to_send():
    known = {a.code for d in ("telco", "generic", "reminder", "service") for a in get_all_actions(d)}
    assert set(RESPONSES) == known - {"monitor_only"}
    for r in map(response, RESPONSES):
        assert not re.search(r"[{}]", r.message)
        assert "[first name]" in r.message and "[your name]" in r.message
        assert not re.search(r"risk|predict|noticed|flagged|score|likely|leaving", r.message, re.I)
    # An unsolved problem is never answered with a mass message
    assert not response("resolve_open_issue").together
    assert response("someone's own action").message is None
    assert "your payment is coming up" in response("early_reminder", "late payment").message
    assert "another day or time" in response("easier_arrangement", "missed appointment").message


def test_people_left_over_do_not_make_the_next_list_longer(api, gym):  # noqa: F811
    path = gym["path"]
    make = lambda: api.call("POST", f"{path}/lists/from-first-file", json={"capacity": 20})  # noqa: E731
    left = lambda run: api.call("GET", f"{path}/lists/{run['id']}/customers?todo=true&limit=200")  # noqa: E731
    first = make()
    old = [c["entity_id"] for c in left(first)["customers"]]
    api.call("POST", f"{path}/lists/{first['id']}/follow-ups", json={"top_n": 5})
    second = left(make())
    # The leftovers are still there, and only the five free places were filled
    assert set(old[5:]) <= {c["entity_id"] for c in second["customers"]}
    assert len(old) - 5 < second["total"] <= 20
    assert left(make())["total"] <= 20


def test_an_offer_is_split_by_what_people_share(api, gym):  # noqa: F811
    path = gym["path"]
    run = api.call("POST", f"{path}/lists/from-first-file", json={"capacity": 60})
    base = f"{path}/lists/{run['id']}"
    with api.Session() as db:
        db.query(ProjectPrediction).filter_by(scoring_run_id=run["id"], arm="treat").update(
            {"planned_action_code": "tailored_offer"}
        )
        db.commit()
    groups = api.call("GET", f"{base}/groups")
    assert len(groups) > 1 and sum(g["left"] for g in groups) == run["groups"]["treat"]["customers"]
    seen = set()
    for g in groups:
        assert g["together"] == bool(g["shared"])
        page = api.call("GET", f"{base}/customers?todo=true&group={quote(g['key'])}&limit=200")
        ids = {c["prediction_id"] for c in page["customers"]}
        assert len(ids) == g["left"] and not ids & seen
        seen |= ids
    done = api.call("POST", f"{base}/follow-ups", json={"group": groups[0]["key"]})
    assert done["created"] == groups[0]["left"]
    assert [g["key"] for g in api.call("GET", f"{base}/groups")] == [g["key"] for g in groups[1:]]
