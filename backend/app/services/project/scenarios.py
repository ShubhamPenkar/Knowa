"""What-if scenarios: how the model score moves when inputs change."""

from __future__ import annotations

import os
from typing import Any, Optional

import numpy as np
import pandas as pd

from app.db.models import Project
from app.services.project.base import ProjectServiceBase, _json_safe


class ScenarioMixin(ProjectServiceBase):
    def _diff_features(
        self,
        base_features: dict[str, Any],
        modified_features: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Only real feature diffs (ignore no-ops and unknown keys)."""
        change_log: list[dict[str, Any]] = []
        for key, after in (modified_features or {}).items():
            before = (base_features or {}).get(key)
            # normalize numpy scalars for comparison
            before_s = _json_safe(before)
            after_s = _json_safe(after)
            if before_s is None and after_s is None:
                continue
            if str(before_s) == str(after_s):
                continue
            change_log.append({
                "feature": key,
                "label": " ".join(
                    w.capitalize()
                    for w in str(key).replace("_", " ").replace("-", " ").split()
                ),
                "before": before_s,
                "after": after_s,
            })
        return change_log

    def _driver_shift(
        self,
        before_factors: Optional[list],
        after_factors: Optional[list],
        top_n: int = 6,
    ) -> list[dict[str, Any]]:
        """Compare SHAP drivers before vs after the scenario."""
        before_map = {
            f.get("feature"): float(f.get("impact") or 0)
            for f in (before_factors or [])
            if f.get("feature")
        }
        after_map = {
            f.get("feature"): float(f.get("impact") or 0)
            for f in (after_factors or [])
            if f.get("feature")
        }
        labels = {
            f.get("feature"): f.get("label") or f.get("feature")
            for f in (before_factors or []) + (after_factors or [])
            if f.get("feature")
        }
        keys = set(before_map) | set(after_map)
        rows = []
        for k in keys:
            b = before_map.get(k, 0.0)
            a = after_map.get(k, 0.0)
            rows.append({
                "feature": k,
                "label": labels.get(k, k),
                "before_impact": round(b, 4),
                "after_impact": round(a, 4),
                "delta": round(a - b, 4),
            })
        rows.sort(key=lambda r: abs(r["delta"]), reverse=True)
        return rows[:top_n]

    def _suggested_tweaks(
        self,
        base_features: dict[str, Any],
        original_pred: dict[str, Any],
        project: Project,
    ) -> list[dict[str, Any]]:
        """Lightweight next-dial suggestions from top risk drivers / primary lever."""
        from app.recommendations.domains import DOMAIN_HR_ATTRITION, detect_domain

        suggestions: list[dict[str, Any]] = []
        brief = original_pred.get("insight_brief") or {}
        lever = (brief.get("action_context") or {}).get("primary_lever") or {}
        factors = original_pred.get("explanations", {}).get("drivers") or original_pred.get(
            "explanations", {}
        ).get("shap", {}).get("top_features") or []

        domain = detect_domain(
            feature_columns=project.feature_columns,
            features=base_features,
            project_name=project.name,
            target_column=project.target_column,
            target_description=project.target_description,
        )

        if lever.get("feature"):
            feat = lever["feature"]
            cur = base_features.get(feat)
            hint = lever.get("suggestion") or lever.get("action_hint")
            if hint:
                suggestions.append({
                    "feature": feat,
                    "label": lever.get("label") or feat,
                    "hint": hint,
                    "current": _json_safe(cur),
                })

        for f in factors[:6]:
            feat = f.get("feature")
            if not feat or feat in {s.get("feature") for s in suggestions}:
                continue
            impact = float(f.get("impact") or 0)
            if impact <= 0:
                continue
            cur = base_features.get(feat)
            alt = None
            hint = f.get("text") or f"Try adjusting {feat} to lower risk pressure."
            fl = str(feat).lower().replace("_", "")

            if domain == DOMAIN_HR_ATTRITION:
                if "overtime" in fl:
                    if str(cur).strip().lower() in ("yes", "y", "true", "1"):
                        alt = "No"
                        hint = "Turn off overtime to test workload as a lever."
                elif "businesstravel" in fl:
                    if "frequent" in str(cur).lower():
                        alt = "Travel_Rarely"
                        hint = "Reduce travel load and re-score attrition risk."
                elif any(x in fl for x in ("jobsatisfaction", "environmentsatisfaction", "relationshipsatisfaction")):
                    try:
                        v = int(float(cur))
                        if v < 4:
                            alt = 4
                            hint = "Job satisfaction scores only run 1–4 here — try the top score."
                    except (TypeError, ValueError):
                        alt = None
                elif "worklifebalance" in fl:
                    try:
                        v = int(float(cur))
                        if v < 4:
                            alt = 4
                            hint = "Work–life balance scores run 1–4 — try raising to 4."
                    except (TypeError, ValueError):
                        alt = None
                elif "distancefromhome" in fl:
                    try:
                        v = float(cur)
                        if v >= 15:
                            alt = max(5, round(v * 0.5, 1))
                            hint = "Proxy for hybrid/remote reducing commute friction."
                    except (TypeError, ValueError):
                        alt = None
                elif "monthlyincome" in fl:
                    try:
                        alt = round(float(cur) * 1.1, 2)
                        hint = "Simulate a ~10% compensation adjustment."
                    except (TypeError, ValueError):
                        alt = None
                elif "yearssincelastpromotion" in fl:
                    try:
                        v = int(float(cur))
                        if v >= 2:
                            alt = 0
                            hint = "Simulate a recent promotion / path reset."
                    except (TypeError, ValueError):
                        alt = None
                elif "stockoptionlevel" in fl:
                    try:
                        if int(float(cur)) <= 0:
                            alt = 1
                            hint = "Simulate granting a stock-option level."
                    except (TypeError, ValueError):
                        alt = None
                elif "trainingtimes" in fl:
                    try:
                        alt = int(float(cur)) + 1
                        hint = "Simulate one additional training cycle."
                    except (TypeError, ValueError):
                        alt = None
            else:
                if "contract" in fl:
                    for cand in ("Two year", "One year", "Two Year"):
                        if str(cur) != cand:
                            alt = cand
                            break
                elif "paperless" in fl:
                    alt = "No" if str(cur) not in ("No", "False", "0") else "Yes"
                elif "charges" in fl or ("monthly" in fl and "income" not in fl):
                    try:
                        alt = round(float(cur) * 0.85, 2)
                    except (TypeError, ValueError):
                        alt = None
                elif "tenure" in fl and "year" not in fl:
                    try:
                        alt = int(float(cur)) + 12
                    except (TypeError, ValueError):
                        alt = None
                elif fl in ("techsupport", "onlinesecurity") and str(cur).lower() in (
                    "no", "false", "0",
                ):
                    alt = "Yes"
                    hint = f"Add {feat} and re-score churn risk."

            if alt is not None:
                suggestions.append({
                    "feature": feat,
                    "label": f.get("label") or feat,
                    "suggested_value": alt,
                    "current": _json_safe(cur),
                    "hint": hint,
                })
            if len(suggestions) >= 4:
                break

        return _json_safe(suggestions)

    @staticmethod
    def _feature_value_bounds(feature: str, domain: str) -> Optional[tuple[float, float]]:
        """Known ordinal ranges so what-if dials stay in-distribution."""
        from app.recommendations.domains import DOMAIN_HR_ATTRITION

        fl = str(feature).lower().replace("_", "").replace("-", "")
        if domain == DOMAIN_HR_ATTRITION:
            if fl in {
                "jobsatisfaction",
                "environmentsatisfaction",
                "relationshipsatisfaction",
                "jobinvolvement",
                "worklifebalance",
                "performancerating",
            }:
                return (1.0, 4.0)
            if fl == "education":
                return (1.0, 5.0)
            if fl == "stockoptionlevel":
                return (0.0, 3.0)
        return None

    def _sanitize_scenario_mods(
        self,
        *,
        modified: dict[str, Any],
        domain: str,
    ) -> tuple[dict[str, Any], list[str]]:
        """Clamp OOD dials (e.g. JobSatisfaction 10 when train range is 1–4)."""
        out: dict[str, Any] = {}
        notes: list[str] = []
        for key, val in (modified or {}).items():
            bounds = self._feature_value_bounds(key, domain)
            if bounds is None:
                out[key] = val
                continue
            lo, hi = bounds
            try:
                num = float(val)
            except (TypeError, ValueError):
                out[key] = val
                continue
            clamped = min(hi, max(lo, num))
            # keep ints for Likert-style fields
            if float(clamped).is_integer():
                clamped_val: Any = int(clamped)
            else:
                clamped_val = clamped
            out[key] = clamped_val
            if abs(clamped - num) > 1e-9:
                label = " ".join(
                    w.capitalize()
                    for w in str(key).replace("_", " ").replace("-", " ").split()
                )
                notes.append(
                    f"{label} only runs from {int(lo)}–{int(hi)} in this dataset; "
                    f"used {clamped_val} instead of {val}."
                )
        return out, notes

    def _rank_tweaks_by_impact(
        self,
        project_id: str,
        base_features: dict[str, Any],
        suggestions: list[dict[str, Any]],
        baseline_prob: float,
        *,
        domain: str,
    ) -> list[dict[str, Any]]:
        """Keep / order dial suggestions by actual score movement for this case."""
        if not suggestions:
            return []
        ranked: list[dict[str, Any]] = []
        for s in suggestions:
            feat = s.get("feature")
            alt = s.get("suggested_value")
            if feat is None or alt is None:
                continue
            safe_mods, _ = self._sanitize_scenario_mods(
                modified={feat: alt}, domain=domain
            )
            alt = safe_mods.get(feat, alt)
            try:
                combined = {**(base_features or {}), feat: alt}
                pred = self.predict(
                    project_id,
                    _json_safe(combined) or {},
                    include_explanations=False,
                    include_recommendations=False,
                    persist=False,
                    source="simulation",
                )
                after = float(pred.get("probability") or pred.get("predicted_value") or 0)
                delta = after - float(baseline_prob)
            except Exception:
                delta = 0.0
                after = float(baseline_prob)
            row = {
                **s,
                "suggested_value": alt,
                "expected_delta": round(delta, 4),
                "expected_probability": round(after, 4),
            }
            ranked.append(row)
        # Prefer levers that actually move the needle (risk down first)
        ranked.sort(key=lambda r: (abs(float(r.get("expected_delta") or 0)),), reverse=True)
        meaningful = [r for r in ranked if abs(float(r.get("expected_delta") or 0)) >= 0.005]
        # Do not invent "suggestions" that leave the score unchanged
        return _json_safe(meaningful)

    def _probe_fallback_levers(
        self,
        project_id: str,
        base_features: dict[str, Any],
        baseline_prob: float,
        *,
        domain: str,
        project: Project,
    ) -> list[dict[str, Any]]:
        """Probe common dials and return those that move this case's score."""
        from app.recommendations.domains import DOMAIN_HR_ATTRITION

        candidates: list[tuple[str, Any, str]] = []
        feats = set(project.feature_columns or [])
        colmap = {str(c).lower(): c for c in feats}

        def has(name: str) -> Optional[str]:
            return colmap.get(name.lower())

        if domain == DOMAIN_HR_ATTRITION:
            ot = has("OverTime")
            if ot and str(base_features.get(ot, "")).lower() in ("yes", "y", "true", "1"):
                candidates.append((ot, "No", "Turn off overtime"))
            elif ot and str(base_features.get(ot, "")).lower() in ("no", "n", "false", "0"):
                candidates.append((ot, "Yes", "Contrast: turn overtime on"))

            bt = has("BusinessTravel")
            if bt and "frequent" in str(base_features.get(bt, "")).lower():
                candidates.append((bt, "Travel_Rarely", "Reduce travel load"))

            for col_name, hi, hint in (
                ("JobSatisfaction", 4, "Raise job satisfaction to 4"),
                ("EnvironmentSatisfaction", 4, "Raise environment satisfaction to 4"),
                ("RelationshipSatisfaction", 4, "Raise relationship satisfaction to 4"),
                ("WorkLifeBalance", 4, "Raise work–life balance to 4"),
                ("JobInvolvement", 4, "Raise job involvement to 4"),
            ):
                real = has(col_name)
                if not real:
                    continue
                try:
                    cur = int(float(base_features.get(real)))
                except (TypeError, ValueError):
                    continue
                if cur < hi:
                    candidates.append((real, hi, hint))
                elif cur > 1:
                    candidates.append((real, 1, f"Contrast: drop {col_name} to 1"))

            mi = has("MonthlyIncome")
            if mi:
                try:
                    cur = float(base_features.get(mi))
                    candidates.append((mi, round(cur * 1.1, 2), "Try a ~10% pay bump"))
                    candidates.append((mi, round(cur * 0.9, 2), "Contrast: ~10% pay cut"))
                except (TypeError, ValueError):
                    pass

            # Career / mobility signals — often move low-risk cases when satisfaction dials don't
            for col_name, lo_alt, hi_hint, lo_hint in (
                ("NumCompaniesWorked", 0, "More prior employers", "Fewer prior employers"),
                ("YearsSinceLastPromotion", 0, None, "Simulate a recent promotion"),
                ("YearsAtCompany", None, "Longer tenure", "Shorter tenure"),
                ("YearsInCurrentRole", 0, None, "Reset years in role"),
            ):
                real = has(col_name)
                if not real:
                    continue
                try:
                    cur = float(base_features.get(real))
                except (TypeError, ValueError):
                    continue
                if col_name == "NumCompaniesWorked":
                    if cur >= 1:
                        candidates.append((real, 0, lo_hint))
                    candidates.append((real, max(cur + 2, 4), hi_hint))
                elif col_name == "YearsSinceLastPromotion" and cur >= 2:
                    candidates.append((real, 0, lo_hint))
                elif col_name == "YearsAtCompany":
                    candidates.append((real, max(0, cur - 3), lo_hint or "Shorter tenure"))
                    candidates.append((real, cur + 3, hi_hint or "Longer tenure"))
                elif col_name == "YearsInCurrentRole" and cur >= 2:
                    candidates.append((real, 0, lo_hint))

            dist = has("DistanceFromHome")
            if dist:
                try:
                    cur = float(base_features.get(dist))
                    if cur >= 10:
                        candidates.append(
                            (dist, max(1, round(cur * 0.5, 1)), "Shorter commute / hybrid proxy")
                        )
                except (TypeError, ValueError):
                    pass

            ysp = has("YearsSinceLastPromotion")
            if ysp:
                try:
                    cur = int(float(base_features.get(ysp)))
                    if cur >= 2:
                        candidates.append((ysp, 0, "Simulate a recent promotion"))
                except (TypeError, ValueError):
                    pass

            stock = has("StockOptionLevel")
            if stock:
                try:
                    cur = int(float(base_features.get(stock)))
                    if cur <= 0:
                        candidates.append((stock, 1, "Grant stock options (level 1)"))
                except (TypeError, ValueError):
                    pass

            train = has("TrainingTimesLastYear")
            if train:
                try:
                    cur = int(float(base_features.get(train)))
                    candidates.append((train, cur + 1, "Add one training cycle"))
                except (TypeError, ValueError):
                    pass
        else:
            # Telco / generic churn-style dials
            for col_name, alt, hint in (
                ("Contract", "Two year", "Longer contract"),
                ("Contract", "One year", "One-year contract"),
                ("TechSupport", "Yes", "Add tech support"),
                ("OnlineSecurity", "Yes", "Add online security"),
                ("OnlineBackup", "Yes", "Add online backup"),
                ("DeviceProtection", "Yes", "Add device protection"),
                ("PaperlessBilling", "No", "Turn off paperless billing"),
            ):
                real = has(col_name)
                if not real:
                    continue
                cur = base_features.get(real)
                if str(cur) == str(alt):
                    continue
                candidates.append((real, alt, hint))

            for col_name, factor, hint in (
                ("MonthlyCharges", 0.85, "Lower monthly charges ~15%"),
                ("tenure", None, "Add 12 months tenure"),
            ):
                real = has(col_name)
                if not real:
                    continue
                try:
                    cur = float(base_features.get(real))
                except (TypeError, ValueError):
                    continue
                if col_name.lower() == "tenure":
                    candidates.append((real, int(cur) + 12, hint))
                else:
                    candidates.append((real, round(cur * float(factor), 2), hint))

        probes: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        for feat, alt, hint in candidates:
            key = f"{feat}|{alt}"
            if key in seen_keys:
                continue
            seen_keys.add(key)
            real = feat if feat in feats else colmap.get(str(feat).lower())
            if not real:
                continue
            try:
                pred = self.predict(
                    project_id,
                    _json_safe({**(base_features or {}), real: alt}) or {},
                    include_explanations=False,
                    include_recommendations=False,
                    persist=False,
                    source="simulation",
                )
                after = float(pred.get("probability") or 0)
                delta = after - float(baseline_prob)
            except Exception:
                continue
            probes.append({
                "feature": real,
                "label": real,
                "suggested_value": alt,
                "current": _json_safe((base_features or {}).get(real)),
                "hint": hint,
                "expected_delta": round(delta, 4),
                "expected_probability": round(after, 4),
                "moves_score": abs(delta) >= 0.005,
            })

        # Prefer risk-reducing movers first
        probes.sort(
            key=lambda r: (
                0 if r.get("moves_score") else 1,
                float(r.get("expected_delta") or 0),
            )
        )
        return _json_safe(probes[:12])

    def _probe_driver_nudges(
        self,
        project_id: str,
        base_features: dict[str, Any],
        baseline_prob: float,
        original_pred: dict[str, Any],
        *,
        domain: str,
    ) -> list[dict[str, Any]]:
        """Nudge top risk-raising drivers so focus mode has several editable dials."""
        factors = (
            original_pred.get("explanations", {}).get("drivers")
            or original_pred.get("explanations", {}).get("shap", {}).get("top_features")
            or []
        )
        out: list[dict[str, Any]] = []
        for f in factors[:8]:
            feat = f.get("feature")
            if not feat or feat not in (base_features or {}):
                continue
            impact = float(f.get("impact") or 0)
            if impact <= 0:
                continue
            cur = base_features.get(feat)
            alt = None
            hint = "Shows up in “why” — test whether changing it moves the score"
            bounds = self._feature_value_bounds(feat, domain)
            try:
                if bounds is not None:
                    lo, hi = bounds
                    v = float(cur)
                    alt = int(hi) if v < hi else int(lo)
            except (TypeError, ValueError):
                alt = None

            if alt is None:
                try:
                    v = float(cur)
                    alt = round(v * 0.85, 2) if abs(v) > 1e-9 else v + 1
                    if abs(float(alt) - v) < 1e-9:
                        alt = v + 1
                    hint = f"Nudge {feat} and re-score"
                except (TypeError, ValueError):
                    s = str(cur).strip().lower()
                    if s in ("yes", "y", "true", "1"):
                        alt = "No"
                    elif s in ("no", "n", "false", "0"):
                        alt = "Yes"
                    else:
                        continue

            try:
                pred = self.predict(
                    project_id,
                    _json_safe({**(base_features or {}), feat: alt}) or {},
                    include_explanations=False,
                    include_recommendations=False,
                    persist=False,
                    source="simulation",
                )
                after = float(pred.get("probability") or 0)
                delta = after - float(baseline_prob)
            except Exception:
                continue
            out.append({
                "feature": feat,
                "label": f.get("label") or feat,
                "suggested_value": alt,
                "current": _json_safe(cur),
                "hint": hint,
                "expected_delta": round(delta, 4),
                "expected_probability": round(after, 4),
                "moves_score": abs(delta) >= 0.005,
            })
        return out

    def _scenario_key_insights(
        self,
        *,
        change_log: list[dict],
        prob_change: float,
        outcome_label: str,
        domain: str,
        moving_levers: Optional[list[dict[str, Any]]] = None,
    ) -> list[str]:
        """Plain bullets describing what the dials mean for this domain."""
        from app.recommendations.domains import DOMAIN_HR_ATTRITION

        insights: list[str] = []
        hr = domain == DOMAIN_HR_ATTRITION
        moved = abs(prob_change) >= 0.005

        if change_log and not moved:
            # Keep this short — plain_summary already states the no-move result
            movers = [
                r for r in (moving_levers or [])
                if abs(float(r.get("expected_delta") or 0)) >= 0.005
            ]
            if movers:
                bits = []
                for r in movers[:2]:
                    label = r.get("label") or r.get("feature")
                    delta = float(r.get("expected_delta") or 0)
                    bits.append(f"{label} → {r.get('suggested_value')} ({delta * 100:+.0f} pts)")
                insights.append("What does move this case: " + "; ".join(bits) + ".")
            else:
                insights.append(
                    "Explanation drivers (like satisfaction) are not always dials that change "
                    "the score — try Show all fields or a higher-risk case."
                )
            return insights

        for c in change_log[:5]:
            feat = str(c.get("feature") or "")
            fl = feat.lower().replace("_", "")
            before, after = c.get("before"), c.get("after")
            label = c.get("label") or feat
            if hr:
                if "overtime" in fl and str(after).lower() in ("no", "false", "0"):
                    insights.append(
                        f"Turning off overtime ({label}) tests workload as a retention lever."
                    )
                elif "businesstravel" in fl:
                    insights.append(
                        f"Lower travel load ({before} → {after}) may ease burnout pressure."
                    )
                elif "jobsatisfaction" in fl or "worklifebalance" in fl:
                    insights.append(
                        f"Improving {label} ({before} → {after}) is a people-ops lever for this case."
                    )
                elif "monthlyincome" in fl:
                    insights.append(
                        f"Higher compensation ({before} → {after}) is a costly but direct stay lever."
                    )
                elif "yearssincelastpromotion" in fl:
                    insights.append(
                        f"Resetting time since promotion ({before} → {after}) proxies a growth-path move."
                    )
                elif "distancefromhome" in fl:
                    insights.append(
                        f"Shorter commute proxy ({before} → {after}) stands in for hybrid flexibility."
                    )
                else:
                    insights.append(f"{label}: {before} → {after}")
            else:
                if "contract" in fl:
                    insights.append(
                        f"Contract shift ({before} → {after}) changes switching friction."
                    )
                elif "charges" in fl or "monthly" in fl:
                    insights.append(
                        f"Price / plan change ({before} → {after}) alters cost pressure."
                    )
                elif "techsupport" in fl or "security" in fl:
                    insights.append(
                        f"Service add-on ({label}: {before} → {after}) can reduce friction."
                    )
                else:
                    insights.append(f"{label}: {before} → {after}")

        ol = outcome_label.lower()
        if hr and "outcome" in ol:
            ol = "attrition"
        if prob_change < -0.05:
            insights.append(
                f"Net effect: chance of {ol} drops by about {abs(prob_change) * 100:.0f} percentage points."
            )
        elif prob_change > 0.05:
            insights.append(
                f"Warning: chance of {ol} rises by about {prob_change * 100:.0f} percentage points."
            )
        elif moved:
            insights.append(
                f"Net effect: chance of {ol} shifts by about {prob_change * 100:+.1f} points."
            )
        return insights

    def _scenario_plain_summary(
        self,
        *,
        outcome_label: str,
        is_regression: bool,
        before: float,
        after: float,
        change: float,
        change_log: list[dict],
        risk_level_change: Optional[str] = None,
        domain: Optional[str] = None,
    ) -> str:
        """One plain-language sentence for the scenario card."""
        from app.recommendations.domains import DOMAIN_HR_ATTRITION

        n = len(change_log)
        change_bits = ", ".join(
            f"{c['label']}: {c['before']} → {c['after']}"
            for c in change_log[:3]
        )
        label = outcome_label
        if domain == DOMAIN_HR_ATTRITION and str(label).lower() in ("outcome", "the outcome", ""):
            label = "attrition"
        elif domain != DOMAIN_HR_ATTRITION and str(label).lower() in ("outcome", "the outcome", ""):
            label = "churn"

        if is_regression:
            direction = "down" if change < 0 else "up" if change > 0 else "flat"
            return (
                f"With {n} tweak(s) ({change_bits or 'no real diffs'}), predicted "
                f"{label} moves from {before:.2f} to {after:.2f} ({direction})."
            )
        pp = change * 100
        if abs(pp) < 0.5:
            return (
                f"With {n} change(s) ({change_bits or 'no real diffs'}), chance of "
                f"{label} stays about {before:.0%} — these dials do not move this person's "
                f"estimate (common on already-low-risk cases)."
            )
        if pp < 0:
            move = f"drops about {abs(pp):.0f} percentage points"
        else:
            move = f"rises about {pp:.0f} percentage points"
        risk_note = ""
        if risk_level_change and risk_level_change != "unchanged":
            risk_note = f" Risk band {risk_level_change}."
        return (
            f"With {n} change(s) ({change_bits or 'no real diffs'}), chance of "
            f"{label} {move} — from {before:.0%} to {after:.0%}.{risk_note}"
        )

    def _is_numeric_feature(self, project: Project, feature: str, value: Any) -> bool:
        """True when a column can take continuous noise for Monte Carlo."""
        cfg = (project.feature_config or {}).get(feature)
        if isinstance(cfg, dict):
            ftype = str(cfg.get("type") or "").lower()
            if ftype in ("categorical", "boolean", "bool", "category"):
                return False
            if ftype in ("numeric", "number", "float", "int", "integer"):
                return True
        if isinstance(value, bool) or value in (True, False):
            return False
        if isinstance(value, str):
            low = value.strip().lower()
            if low in ("true", "false", "yes", "no", "y", "n"):
                return False
        try:
            float(value)
            return True
        except (TypeError, ValueError):
            return False

    def _score_feature_dicts(
        self,
        project: Project,
        trained_model,
        model,
        feature_dicts: list[dict[str, Any]],
        *,
        is_regression: bool,
    ) -> np.ndarray:
        """Batch-score raw feature dicts → probabilities or regression values."""
        from app.ml.pipelines.feature_pipeline import FeatureTransformer

        cols = list(project.feature_columns or [])
        raw_df = pd.DataFrame([{c: row.get(c) for c in cols} for row in feature_dicts])
        ft_path = os.path.join(trained_model.model_path, "feature_transformer.joblib")
        if os.path.exists(ft_path):
            transformer = FeatureTransformer()
            transformer.load(trained_model.model_path)
            feature_df = transformer.transform(raw_df)
        else:
            feature_df = raw_df.copy()
            if project.feature_config:
                for col, config in project.feature_config.items():
                    if col.startswith("_") or not isinstance(config, dict):
                        continue
                    if col in feature_df.columns and config.get("type") == "categorical":
                        categories = config.get("categories", [])
                        code_map = config.get("code_map")

                        def _encode(value):
                            if code_map and str(value) in code_map:
                                return code_map[str(value)]
                            if value in categories:
                                return categories.index(value)
                            return -1

                        feature_df[col] = feature_df[col].map(_encode)
            for col in cols:
                if col not in feature_df.columns:
                    feature_df[col] = 0
            if getattr(model, "feature_names", None):
                for col in model.feature_names:
                    if col not in feature_df.columns:
                        feature_df[col] = 0
                feature_df = feature_df[model.feature_names]
            else:
                feature_df = feature_df[[c for c in cols if c in feature_df.columns]]

        if is_regression:
            if hasattr(model, "predict"):
                preds = np.asarray(model.predict(feature_df), dtype=float).reshape(-1)
            else:
                preds = np.asarray(
                    [u.prediction for u in model.predict_with_uncertainty(feature_df)],
                    dtype=float,
                )
            return preds

        if hasattr(model, "predict_proba"):
            proba = model.predict_proba(feature_df)
            arr = np.asarray(proba, dtype=float)
            if arr.ndim == 2 and arr.shape[1] >= 2:
                return arr[:, 1]
            return arr.reshape(-1)
        return np.asarray(
            [u.prediction for u in model.predict_with_uncertainty(feature_df)],
            dtype=float,
        )

    def _monte_carlo_scenario(
        self,
        project: Project,
        *,
        base_features: dict[str, Any],
        after_features: dict[str, Any],
        locked_features: set[str],
        domain: str,
        n_draws: int,
        noise_scale: float,
        seed: Optional[int],
        is_regression: bool,
    ) -> Optional[dict[str, Any]]:
        """
        Sample feature noise around the case and re-score before/after many times.

        Locked features (user dials) stay fixed so the intervention is held constant.
        Returns percentiles of before/after/delta and P(improve).
        """
        n_draws = int(n_draws) if n_draws is not None else 0
        if n_draws <= 0:
            return None
        n_draws = max(20, min(n_draws, 500))
        # Important: 0.0 is a valid scale (deterministic draws) — do not use `or`
        scale = 0.05 if noise_scale is None else float(noise_scale)
        noise_scale = float(max(0.0, min(scale, 0.25)))

        trained_model = self.get_active_model(project.id)
        if not trained_model:
            return None

        from app.ml.model_loader import load_routed_model

        model = load_routed_model(
            trained_model.model_path,
            problem_type=project.problem_type,
        )

        cols = list(project.feature_columns or [])
        base = {c: (base_features or {}).get(c) for c in cols}
        after = {c: (after_features or {}).get(c) for c in cols}

        numeric_cols: list[str] = []
        for c in cols:
            if c in locked_features:
                continue
            cl = str(c).lower()
            # Skip identifiers — noise on IDs is meaningless and distorts draws
            if cl.endswith("id") or cl.endswith("_id") or cl in {
                "employeenumber",
                "employee_number",
                "customerid",
                "customer_id",
                "rownumber",
                "index",
            }:
                continue
            if self._is_numeric_feature(project, c, base.get(c)):
                numeric_cols.append(c)

        rng = np.random.default_rng(seed if seed is not None else None)
        before_rows: list[dict[str, Any]] = []
        after_rows: list[dict[str, Any]] = []

        for _ in range(n_draws):
            b = dict(base)
            a = dict(after)
            for c in numeric_cols:
                try:
                    x = float(b.get(c))
                except (TypeError, ValueError):
                    continue
                bounds = self._feature_value_bounds(c, domain)
                if bounds is not None:
                    lo, hi = bounds
                    span = max(hi - lo, 1.0)
                    sigma = noise_scale * span
                else:
                    sigma = noise_scale * max(abs(x), 1.0)
                noise = float(rng.normal(0.0, sigma))
                bx = x + noise
                # Mirror the same noise onto the after row so delta isolates the dials
                try:
                    ax = float(a.get(c)) + noise
                except (TypeError, ValueError):
                    ax = bx
                if bounds is not None:
                    lo, hi = bounds
                    bx = min(hi, max(lo, bx))
                    ax = min(hi, max(lo, ax))
                    # keep Likert-ish ints looking like ints
                    if float(lo).is_integer() and float(hi).is_integer() and span <= 10:
                        bx = int(round(bx))
                        ax = int(round(ax))
                b[c] = bx
                a[c] = ax
            before_rows.append(b)
            after_rows.append(a)

        try:
            before_scores = self._score_feature_dicts(
                project, trained_model, model, before_rows, is_regression=is_regression
            )
            after_scores = self._score_feature_dicts(
                project, trained_model, model, after_rows, is_regression=is_regression
            )
        except Exception as exc:
            import logging

            logging.getLogger(__name__).warning(
                "Monte Carlo scoring failed for project %s: %s", project.id, exc
            )
            return None

        before_scores = np.asarray(before_scores, dtype=float).reshape(-1)
        after_scores = np.asarray(after_scores, dtype=float).reshape(-1)
        n = int(min(len(before_scores), len(after_scores)))
        if n < 10:
            return None
        before_scores = before_scores[:n]
        after_scores = after_scores[:n]
        deltas = after_scores - before_scores

        def _pcts(arr: np.ndarray) -> dict[str, float]:
            return {
                "p10": round(float(np.percentile(arr, 10)), 4),
                "p50": round(float(np.percentile(arr, 50)), 4),
                "p90": round(float(np.percentile(arr, 90)), 4),
                "mean": round(float(np.mean(arr)), 4),
            }

        # Align with UI "no change" band (±0.5 pp for classification)
        improve_thresh = -0.005 if not is_regression else -1e-9
        worsen_thresh = 0.005 if not is_regression else 1e-9
        p_improve = float(np.mean(deltas < improve_thresh))
        p_worsen = float(np.mean(deltas > worsen_thresh))
        p_flat = float(np.mean((deltas >= improve_thresh) & (deltas <= worsen_thresh)))

        # Histogram on delta (pp for classification display on FE)
        hist_vals = deltas * 100.0 if not is_regression else deltas
        bins = 11
        counts, edges = np.histogram(hist_vals, bins=bins)
        return {
            "n_draws": n,
            "method": "feature_noise",
            "noise_scale": noise_scale,
            "locked_features": sorted(locked_features),
            "noisy_features": numeric_cols[:40],
            "before": _pcts(before_scores),
            "after": _pcts(after_scores),
            "delta": _pcts(deltas),
            "p_improve": round(p_improve, 3),
            "p_worsen": round(p_worsen, 3),
            "p_unchanged": round(p_flat, 3),
            "histogram": {
                "bin_edges": [round(float(e), 3) for e in edges.tolist()],
                "counts": [int(c) for c in counts.tolist()],
                "unit": "pp" if not is_regression else "value",
            },
            "plain_summary": (
                f"Across {n} noisy draws, chance this change helps is "
                f"{p_improve:.0%} "
                f"(median impact {(float(np.percentile(deltas, 50)) * (100 if not is_regression else 1)):+.1f}"
                f"{' pp' if not is_regression else ''})."
            ),
        }

    def simulate(
        self,
        project_id: str,
        base_features: dict[str, Any],
        modified_features: dict[str, Any],
        *,
        n_draws: int = 200,
        noise_scale: float = 0.05,
        seed: Optional[int] = None,
    ) -> dict[str, Any]:
        """
        Phase 5 what-if: before/after prediction, real feature diffs,
        driver shift, re-ranked recs, and plain-language impact.
        Optional Monte Carlo (n_draws>0) adds outcome distribution under feature noise.
        """
        project = self.get_project(project_id)
        if not project:
            raise ValueError("Project not found")
        is_regression = project.problem_type == "regression"
        outcome_label = str(
            project.target_description or project.target_column or "the outcome"
        )
        from app.recommendations.domains import detect_domain

        domain = detect_domain(
            feature_columns=project.feature_columns,
            features=base_features,
            project_name=project.name,
            target_column=project.target_column,
            target_description=project.target_description,
        )

        # Only real diffs — ignore no-ops
        change_log = self._diff_features(base_features, modified_features or {})
        real_mods = {c["feature"]: (modified_features or {}).get(c["feature"]) for c in change_log}
        real_mods, clamp_notes = self._sanitize_scenario_mods(
            modified=real_mods, domain=domain
        )
        # Drop mods that clamp back to the baseline (e.g. JS 4→10→4)
        effective_mods: dict[str, Any] = {}
        for k, v in real_mods.items():
            before = (base_features or {}).get(k)
            if str(_json_safe(before)) == str(_json_safe(v)):
                continue
            effective_mods[k] = v
        real_mods = effective_mods
        change_log = self._diff_features(base_features, real_mods)
        # If user dialed something but clamp wiped the effective change, keep intent in warnings
        if not change_log and clamp_notes:
            for note in list(clamp_notes):
                if "instead of" in note and "does not change" not in note:
                    clamp_notes.append(
                        "After clamping to the valid range, the value matches the original — "
                        "so the estimate cannot move on this dial alone."
                    )
                    break

        original = self.predict(
            project_id,
            _json_safe(base_features) or {},
            include_explanations=True,
            include_recommendations=False,
            persist=False,
            source="simulation",
        )

        combined = {**(base_features or {}), **real_mods}
        modified = self.predict(
            project_id,
            _json_safe(combined) or {},
            include_explanations=True,
            include_recommendations=True,
            persist=False,
            source="simulation",
        )

        suggested = self._suggested_tweaks(base_features or {}, original, project)

        # User requested a change that clamped to a no-op — still explain honestly
        noop_request = bool(clamp_notes) and not change_log

        mc = self._monte_carlo_scenario(
            project,
            base_features=base_features or {},
            after_features=combined,
            locked_features=set(real_mods.keys()),
            domain=domain,
            n_draws=n_draws,
            noise_scale=noise_scale,
            seed=seed,
            is_regression=is_regression,
        )

        if is_regression:
            original_val = float(original.get("predicted_value") or 0)
            modified_val = float(modified.get("predicted_value") or 0)
            change = modified_val - original_val
            direction = (
                "improved" if change < -1e-9
                else "worsened" if change > 1e-9
                else "unchanged"
            )
            out = {
                "original": {
                    "predicted_value": original_val,
                    "confidence": original.get("confidence", 0),
                    "confidence_interval": original.get("confidence_interval"),
                    "low_confidence": original.get("low_confidence"),
                },
                "modified": {
                    "predicted_value": modified_val,
                    "confidence": modified.get("confidence", 0),
                    "confidence_interval": modified.get("confidence_interval"),
                    "low_confidence": modified.get("low_confidence"),
                },
                "impact": change,
                "impact_percent": round(
                    change * 100 / max(abs(original_val), 0.01), 1
                ) if original_val is not None else 0,
                "direction": direction,
                "modified_features": real_mods,
                "change_log": change_log,
                "warnings": clamp_notes,
                "driver_shift": self._driver_shift(
                    original.get("explanations", {}).get("drivers")
                    or (original.get("explanations") or {}).get("shap", {}).get("top_features"),
                    modified.get("explanations", {}).get("drivers")
                    or (modified.get("explanations") or {}).get("shap", {}).get("top_features"),
                ),
                "plain_summary": self._scenario_plain_summary(
                    outcome_label=outcome_label,
                    is_regression=True,
                    before=original_val,
                    after=modified_val,
                    change=change,
                    change_log=change_log,
                    domain=domain,
                ),
                "suggested_tweaks": suggested,
                "domain": domain,
                "recommendations": modified.get("recommendations") or [],
                "decision_summary": modified.get("decision_summary"),
                "original_explanations": original.get("explanations"),
                "modified_explanations": modified.get("explanations"),
            }
            if mc:
                out["monte_carlo"] = mc
            return out

        original_prob = float(original.get("probability") or 0)
        modified_prob = float(modified.get("probability") or 0)
        prob_change = modified_prob - original_prob
        risk_change = (
            "improved" if prob_change < -0.05
            else "worsened" if prob_change > 0.05
            else "unchanged"
        )

        suggested = self._rank_tweaks_by_impact(
            project_id,
            base_features or {},
            suggested,
            original_prob,
            domain=domain,
        )
        if abs(prob_change) < 0.005 and (change_log or noop_request):
            fallback = self._probe_fallback_levers(
                project_id,
                base_features or {},
                original_prob,
                domain=domain,
                project=project,
            )
            # Prefer probed levers that move the needle
            seen = {s.get("feature") for s in suggested}
            for f in fallback:
                if f.get("feature") not in seen:
                    suggested.append(f)
                    seen.add(f.get("feature"))
            suggested = sorted(
                suggested,
                key=lambda r: float(r.get("expected_delta") or 0),
            )
        # Never surface 0-delta "suggestions" as actionable levers
        suggested = [
            s for s in (suggested or [])
            if abs(float(s.get("expected_delta") or 0)) >= 0.005
        ]

        from app.ml.soft_range import interval_is_soft

        def _soft(pred: dict) -> dict:
            ci = pred.get("confidence_interval") or {}
            return interval_is_soft(
                point=float(pred.get("probability") or 0.5),
                lower=float(ci.get("lower", 0)),
                upper=float(ci.get("upper", 1)),
                low_confidence=bool(pred.get("low_confidence")),
                is_regression=False,
            )

        before_soft = _soft(original)
        after_soft = _soft(modified)

        key_insights = self._scenario_key_insights(
            change_log=change_log,
            prob_change=prob_change,
            outcome_label=outcome_label,
            domain=domain,
            moving_levers=suggested,
        )
        if noop_request and not key_insights:
            key_insights = [
                "That dial is already at (or clamped to) its original value, so the estimate did not move. "
                "Use “Dials that move this case,” or show all fields."
            ]

        plain = self._scenario_plain_summary(
            outcome_label=outcome_label,
            is_regression=False,
            before=original_prob,
            after=modified_prob,
            change=prob_change,
            change_log=change_log or (
                [{"label": "requested dial", "before": "—", "after": "clamped to original"}]
                if noop_request
                else []
            ),
            risk_level_change=risk_change,
            domain=domain,
        )

        out = {
            "original": {
                "probability": original_prob,
                "confidence": original.get("confidence", 0),
                "risk_level": original.get("risk_level", "unknown"),
                "confidence_interval": original.get("confidence_interval"),
                "low_confidence": original.get("low_confidence"),
                "soft_case": bool(before_soft.get("is_soft")),
            },
            "modified": {
                "probability": modified_prob,
                "confidence": modified.get("confidence", 0),
                "risk_level": modified.get("risk_level", "unknown"),
                "confidence_interval": modified.get("confidence_interval"),
                "low_confidence": modified.get("low_confidence"),
                "soft_case": bool(after_soft.get("is_soft")),
            },
            "impact": prob_change,
            "impact_percent": round(
                prob_change * 100 / max(abs(float(original_prob)), 0.01), 1
            ) if original_prob is not None else 0,
            "risk_level_change": risk_change,
            "direction": risk_change,
            "modified_features": real_mods,
            "change_log": change_log,
            "warnings": clamp_notes,
            "driver_shift": self._driver_shift(
                original.get("explanations", {}).get("drivers")
                or (original.get("explanations") or {}).get("shap", {}).get("top_features"),
                modified.get("explanations", {}).get("drivers")
                or (modified.get("explanations") or {}).get("shap", {}).get("top_features"),
            ),
            "plain_summary": plain,
            "key_insights": key_insights,
            "suggested_tweaks": suggested,
            "domain": domain,
            "recommendations": modified.get("recommendations") or [],
            "decision_summary": modified.get("decision_summary"),
            "original_explanations": original.get("explanations"),
            "modified_explanations": modified.get("explanations"),
            "insight_brief_after": modified.get("insight_brief"),
        }
        if mc:
            out["monte_carlo"] = mc
        return out

    def scenario_levers(
        self,
        project_id: str,
        base_features: dict[str, Any],
    ) -> dict[str, Any]:
        """
        Rank what-if dials by *actual* score movement for this case.

        SHAP "drivers" explain contribution; they are not always the dials that
        move the estimate when changed. What-if focus should use this list.
        """
        project = self.get_project(project_id)
        if not project:
            raise ValueError("Project not found")
        if project.problem_type == "regression":
            return {
                "levers": [],
                "plain_summary": "Scenario levers are ranked for yes/no outcomes.",
                "feature_names": [],
            }

        from app.recommendations.domains import detect_domain

        domain = detect_domain(
            feature_columns=project.feature_columns,
            features=base_features,
            project_name=project.name,
            target_column=project.target_column,
            target_description=project.target_description,
        )

        original = self.predict(
            project_id,
            _json_safe(base_features) or {},
            include_explanations=True,
            include_recommendations=False,
            persist=False,
            source="simulation",
        )
        baseline = float(original.get("probability") or 0)
        suggested = self._suggested_tweaks(base_features or {}, original, project)
        ranked = self._rank_tweaks_by_impact(
            project_id,
            base_features or {},
            suggested,
            baseline,
            domain=domain,
        )
        fallback = self._probe_fallback_levers(
            project_id,
            base_features or {},
            baseline,
            domain=domain,
            project=project,
        )
        driver_nudges = self._probe_driver_nudges(
            project_id,
            base_features or {},
            baseline,
            original,
            domain=domain,
        )

        by_feat: dict[str, dict[str, Any]] = {}
        for row in list(ranked or []) + list(fallback or []) + list(driver_nudges or []):
            feat = row.get("feature")
            if not feat:
                continue
            prev = by_feat.get(feat)
            if prev is None or abs(float(row.get("expected_delta") or 0)) > abs(
                float(prev.get("expected_delta") or 0)
            ):
                by_feat[feat] = row

        all_rows = sorted(
            by_feat.values(),
            key=lambda r: (
                0 if abs(float(r.get("expected_delta") or 0)) >= 0.005 else 1,
                float(r.get("expected_delta") or 0),
            ),
        )
        moving = [
            r for r in all_rows if abs(float(r.get("expected_delta") or 0)) >= 0.005
        ]
        # Focus list: movers first, then related explanation fields for editing
        focus_rows: list[dict[str, Any]] = list(moving)
        for r in all_rows:
            if len(focus_rows) >= 6:
                break
            if r.get("feature") in {x.get("feature") for x in focus_rows}:
                continue
            focus_rows.append(r)

        # Sidebar “dials that move” — only real movers (never pad with 0-delta dials)
        display_levers = moving[:8]
        names = [r.get("feature") for r in focus_rows if r.get("feature")]
        n_move = len(moving)
        if n_move >= 2:
            plain = (
                f"{n_move} dials change this person's estimate. "
                f"Focus shows {len(names)} related fields to edit."
            )
        elif n_move == 1:
            only = display_levers[0].get("label") or display_levers[0].get("feature")
            plain = (
                f"Only “{only}” strongly moves this estimate among the dials we probed. "
                f"Satisfaction / overtime may not shift a calm case like this."
            )
        else:
            plain = (
                "None of the usual dials move this estimate much — the score is already flat "
                "for this person. Try Show all fields, or pick a higher-risk case."
            )

        return {
            "levers": _json_safe(display_levers),
            "feature_names": names,
            "baseline_probability": baseline,
            "plain_summary": plain,
            "domain": domain,
            "moving_count": n_move,
        }
