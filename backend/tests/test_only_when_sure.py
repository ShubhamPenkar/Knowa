"""If Knowa isn't sure about something, it neither shows it nor uses it."""

import uuid

import numpy as np
import pandas as pd


def project_for(api, df):
    api.signup(f"sure-{uuid.uuid4().hex[:8]}")
    data = api.upload("/datasets", df, name="members")
    project = api.call("POST", "/projects", json={
        "name": "members", "dataset_id": data["id"], "target_column": "left",
        "target_positive_label": "Yes", "target_description": "leaving", "outcome_direction": "prevent",
        "feature_columns": [c for c in df.columns if c not in ("left", "member")],
    })
    path = f"/projects/{project['id']}"
    api.call("POST", f"{path}/train")
    return path


def members(n=800):
    rng = np.random.default_rng(3)
    visits, months = rng.integers(0, 12, n), rng.integers(1, 40, n)
    return rng, pd.DataFrame({"member": [f"M{i}" for i in range(n)], "visits": visits, "months": months})


def test_no_contact_list_from_a_file_that_shows_nothing(api):
    rng, df = members()
    df["left"] = np.where(rng.random(len(df)) < 0.3, "Yes", "No")
    path = project_for(api, df)
    assert api.call("GET", f"{path}/story")["useful"] is False
    refused = api.call("POST", f"{path}/lists/from-first-file", expect=400, json={"capacity": 20})
    assert "can't tell who to contact" in str(refused)
    assert api.call("GET", f"{path}/lists") == []


def test_a_column_known_only_afterwards_is_not_used(api):
    rng, df = members()
    left = rng.random(len(df)) < np.where(df["visits"] < 4, 0.6, 0.12)
    df["left"] = np.where(left, "Yes", "No")
    df["exit_call_minutes"] = np.where(left, rng.integers(5, 30, len(df)), 0)
    path = project_for(api, df)
    model = api.call("GET", path)["active_model"]["evaluation"]
    assert model["left_out"] == ["exit_call_minutes"]
    story = api.call("GET", f"{path}/story")
    assert story["giveaways"] == [] and story["useful"] is True
    assert [f["column"] for f in story["findings"]] == ["visits"]
    assert api.call("POST", f"{path}/lists/from-first-file", json={"capacity": 20})["groups"]["treat"]["customers"] > 0
