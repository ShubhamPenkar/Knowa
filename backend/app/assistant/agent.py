"""The question box: an AI that looks things up in Knowa, step by step, before it answers.

It chooses what to look up. Knowa does every count, says nothing about gaps that could be
luck, and refuses an answer that holds a number it didn't supply. Nothing here can change
anything, and no customer's name, ID or row is ever handed over.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Iterable, Optional

import pandas as pd

from app.assistant.client import AssistantUnavailable, Call, Chat, Tool
from app.insights.findings import clear_difference, find, readable, split

MAX_TURNS = 6  # requests to the AI for one question
MAX_CALLS = 4  # lookups in one go
MIN_PEOPLE = 60
MAX_COLUMNS = 40

UNSURE = "Knowa couldn't check this answer against your data, so it isn't shown. Try asking it another way."
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_BULLET = re.compile(r"^\s*(?:[-*•]\s*)?\d{1,2}[.)]\s", re.M)


class BadLookup(ValueError):
    """The AI asked for something that isn't there. It is told, and can try again."""


def numbers(text: str) -> set[float]:
    return {float(n.replace(",", "")) for n in _NUMBER.findall(text)}


def unsupported(answer: str, given: Iterable[str]) -> list[str]:
    """Numbers in the answer that nobody gave the AI."""
    known = set().union(*(numbers(g) for g in given))
    text = _BULLET.sub(" ", answer)
    return [n for n in dict.fromkeys(_NUMBER.findall(text)) if float(n.replace(",", "")) not in known]


class Lookups:
    """Knowa's own read-only calculations, as things the AI can ask for."""

    def __init__(
        self,
        df: pd.DataFrame,
        y: pd.Series,
        columns: list[str],
        words: dict[str, str],
        charts: dict[str, dict[str, Any]],
        contacts: Callable[[], Optional[list[dict[str, Any]]]],
    ):
        self.df, self.y = df.reset_index(drop=True), y.reset_index(drop=True).astype(int)
        self.words, self.charts, self.contacts = words, charts, contacts
        self.steps: list[str] = []
        self.links: list[str] = []
        self.groups: dict[str, list[dict[str, Any]]] = {}
        self.columns: dict[str, str] = {}
        for c in columns:
            groups = split(self.df, self.y, c)
            label = readable(c)
            if len(groups) >= 2 and label not in self.columns and len(self.columns) < MAX_COLUMNS:
                self.columns[label], self.groups[label] = c, groups

    def menu(self) -> dict[str, list[str]]:
        return {label: [g["text"] for g in groups] for label, groups in self.groups.items()}

    def tools(self) -> list[Tool]:
        among = {
            "type": "array",
            "description": "Look only at customers in all of these groups, at most two. Empty for everyone.",
            "items": {
                "type": "object",
                "properties": {"detail": {"type": "string"}, "group": {"type": "string"}},
                "required": ["detail", "group"],
                "additionalProperties": False,
            },
        }

        def tool(name, description, **properties):
            return Tool(
                name,
                description,
                {
                    "type": "object",
                    "properties": properties,
                    "required": list(properties),
                    "additionalProperties": False,
                },
            )

        out = []
        if self.columns:
            out = [
                tool(
                    "compare_groups",
                    f"How many customers {self.words['past']} in each group of one detail, such as each plan. "
                    "Use it when the question is about one detail.",
                    detail={"type": "string", "enum": list(self.columns)},
                    among=among,
                ),
                tool(
                    "find_differences",
                    f"Which details best separate the customers who {self.words['past']} from the rest. "
                    "Use it with `among` to dig into one kind of customer.",
                    among=among,
                ),
            ]
        out.append(
            tool(
                "contact_list",
                "Who is still to contact on the latest list: how many, and what to do for each group. "
                "You get no names; the app shows the owner a link to the people.",
            )
        )
        out.append(
            tool(
                "answer",
                "Give the owner your answer. Always finish with this.",
                text={"type": "string", "description": "The answer, in plain words"},
                charts={
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Up to two chart ids you were given that help answer the question, or none",
                },
            )
        )
        return out

    # ---------------------------------------------------------------- lookups

    def run(self, call: Call) -> dict[str, Any]:
        lookup = {
            "compare_groups": self.compare,
            "find_differences": self.differences,
            "contact_list": self.contact_list,
        }.get(call.name)
        if not lookup:
            raise BadLookup("There is no such lookup")
        try:
            return lookup(**call.args)
        except TypeError:
            raise BadLookup("That lookup was asked for in the wrong form")

    def _among(self, among: Any) -> tuple[pd.Series, str]:
        mask, said = pd.Series(True, index=self.df.index), []
        among = among or []
        if not isinstance(among, list) or len(among) > 2:
            raise BadLookup("Use at most two groups")
        for item in among:
            label, text = (item.get("detail"), item.get("group")) if isinstance(item, dict) else (None, None)
            group = next((g for g in self.groups.get(label, []) if g["text"] == text), None)
            if not group:
                raise BadLookup(f"There is no group {text!r} under {label!r}. Use the details and groups listed.")
            mask &= group["mask"]
            said.append(f"{label}: {text}")
        return mask, ", ".join(said)

    def _start(self, among: Any) -> tuple[pd.DataFrame, pd.Series, str, dict[str, Any]]:
        mask, said = self._among(among)
        df, y = self.df[mask].reset_index(drop=True), self.y[mask].reset_index(drop=True)
        about: dict[str, Any] = {"looking_at": said or "all past customers", "customers": f"{len(df):,}"}
        if len(df) < MIN_PEOPLE:
            about = {"looking_at": about["looking_at"], "result": "Too few customers to say anything reliable"}
        return df, y, said, about

    def compare(self, detail: str, among: Any = None) -> dict[str, Any]:
        if detail not in self.columns:
            raise BadLookup("That detail can't be looked up. Use one from the list.")
        df, y, said, about = self._start(among)
        self.steps.append(f"Compared {detail}" + (f" among customers with {said}" if said else ""))
        if "result" in about:
            return about
        groups = split(df, y, self.columns[detail])
        about["overall"] = f"{self._in_100(y.mean())} {self.words['past']}"
        if len(groups) < 2 or not clear_difference(groups):
            # Rates that could be luck are not handed over, so they can't be repeated
            return {**about, "result": f"No clear difference between groups of {detail}. Any gap could be luck."}
        return {**about, "groups": self._say(groups), "chart": self._chart(detail, said, groups, y)}

    def differences(self, among: Any = None) -> dict[str, Any]:
        df, y, said, about = self._start(among)
        self.steps.append("Looked for the biggest differences" + (f" among customers with {said}" if said else ""))
        if "result" in about:
            return about
        used = {item["detail"] for item in among or []}
        found = find(df, y, [c for label, c in self.columns.items() if label not in used], limit=4)
        about["overall"] = f"{self._in_100(y.mean())} {self.words['past']}"
        if not found:
            return {**about, "result": f"Nothing clearly separates the ones who {self.words['past']} from the rest"}
        about["differences"] = [
            {
                "detail": f["label"],
                "groups": self._say(f["groups"]),
                "chart": self._chart(f["label"], said, f["groups"], y),
            }
            for f in found
        ]
        return about

    def contact_list(self) -> dict[str, Any]:
        self.steps.append("Checked who is left to contact")
        groups = self.contacts()
        if groups is None:
            return {"result": "The owner hasn't made a contact list yet"}
        self.links.append("customers")
        if not groups:
            return {"result": "Everyone on the latest list has been contacted"}
        return {
            "most urgent group first": [
                {
                    "customers left": g["left"],
                    "what to do": g["action_name"],
                    "how": g["how"],
                    "what they share": g["shared"] or "nothing in particular",
                }
                for g in groups[:8]
            ]
        }

    # ---------------------------------------------------------------- wording

    @staticmethod
    def _in_100(rate: float) -> str:
        return f"{round(float(rate) * 100)} in 100"

    def _say(self, groups: list[dict[str, Any]]) -> list[str]:
        return [f"{g['text']}: {self._in_100(g['rate'])} {self.words['past']} (of {g['n']:,})" for g in groups]

    def _chart(self, detail: str, said: str, groups: list[dict[str, Any]], y: pd.Series) -> str:
        key = f"lookup:{detail}" + (f" | {said}" if said else "")
        self.charts[key] = {
            "title": f"{detail}: how many {self.words['past']}",
            "subtitle": f"Only customers with {said}" if said else None,
            "bars": [{"label": g["text"], "value": float(g["rate"]), "n": int(g["n"])} for g in groups],
            "reference": {"label": "All of them" if said else "All past customers", "value": float(y.mean())},
        }
        return key


def work_out(chat: Chat, lookups: Lookups, facts: dict[str, Any], question: str) -> dict[str, Any]:
    """Let the AI look things up until it answers, then check the answer before showing it."""
    sheet = json.dumps(facts, indent=1, ensure_ascii=False)
    given = [sheet, question]
    turn = chat.ask(f"Fact sheet:\n{sheet}\n\nThe owner asks: {question}")
    second_try = False
    try:
        for asked in range(1, MAX_TURNS + 1):
            final = next((c for c in turn.calls if c.name == "answer"), None)
            text = str(final.args.get("text") or "") if final else "" if turn.calls else turn.text
            # An answer sent along with lookups hasn't seen what they found, so it waits
            early = len(turn.calls) > 1
            wrong = unsupported(text, given) if text and not early else []
            if text.strip() and not wrong and not early:
                picked = final.args.get("charts") if final else []
                chosen = [c for c in dict.fromkeys(picked or []) if c in lookups.charts][:2]
                return {
                    "text": text.strip(),
                    "charts": [{"id": c, "unit": "in 100", **lookups.charts[c]} for c in chosen],
                    "steps": list(dict.fromkeys(lookups.steps)),
                    "links": list(dict.fromkeys(lookups.links)),
                }
            if asked == MAX_TURNS or (wrong and second_try):
                break
            second_try = second_try or bool(wrong)
            last = asked == MAX_TURNS - 1
            complaint = (
                f"These numbers were never given to you: {', '.join(wrong)}. Answer again using only given numbers."
                if wrong
                else "Read what the other lookups found, then answer."
            )
            if not turn.calls:
                turn = chat.ask(complaint if wrong else "Use the answer tool to reply.")
                continue
            results = []
            for i, call in enumerate(turn.calls):
                failed = True
                if call.name == "answer":
                    result = {"problem": complaint}
                elif last or i >= MAX_CALLS:
                    result = {"problem": "No lookups left. Answer now with what you have."}
                else:
                    try:
                        result, failed = lookups.run(call), False
                        given.append(json.dumps(result, ensure_ascii=False))
                    except BadLookup as e:
                        result = {"problem": str(e)}
                results.append((call, result, failed))
            turn = chat.answer(results)
    except AssistantUnavailable as e:
        e.spent = True  # earlier steps were answered, so they count
        raise
    problem = AssistantUnavailable(UNSURE)
    problem.spent = True
    raise problem
