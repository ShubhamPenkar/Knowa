"""The weekly routine: refresh the customer data, record who left, make a new list, brief the owner.

An owner links the sheet they already keep. Each week Knowa reads it again:
- customers on earlier lists whose row now says they left are recorded as having
  left; those still there once their check-back time has passed are recorded as
  having stayed. That is what "Did it work?" counts.
- everyone who hasn't left is ranked into a fresh contact list.
Then owners and admins get a short email with the week's list and results.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Optional
from urllib.parse import urlparse

import pandas as pd
from sqlalchemy.orm import Session

from app.insights.people import guess_name_column
from app.config import get_settings
from app.db.models import (
    Decision,
    Organization,
    Project,
    ProjectPrediction,
    ProjectRoutine,
    ScoringRun,
    User,
)
from app.insights.findings import outcome_words
from app.insights.problems import repeats
from app.services.email_service import email_enabled, send_email
from app.services.queue_service import NOT_SURE, OPEN, QueueService, clean_id, guess_id_column
from app.services.sheet_link import LinkError, csv_url, fetch_table

logger = logging.getLogger(__name__)

WEEK = timedelta(days=7)
# A new list is made when the last one is at least this old
NEW_LIST_AFTER = timedelta(days=6)
CURRENCIES = ("INR", "USD", "EUR", "GBP", "AUD", "CAD", "SGD", "AED", "NZD", "ZAR", "JPY")
VERDICTS = {
    "works": "Contacting customers is working",
    "harms": "Contacting customers seems to make things worse",
    "unclear": "No clear effect yet",
    "not_enough_data": "Too early to tell",
}


def money(value: Optional[float], currency: Optional[str]) -> str:
    if value is None:
        return ""
    amount = f"{round(value):,}"
    return f"{currency} {amount}" if currency else amount


def _who(c: dict[str, Any]) -> str:
    return f"{c['entity_name']} ({c['entity_id']})" if c["entity_name"] else c["entity_id"]


class RoutineService:
    def __init__(self, db: Session, org_id: str):
        self.db = db
        self.org_id = org_id
        self.queue = QueueService(db, org_id)

    # ------------------------------------------------------------- settings

    def routine(self, project_id: str, *, create: bool = False) -> Optional[ProjectRoutine]:
        self.queue.project(project_id)  # 404s for other workspaces
        row = (
            self.db.query(ProjectRoutine)
            .filter(ProjectRoutine.project_id == project_id, ProjectRoutine.organization_id == self.org_id)
            .first()
        )
        if row is None and create:
            row = ProjectRoutine(organization_id=self.org_id, project_id=project_id)
            self.db.add(row)
        return row

    def status(self, project_id: str) -> dict[str, Any]:
        r = self.routine(project_id)
        connected = bool(r and r.source_url)
        return {
            "connected": connected,
            "source": urlparse(r.source_url).hostname if connected else None,
            "source_url": r.source_url if connected else None,
            "id_column": r.id_column if r else None,
            "name_column": r.name_column if r else None,
            "value_column": r.value_column if r else None,
            "capacity": r.capacity if r else None,
            "weekly_email": bool(r.weekly_email) if r else True,
            "customer_worth": r.customer_worth if r else None,
            "currency": r.currency if r else None,
            "last_synced_at": r.last_synced_at.isoformat() if r and r.last_synced_at else None,
            "last_result": r.last_result if r else None,
            "last_error": r.last_error if r else None,
            "stale": connected and (r.last_synced_at is None or r.last_synced_at <= datetime.utcnow() - WEEK),
            "email_ready": email_enabled(),
            "currencies": list(CURRENCIES),
        }

    def preview(self, url: str) -> dict[str, Any]:
        """Read a link once so the owner can pick the ID column before saving it."""
        df = fetch_table(url)
        return {"rows": len(df), "columns": list(df.columns), "id_guess": guess_id_column(df),
                "name_guess": guess_name_column(df)}

    def save(self, project_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        project = self.queue.project(project_id)
        r = self.routine(project_id, create=True)
        if "source_url" in changes:
            url = (changes["source_url"] or "").strip()
            if url:
                columns = list(fetch_table(url).columns)
                id_column = changes.get("id_column") or r.id_column
                if id_column not in columns:
                    raise ValueError("Pick the column that identifies each customer")
                missing = [c for c in project.feature_columns or [] if c not in columns]
                if len(missing) > len(project.feature_columns or []) / 2:
                    raise ValueError(
                        "This sheet is missing most of the columns Knowa learned from, such as "
                        f"{', '.join(missing[:3])}. Link the same kind of sheet you set up with."
                    )
                if changes.get("value_column") and changes["value_column"] not in columns:
                    raise ValueError(f"The sheet has no '{changes['value_column']}' column")
                if url != r.source_url:
                    r.last_synced_at = r.last_result = r.last_error = None
                r.source_url = url
            else:
                r.source_url = None
        for key in ("id_column", "value_column", "weekly_email"):
            if key in changes:
                setattr(r, key, changes[key] or (False if key == "weekly_email" else None))
        if "name_column" in changes:
            r.name_column = changes["name_column"] or ""  # empty: they chose not to show names
        if "capacity" in changes:
            cap = changes["capacity"]
            if cap is not None and cap < 1:
                raise ValueError("Capacity must be at least 1")
            r.capacity = cap
        if "customer_worth" in changes:
            worth = changes["customer_worth"]
            if worth is not None and worth < 0:
                raise ValueError("What a customer is worth can't be negative")
            r.customer_worth = worth
        if "currency" in changes:
            cur = (changes["currency"] or "").upper() or None
            if cur and cur not in CURRENCIES:
                raise ValueError("Pick a currency from the list")
            r.currency = cur
        self.db.commit()
        return self.status(project_id)

    # ------------------------------------------------------------------ sync

    def sync(self, project_id: str, *, new_list: Optional[bool] = None, brief: bool = False,
             user_id: Optional[str] = None) -> dict[str, Any]:
        r = self.routine(project_id)
        if not r or not r.source_url:
            raise ValueError("Link your customer sheet first")
        project = self.queue.project(project_id)
        now = datetime.utcnow()
        try:
            df = fetch_table(r.source_url)
            if r.id_column not in df.columns:
                raise LinkError(f"The sheet no longer has the '{r.id_column}' column")
        except LinkError as e:
            r.last_error = str(e)
            self.db.commit()
            raise

        ids = df[r.id_column].map(clean_id)
        labels = None
        warnings = []
        if project.target_column in df.columns:
            raw = df[project.target_column].map(clean_id)
            known = {v: self.queue._label(project, v) for v in raw.dropna().unique()}
            labels = raw.map(lambda v: known.get(v) if v is not None else None)
        else:
            warnings.append(
                f"The sheet has no '{project.target_column}' column, so Knowa can't see who "
                "left. Add it, or record results by hand."
            )

        outcomes = self._outcomes(project, ids, labels, now) if labels is not None else {"left": 0, "stayed": 0}
        if labels is None:
            current = df
        elif repeats(project):
            # Paying late once doesn't take anyone off the list. Keep the fact in one spelling.
            happened = labels.fillna("negative") == "positive"
            yes = str(project.target_positive_label)
            current = df.assign(**{project.target_column: happened.map({True: yes, False: f"not {yes}"})})
        else:
            current = df[labels.fillna("negative") != "positive"]

        latest = (
            self.db.query(ScoringRun)
            .filter(ScoringRun.project_id == project.id)
            .order_by(ScoringRun.created_at.desc())
            .first()
        )
        if new_list is None:
            new_list = latest is None or latest.created_at <= now - NEW_LIST_AFTER
        made = None
        if new_list and len(current) and self.queue.projects.too_unsure_to_rank(project.id):
            warnings.append(NOT_SURE)
        elif new_list and len(current):
            # Who left is what Knowa predicts, so it isn't an input to the ranking
            if not repeats(project):
                current = current.drop(columns=[project.target_column], errors="ignore")
            run = self.queue.create_run(
                project.id,
                current.reset_index(drop=True),
                name=f"Week of {now.day} {now:%b %Y}",
                id_column=r.id_column,
                name_column=guess_name_column(current) if r.name_column is None else r.name_column,
                value_column=r.value_column,
                capacity=r.capacity,
                holdout_fraction=r.holdout_fraction,
                outcome_window_days=r.outcome_window_days,
                user_id=user_id,
            )
            made = self.queue.describe(run)
            warnings += made["warnings"]

        result = {
            "rows": len(df),
            "current_customers": int(len(current)),
            "left": outcomes["left"],
            "stayed": outcomes["stayed"],
            "follow_ups_closed": outcomes.get("follow_ups_closed", 0),
            "new_list": {"id": made["id"], "name": made["name"],
                         "to_contact": made["groups"]["treat"]["customers"]} if made else None,
            "warnings": warnings,
        }
        r.last_synced_at, r.last_result, r.last_error = now, result, None
        self.db.commit()
        if brief:
            self.email_briefing(project)
        return result

    def _outcomes(self, project: Project, ids: pd.Series, labels: pd.Series, now: datetime) -> dict[str, int]:
        """Record what the sheet now says about customers on earlier lists."""
        status = {e: lab for e, lab in zip(ids, labels) if e is not None and lab}
        P = ProjectPrediction
        rows = (
            self.db.query(P, ScoringRun.created_at, ScoringRun.outcome_window_days)
            .join(ScoringRun, ScoringRun.id == P.scoring_run_id)
            .filter(P.project_id == project.id, P.actual_outcome.is_(None))
            .all()
        )
        settled: dict[str, str] = {}
        for row, created, window in rows:
            label = status.get(row.entity_id)
            if label == "positive" and self.queue._before(row):
                continue  # the sheet already said so when the list was made: not news
            # Leaving counts at once; staying only once the check-back time has passed
            if label == "positive" or (label == "negative" and created + timedelta(days=window) <= now):
                row.actual_outcome, row.feedback_date = label, now
                settled[row.entity_id] = label
        self.db.commit()
        values = list(settled.values())
        return {
            "left": values.count("positive"),
            "stayed": values.count("negative"),
            "follow_ups_closed": self.queue.close_follow_ups(project.id, settled) if settled else 0,
        }

    # -------------------------------------------------------------- briefing

    def briefing(self, project_id: str) -> dict[str, Any]:
        """This week at a glance: who to contact, what's overdue, what worked, and its worth."""
        project = self.queue.project(project_id)
        r = self.routine(project_id)
        currency = r.currency if r else None
        now = datetime.utcnow()

        runs = self.queue.list_runs(project.id)
        latest = None
        if runs:
            run = self.queue.run(project.id, runs[0]["id"])
            top = self.queue.customers(run, todo=True, limit=5)["customers"]
            groups = self.queue.groups(run)
            latest = {
                "id": runs[0]["id"],
                "name": runs[0]["name"],
                "created_at": runs[0]["created_at"],
                "to_contact": runs[0]["groups"]["treat"]["customers"],
                "started": runs[0]["acted_on"],
                "left": sum(g["left"] for g in groups),
                "groups": [{k: g[k] for k in ("key", "action_name", "shared", "left")} for g in groups],
                "top": [
                    {"prediction_id": c["prediction_id"], "entity_id": c["entity_id"],
                     "entity_name": c["entity_name"], "action_name": c["action_name"], "sign": (c["signs"] or [None])[0]}
                    for c in top
                ],
            }

        D = Decision
        open_q = self.db.query(D).filter(D.project_id == project.id, D.status.in_(OPEN))
        overdue = open_q.filter(D.recheck_at.isnot(None), D.recheck_at < now).count()
        due = open_q.filter(D.recheck_at >= now, D.recheck_at < now + WEEK).count()

        report = self.queue.lift.report(project, None)
        o, impact = report["overall"], report["impact"] or {}
        results = {
            "verdict": o["verdict"],
            "verdict_text": VERDICTS.get(o["verdict"], ""),
            "outcomes_known": (o["treated"].get("known") or 0) + (o["holdout"].get("known") or 0),
            "customers_needed": report["customers_needed"],
            "kept": impact.get("prevented"),
            "kept_low": impact.get("prevented_low"),
            "kept_high": impact.get("prevented_high"),
            "value": impact.get("value"),
            "value_low": impact.get("value_low"),
            "value_high": impact.get("value_high"),
            "currency": currency,
        }
        worked = [
            {"action_name": a["action_name"], "verdict": a["lift"]["verdict"]}
            for a in report["actions"]
            if a["lift"]["verdict"] in ("works", "harms")
        ]
        return {
            "project": {"id": project.id, "name": project.name},
            "words": outcome_words(project),
            "list": latest,
            "worse": self.queue.getting_worse(project.id),
            "overdue": overdue,
            "due_this_week": due,
            "results": results,
            "worked": worked,
            "data": self.status(project_id) if r else {"connected": False},
        }

    def briefing_text(self, b: dict[str, Any]) -> tuple[str, str]:
        w, res = b["words"], b["results"]
        lines = [f"Your week in Knowa: {b['project']['name']}", ""]
        if b["list"]:
            lst = b["list"]
            lines.append(f"Who to contact: {lst['to_contact']} customers on \"{lst['name']}\" ({lst['started']} started).")
            for c in lst["top"]:
                why = f" ({c['sign']})" if c["sign"] else ""
                lines.append(f"  - {_who(c)}: {c['action_name']}{why}")
        if b["worse"]["total"]:
            lines += ["", f"Getting worse since your last list: {b['worse']['total']:,}"]
            for c in b["worse"]["customers"][:5]:
                what = ", ".join(f"{d['label']}: was {d['before']}, now {d['now']}" for d in c["changed"])
                lines.append(f"  - {_who(c)}: {what}")
            lines.append("")
        if b["overdue"] or b["due_this_week"]:
            lines.append(f"Follow-ups: {b['overdue']} overdue, {b['due_this_week']} due this week.")
        lines.append("")
        if res["verdict"] in ("works", "harms"):  # say nothing until it's clear
            lines.append(f"Did it work? {res['verdict_text']}.")
        if res["verdict"] == "works" and res["kept"] is not None:
            worth = money(res["value"], res["currency"])
            lines.append(
                f"About {round(res['kept'])} customers kept who would otherwise have {w['past']}"
                + (f", worth about {worth} a year" if worth else "") + "."
            )
        for a in b["worked"]:
            lines.append(f"  - {a['action_name']}: {'works' if a['verdict'] == 'works' else 'makes things worse'}")
        data = b["data"]
        if data.get("last_error"):
            lines += ["", f"Your sheet couldn't be read: {data['last_error']}"]
        lines += ["", f"Open Knowa: {get_settings().public_url}"]
        subject = (
            f"This week: {b['list']['to_contact']} customers to contact"
            if b["list"] else f"Your week in Knowa: {b['project']['name']}"
        )
        return subject, "\n".join(lines)

    def email_briefing(self, project: Project) -> int:
        """Email the briefing to owners and admins, at most once a week. Returns emails sent."""
        r = self.routine(project.id)
        now = datetime.utcnow()
        if not r or not r.weekly_email or not email_enabled():
            return 0
        if r.last_briefed_at and r.last_briefed_at > now - NEW_LIST_AFTER:
            return 0
        subject, body = self.briefing_text(self.briefing(project.id))
        people = (
            self.db.query(User.email)
            .filter(User.organization_id == self.org_id, User.is_active.is_(True),
                    User.role.in_(("owner", "admin")))
            .all()
        )
        sent = sum(send_email(email, subject, body) for (email,) in people)
        r.last_briefed_at = now
        self.db.commit()
        return sent


def run_due(db: Session) -> dict[str, str]:
    """Sync every linked sheet that hasn't been read for a week. Used by the scheduler."""
    cutoff = datetime.utcnow() - WEEK
    due = (
        db.query(ProjectRoutine.project_id, ProjectRoutine.organization_id)
        .join(Project, Project.id == ProjectRoutine.project_id)
        .join(Organization, Organization.id == ProjectRoutine.organization_id)
        .filter(
            ProjectRoutine.source_url.isnot(None),
            Project.is_active.is_(True),
            Project.status == "ready",
            Organization.is_active.is_(True),
            (ProjectRoutine.last_synced_at.is_(None)) | (ProjectRoutine.last_synced_at <= cutoff),
        )
        .all()
    )
    results = {}
    for project_id, org_id in due:
        try:
            RoutineService(db, org_id).sync(project_id, brief=True)
            results[project_id] = "ok"
        except (LinkError, ValueError) as e:
            db.rollback()
            results[project_id] = str(e)
            logger.warning("Weekly routine skipped for %s: %s", project_id, e)
    return results


__all__ = ["RoutineService", "run_due", "csv_url", "money"]
