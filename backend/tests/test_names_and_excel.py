"""Owners see names and can upload Excel; the model and the AI never see who anyone is."""

import csv
import io
import uuid
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest
from openpyxl import Workbook

from app.assistant.service import AssistantService
from app.db.models import Project, ProjectPrediction
from app.insights.findings import signs
from app.insights.people import guess_name_column, names, personal_columns
from app.services.excel import ExcelError, excel_to_csv
from tests.test_owner_view import sample

N = 600


def workbook(sheets, hidden=()):
    book = Workbook()
    book.remove(book.active)
    for title, rows in sheets.items():
        ws = book.create_sheet(title)
        for row in rows:
            ws.append(row)
        if title in hidden:
            ws.sheet_state = "hidden"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def read(content):
    text, sheet = excel_to_csv(content)
    return pd.read_csv(io.BytesIO(text)), sheet


# ------------------------------------------------------------------- Excel


def test_excel_reads_the_same_as_csv():
    rows = [["ID", "Joined", "Fee", "Active", "Plan "], [1001, datetime(2026, 1, 31), 49.5, True, "Monthly"],
            [1002, date(2025, 12, 1), 30, False, None], [1003, None, None, True, "Yearly"]]
    df, sheet = read(workbook({"Members": rows}))
    as_csv = "ID,Joined,Fee,Active,Plan\n1001,2026-01-31,49.5,True,Monthly\n1002,2025-12-01,30,False,\n1003,,,True,Yearly\n"
    pd.testing.assert_frame_equal(df, pd.read_csv(io.StringIO(as_csv)))
    assert sheet is None  # only one, so there's nothing to tell the owner


def test_titles_blank_rows_and_other_sheets_are_skipped():
    members = [["Sunrise Gym, members"], [], ["ID", "Plan", "Visits"], *[[i, "Monthly", i % 9] for i in range(30)]]
    book = {"Notes": [["Call the bank"], ["a", "b"]], "Old": [["ID", "Plan"], *[[i, "x"] for i in range(90)]], "Members": members}
    df, sheet = read(workbook(book, hidden=["Old"]))
    assert list(df.columns) == ["ID", "Plan", "Visits"] and len(df) == 30
    assert sheet is None or sheet == "Members"


@pytest.mark.parametrize(
    "content, says",
    [(b"\xd0\xcf\x11\xe0" + b"0" * 600, "password"), (b"PK\x03\x04 not really", "couldn't read"),
     (workbook({"Empty": []}), "looks empty")],
)
def test_unreadable_workbooks_say_what_to_do(content, says):
    with pytest.raises(ExcelError, match=says):
        excel_to_csv(content)


# ------------------------------------------------------------------- names


def test_who_someone_is_is_told_apart_from_what_they_do():
    df = pd.DataFrame(
        {
            "Customer": ["C1", "C2", "C3"],
            "First Name": ["Asha", "Sam", None],
            "Last Name": ["Rao", "Lee", "Ng"],
            "Contact": ["a@x.com", "b@x.com", "c@x.com"],
            "Mobile": [9876543210, 9876543211, 9876543212],
            "Address": ["1 High Street", "2 High Street", "3 High Street"],
            "PhoneService": ["Yes", "No", "Yes"],
            "Phone": ["Yes", "No", "Yes"],
            "Plan name": ["Gold", "Basic", "Gold"],
        }
    )
    assert personal_columns(df) == ["First Name", "Last Name", "Contact", "Mobile", "Address"]
    assert guess_name_column(df) == "First Name + Last Name"
    assert names(df, "First Name + Last Name") == ["Asha Rao", "Sam Lee", "Ng"]
    assert names(df, "Nickname") == [None] * 3
    assert guess_name_column(df[["Customer", "Plan name"]]) is None
    assert guess_name_column(pd.DataFrame({"Customer": ["Asha Rao", "Sam Lee"]})) == "Customer"


def test_a_name_is_never_given_as_a_reason():
    finding = {"column": "name", "highest": {"text": "Asha", "values": ["Asha"], "rate": 0.9}}
    assert signs({"name": "Asha", "plan": "Monthly"}, [finding], first=["name", "plan"]) == ["Plan: Monthly"]


@pytest.fixture(scope="module")
def shop(api):
    """A gym that keeps its members in Excel, names and all."""
    api.signup(f"shop-{uuid.uuid4().hex[:8]}")
    df, y = sample(N)
    df = df.drop(columns="planCopy").assign(left=y.map({1: "Yes", 0: "No"}))
    df.insert(0, "member", [f"M{i}" for i in range(N)])
    rng = np.random.default_rng(3)
    df.insert(1, "Full name", [f"{a} Zqx{chr(97 + b)}" for a, b in zip(rng.choice(["Asha", "Sam", "=Mei"], N), rng.integers(0, 26, N))])
    df["Email"] = [f"p{i}@example.com" for i in range(N)]
    content = workbook({"Members": [list(df.columns), *df.astype(object).where(df.notna(), None).values.tolist()], "Notes": [["a", "b"], [1, 2]]})
    return {"df": df, "id": "member", "xlsx": content}


def test_from_an_excel_file_to_a_list_with_names(api, shop):
    df, xlsx = shop["df"], {"file": ("Members.XLSX", shop["xlsx"])}
    up = api.call("POST", "/datasets", files=xlsx, data={"name": "Members"})
    assert up["row_count"] == N and up["sheet"] == "Members"
    columns = [c["name"] for c in up["columns"]]
    assert columns == list(df.columns)
    project = api.call("POST", "/projects", json={
        "name": "Members", "dataset_id": up["id"], "target_column": "left", "target_positive_label": "Yes",
        "target_description": "churn", "outcome_direction": "prevent",
        "feature_columns": [c for c in columns if c != "left"]})
    path = f"/projects/{project['id']}"
    api.call("POST", f"{path}/train")
    with api.Session() as db:
        kept = db.get(Project, project["id"]).feature_columns
        assert kept and not {"Full name", "Email", shop["id"]} & set(kept)

    found = api.call("GET", f"{path}/first-file")
    assert (found["id_guess"], found["name_guess"]) == (shop["id"], "Full name")
    run = api.call("POST", f"{path}/lists/from-first-file",
                   json={"id_column": shop["id"], "name_column": "Full name", "capacity": 20})
    base = f"{path}/lists/{run['id']}"
    called = dict(zip(df[shop["id"]].astype(str), df["Full name"]))
    page = api.call("GET", f"{base}/customers?todo=true&limit=20")["customers"]
    assert page and all(c["entity_name"] == called[c["entity_id"]] for c in page)

    # Search by name, see it on the customer's page, the follow-up and the download
    who = page[0]
    hits = api.call("GET", f"{base}/customers?search={who['entity_name'].split()[1].upper()}")["customers"]
    assert who["prediction_id"] in {c["prediction_id"] for c in hits}
    one = api.call("GET", f"{path}/customers/{who['prediction_id']}")
    assert one["entity_name"] == who["entity_name"]
    assert "Zqx" not in str(one["reasons"]) + str(one["details"])
    api.call("POST", f"{base}/follow-ups", json={"prediction_ids": [who["prediction_id"]]})
    board = api.call("GET", "/projects/decisions/portfolio")
    assert who["entity_name"] in {d["entity_name"] for d in board["upcoming"]}
    text = api.client.get(f"/api{base}/download", headers=api.headers).content.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert {r["Name"] for r in rows} and not any(r["Name"].startswith("=") for r in rows)

    # Nothing prepared for the AI says who anyone is
    with api.Session() as db:
        ai = AssistantService(db, db.get(Project, project["id"]).organization_id)
        sent = str([ai.draft_facts(project["id"], c["prediction_id"], "email") for c in page]) + str(ai.answer_facts(project["id"]))
        assert "Zqx" not in sent and "@example.com" not in sent
        stored = db.query(ProjectPrediction).filter_by(scoring_run_id=run["id"]).first().features
        assert "Zqx" not in str(stored) and "@" not in str(stored)

    # A newer Excel file: Knowa reads it first, then makes the list
    check = api.call("POST", f"{path}/lists/check-file", files=xlsx)
    assert check["rows"] == N and check["name_guess"] == "Full name" and check["sheet"] == "Members"
    again = api.call("POST", f"{path}/lists", files=xlsx, data={"id_column": shop["id"], "name_column": "Nope"})
    assert any("no 'Nope' column" in w for w in again["warnings"])

    # Results can come back in Excel too
    results = workbook({"Sheet1": [["ID", "What happened"], [who["entity_id"], "Yes"]]})
    saved = api.call("POST", f"{base}/outcomes", files={"file": ("r.xlsx", results)},
                     data={"id_column": "ID", "outcome_column": "What happened"})
    assert saved["matched"] == 1
    api.call("POST", f"{path}/lists/check-file", 400, files={"file": ("a.pdf", b"%PDF")})
