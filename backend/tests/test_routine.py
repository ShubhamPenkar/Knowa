"""Weekly routine: a linked sheet keeps the list, the results and the briefing up to date."""

import socket
import uuid
from datetime import timedelta

import httpx
import pytest

from app.db.models import ScoringRun
from app.services import routine_service, sheet_link
from app.services.sheet_link import LinkError, csv_url, fetch_table
from tests.test_owner_view import sample

N = 600


# ------------------------------------------------------------------ the link


def test_google_sheet_links_become_csv_downloads():
    link = "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz012345/edit#gid=77"
    assert csv_url(link) == (
        "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz012345/export?format=csv&gid=77"
    )
    assert csv_url("https://example.com/members.csv") == "https://example.com/members.csv"


@pytest.mark.parametrize(
    "url",
    ["http://example.com/a.csv", "https://127.0.0.1/a.csv", "https://10.1.2.3/a.csv",
     "https://169.254.169.254/latest", "https://example.com:8443/a.csv", "https://u:p@example.com/a"],
)
def test_unsafe_links_are_refused(url):
    with pytest.raises(LinkError):
        fetch_table(url)


@pytest.fixture
def web(monkeypatch):
    """A pretend internet: public.example serves pages, internal.example is private."""
    pages = {}

    def resolve(host, *args, **kwargs):
        ip = "10.0.0.9" if host == "internal.example" else "93.184.215.14"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))]

    real_client = httpx.Client

    def client(**kwargs):
        return real_client(transport=httpx.MockTransport(lambda req: pages[str(req.url)]), **kwargs)

    monkeypatch.setattr(sheet_link.socket, "getaddrinfo", resolve)
    monkeypatch.setattr(sheet_link.httpx, "Client", client)
    return pages


def test_redirects_to_private_addresses_are_refused(web):
    web["https://public.example/a.csv"] = httpx.Response(302, headers={"location": "https://internal.example/x"})
    web["https://internal.example/x"] = httpx.Response(200, text="id,a\n1,2\n")
    with pytest.raises(LinkError, match="private"):
        fetch_table("https://public.example/a.csv")


def test_private_sheets_and_web_pages_get_a_plain_answer(web):
    web["https://public.example/login"] = httpx.Response(200, text="<html>", headers={"content-type": "text/html"})
    with pytest.raises(LinkError, match="Anyone with the link"):
        fetch_table("https://public.example/login")
    web["https://public.example/ok.csv"] = httpx.Response(200, text="id,visits\n1,4\n2,9\n")
    assert fetch_table("https://public.example/ok.csv")["visits"].tolist() == ["4", "9"]


# --------------------------------------------------------------- the routine


@pytest.fixture
def sheet(monkeypatch):
    """The owner's sheet as Knowa will next read it."""
    current = {}
    monkeypatch.setattr(routine_service, "fetch_table", lambda url: current["df"].copy())
    return current


@pytest.fixture
def mail(monkeypatch):
    sent = []
    monkeypatch.setattr(routine_service, "email_enabled", lambda: True)
    monkeypatch.setattr(routine_service, "send_email", lambda to, subject, body: sent.append((to, subject, body)) or True)
    return sent


@pytest.fixture
def gym(api):
    api.signup(f"gym-{uuid.uuid4().hex[:8]}")
    df, y = sample(N)
    df = df.drop(columns="planCopy").assign(
        member=[f"M{i}" for i in range(N)], left=y.map({1: "Yes", 0: "No"})
    )
    data = api.upload("/datasets", df, name="members")
    project = api.call(
        "POST", "/projects",
        json={
            "name": "members", "dataset_id": data["id"], "target_column": "left",
            "target_positive_label": "Yes", "target_description": "churn",
            "feature_columns": [c for c in df if c not in ("left", "member")],
        },
    )
    path = f"/projects/{project['id']}"
    api.call("POST", f"{path}/train")
    return {"path": path, "df": df}


def _age_lists(api, days):
    with api.Session() as db:
        for run in db.query(ScoringRun):
            run.created_at -= timedelta(days=days)
        db.commit()


def test_linked_sheet_runs_the_week(api, gym, sheet, mail):
    path, df = gym["path"], gym["df"]
    sheet["df"] = df.assign(left="No")  # everyone is a customer today

    api.call("PUT", f"{path}/routine", 400, json={"source_url": "https://x.example/s.csv", "id_column": "nope"})
    status = api.call(
        "PUT", f"{path}/routine",
        json={"source_url": "https://x.example/s.csv", "id_column": "member",
              "customer_worth": 12000, "currency": "inr"},
    )
    assert status["connected"] and status["stale"] and status["currency"] == "INR"

    # First refresh: a list of everyone still with the business, and a briefing
    first = api.call("POST", f"{path}/routine/sync", json={"brief": True})
    assert first["current_customers"] == N and first["new_list"]["to_contact"] > 0
    assert first["left"] == first["stayed"] == 0
    # Set up from this same sheet: those customers get honest scores, so no warning
    assert not any("learned from" in w for w in first["warnings"])
    assert len(mail) == 1 and "Who to contact" in mail[0][2]
    assert not api.call("GET", f"{path}/routine")["stale"]

    # Later the same week: nothing new to make, and no second email
    again = api.call("POST", f"{path}/routine/sync", json={"brief": True})
    assert again["new_list"] is None and len(mail) == 1

    # Some members cancel: recorded at once, and left off the next list
    gone = [f"M{i}" for i in range(0, N, 5)]
    sheet["df"] = df.assign(left=["Yes" if m in gone else "No" for m in df["member"]])
    week2 = api.call("POST", f"{path}/routine/sync", json={"new_list": True})
    assert week2["left"] == len(gone) and week2["stayed"] == 0
    assert week2["current_customers"] == N - len(gone)
    top = api.call("GET", f"{path}/briefing")["list"]["top"]
    assert top and not {c["entity_id"] for c in top} & set(gone)

    # Once the check-back time has passed, those still there count as stayed
    _age_lists(api, 61)
    later = api.call("POST", f"{path}/routine/sync", json={"new_list": False})
    assert later["stayed"] > 0 and later["left"] == 0

    brief = api.call("GET", f"{path}/briefing")
    assert brief["data"]["connected"] and brief["list"]["top"] == []  # everyone's result is in
    res = brief["results"]
    assert res["verdict"] != "not_enough_data" and res["currency"] == "INR"
    # Money comes from Knowa's measured count times the owner's own figure
    assert res["value"] == pytest.approx(res["kept"] * 12000)


def test_refresh_reports_a_broken_sheet(api, gym, sheet):
    path = gym["path"]
    sheet["df"] = gym["df"]
    api.call("PUT", f"{path}/routine", json={"source_url": "https://x.example/s.csv", "id_column": "member"})
    sheet["df"] = gym["df"].drop(columns="member")
    r = api.call("POST", f"{path}/routine/sync", 400, json={})
    assert "member" in r["detail"]
    assert "member" in api.call("GET", f"{path}/routine")["last_error"]


def test_due_routines_are_found_and_others_left_alone(api, gym, sheet, mail):
    path = gym["path"]
    sheet["df"] = gym["df"].assign(left="No")
    api.call("PUT", f"{path}/routine", json={"source_url": "https://x.example/s.csv", "id_column": "member"})
    with api.Session() as db:
        first = routine_service.run_due(db)
        second = routine_service.run_due(db)
    project_id = path.rsplit("/", 1)[1]
    assert first.get(project_id) == "ok" and project_id not in second


def test_other_workspaces_cant_see_the_routine(api, gym):
    path = gym["path"]
    api.signup(f"other-{uuid.uuid4().hex[:8]}")
    api.call("GET", f"{path}/routine", 404)
    api.call("GET", f"{path}/briefing", 404)
    api.call("PUT", f"{path}/routine", 404, json={"customer_worth": 5})


def test_weekly_list_respects_how_many_you_can_contact(api, gym, sheet):
    path = gym["path"]
    sheet["df"] = gym["df"].assign(left="No")
    api.call("PUT", f"{path}/routine", json={"source_url": "https://x.example/s.csv", "id_column": "member", "capacity": 40})
    made = api.call("POST", f"{path}/routine/sync", json={})["new_list"]
    assert made["to_contact"] <= 40
    api.call("PUT", f"{path}/routine", 400, json={"capacity": 0})
