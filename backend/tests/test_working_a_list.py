"""Working through a list a few people at a time: tick off, undo, look up, download."""

import csv
import io

from app.db.models import ProjectPrediction
from tests.test_routine import gym  # noqa: F401  (fixture)


def test_work_through_a_list_a_few_at_a_time(api, gym):  # noqa: F811
    path = gym["path"]
    run = api.call("POST", f"{path}/lists/from-first-file", json={"capacity": 20})
    base = f"{path}/lists/{run['id']}"
    todo = lambda: api.call("GET", f"{base}/customers?todo=true&limit=5")  # noqa: E731
    first = todo()
    total = first["total"]
    assert total == run["groups"]["treat"]["customers"] and len(first["customers"]) == 5
    assert first["customers"][0]["action_description"]

    # Ticking five off brings up five different people
    ids = [c["prediction_id"] for c in first["customers"]]
    api.call("POST", f"{base}/follow-ups", json={"prediction_ids": ids})
    second = todo()
    assert second["total"] == total - 5
    assert not {c["prediction_id"] for c in second["customers"]} & set(ids)

    # A slip can be taken back
    follow_up = api.call("GET", f"{path}/customers/{ids[0]}")["follow_up"]
    assert api.call("POST", f"{path}/decisions/{follow_up['id']}/undo")["status"] == "cancelled"
    assert todo()["customers"][0]["prediction_id"] == ids[0]

    # Record a result from the follow-ups page, then correct it
    other = api.call("GET", f"{path}/customers/{ids[1]}")["follow_up"]["id"]
    board = api.call("GET", "/projects/decisions/portfolio")
    row = next(d for d in board["upcoming"] if d["id"] == other)
    assert row["words"] == {"past": "left", "present": "leave"}
    done = {"actual_outcome": "positive", "close": True, "schedule_next": False}
    api.call("POST", f"{path}/decisions/{other}/check-in", json=done)
    assert todo()["total"] == total - 4
    assert api.call("POST", f"{path}/decisions/{other}/undo")["status"] == "committed"
    with api.Session() as db:
        assert db.get(ProjectPrediction, ids[1]).actual_outcome is None
    api.call("POST", f"{path}/decisions/{other}/check-in", json={**done, "actual_outcome": "negative"})

    # Notes are someone's work, so they are never thrown away by an undo
    noted = api.call("GET", f"{path}/customers/{ids[2]}")["follow_up"]["id"]
    api.call("POST", f"{path}/decisions/{noted}/check-in", json={"notes": "Called", "schedule_next": False})
    api.call("POST", f"{path}/decisions/{noted}/undo", 400)

    # Look someone up. Symbols are just text.
    name = first["customers"][3]["entity_id"]
    assert name in {c["entity_id"] for c in api.call("GET", f"{base}/customers?search={name.lower()}")["customers"]}
    assert api.call("GET", f"{base}/customers?search=%25")["total"] == 0

    text = api.client.get(f"/api{base}/download", headers=api.headers).content.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert len(rows) == total
    assert [r["Status"] for r in rows].count("Done") == 1 and rows[0]["What to do"]


def test_download_cannot_run_as_a_formula(api, gym):  # noqa: F811
    path = gym["path"]
    df = gym["df"].drop(columns="left").assign(member=[f"=cmd{i}" for i in range(len(gym["df"]))])
    run = api.upload(f"{path}/lists", df, id_column="member", capacity=5)
    text = api.client.get(f"/api{path}/lists/{run['id']}/download", headers=api.headers).text
    assert "'=cmd" in text and "\n=cmd" not in text
