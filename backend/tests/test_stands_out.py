"""The simple "What stands out" page: right numbers, right question, nobody singled out."""

import numpy as np
import pandas as pd
import pytest

from app.insights.findings import _groups, _in_group, find
from app.insights.stands_out import stands_out


def members(**extra):
    n = 400
    return pd.DataFrame({
        "First name": [["Asha", "Ben", "Chloe", "Dev"][i % 4] for i in range(n)],
        "Contract": ["Monthly"] * 200 + ["Yearly"] * 200,
        "Paperless": ["Yes", "No"] * 200,
        "Churn": ["Yes"] * 80 + ["No"] * 120 + ["Yes"] * 10 + ["No"] * 190,
        **extra,
    })


def test_finds_the_question_and_the_biggest_difference():
    r = stands_out(members())
    assert (r["outcome"], r["words"]["past"], r["had_outcome"], r["customers"]) == ("Churn", "left", 90, 400)
    [f] = r["findings"]
    assert (f["highest"]["text"], f["highest"]["rate"]) == ("Monthly", 0.4)
    assert (f["lowest"]["text"], f["lowest"]["rate"]) == ("Yearly", 0.05)
    assert [c["column"] for c in r["choices"]] == ["Churn"]  # nobody needs "Paperless" explained


def test_staying_is_read_as_the_opposite_of_leaving():
    df = members()
    df["is_active"] = df.pop("Churn").map({"Yes": "No", "No": "Yes"})
    r = stands_out(df)
    assert (r["outcome"], r["words"]["past"], r["had_outcome"]) == ("is_active", "left", 90)


def test_asks_when_the_question_is_not_clear():
    r = stands_out(members().drop(columns="Churn"))
    assert r["outcome"] is None and "findings" not in r


def test_another_question_can_be_chosen_but_not_a_name():
    r = stands_out(members().drop(columns="Churn"), "Paperless")
    assert (r["had_outcome"], r["words"]["past"]) == (200, "had “Paperless: Yes”")
    with pytest.raises(ValueError):
        stands_out(members(), "First name")


def test_only_things_that_happen_are_offered_beside_the_main_question():
    r = stands_out(members(paid_late=["Yes", "No"] * 200))
    assert [c["column"] for c in r["choices"]] == ["Churn", "paid_late"]


def test_people_the_question_does_not_apply_to_are_not_compared():
    df = members()
    df["Online security"] = ["No"] * 150 + ["Yes"] * 150 + ["No internet service"] * 100
    df["Source"] = ["shop"] * 100 + ["web"] * 200 + ["unknown"] * 100
    for column, answers in (("Online security", {"No", "Yes"}), ("Source", {"shop", "web"})):
        [f] = find(df, df["Churn"] == "Yes", [column])
        assert {g["text"] for g in f["groups"]} == answers


def test_a_column_that_repeats_a_stronger_one_is_not_a_second_finding():
    df = members()
    df["fee"] = [50, 51, 52, 53] * 50 + [40, 41, 42, 43] * 50
    assert [f["column"] for f in stands_out(df)["findings"]] == ["Contract"]


def test_what_is_only_known_afterwards_is_set_aside():
    df = members()
    df["reason"] = ["moved" if c == "Yes" else "none" for c in df["Churn"]]
    assert "reason" not in [f["column"] for f in stands_out(df)["findings"]]


def test_what_might_only_be_known_afterwards_is_not_shown_either():
    df = members()
    df["Churn"] = ["Yes"] * 140 + ["No"] * 60 + ["Yes"] * 10 + ["No"] * 190
    assert stands_out(df)["findings"] == []


def test_nothing_is_found_where_there_is_nothing_to_find():
    rng = np.random.default_rng(0)
    X = pd.DataFrame({f"c{i}": rng.choice(list("abcd"), 1000) for i in range(15)})
    false_alarms = sum(bool(find(X, pd.Series(rng.random(1000) < 0.3), X.columns)) for _ in range(60))
    assert false_alarms <= 3


def test_whole_numbers_read_without_overlaps():
    y = pd.Series([i % 3 == 0 for i in range(400)])
    df = pd.DataFrame({"visits": [i // 20 for i in range(400)], "complaints": [0] * 300 + [1] * 60 + [2] * 30 + [3] * 10})
    assert [g["text"] for g in _groups(df["visits"])] == ["4 or less", "5 to 9", "10 to 14", "More than 14"]
    groups = _groups(df["complaints"], 30)
    assert [g["text"] for g in groups] == ["0", "1", "2 or more"]
    assert _in_group(3, groups[2]) and _in_group("1", groups[1]) and not _in_group(1, groups[2])


def test_the_page_uses_only_the_owners_own_files(api):
    api.signup("mine")
    path = f"/datasets/{api.upload('/datasets', members(), name='m')['id']}/stands-out"
    assert api.call("GET", path)["had_outcome"] == 90
    api.call("GET", path + "?outcome=Contract", expect=400)
    api.signup("other")
    api.call("GET", path, expect=404)
