"""Domain detection for recommendation catalogs.

Telecom and HR get their own action sets when the project's name or columns
point to them. Everything else uses a generic set that makes sense for any
business, so a gym is never told to move customers to a fibre plan.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Optional

DOMAIN_TELCO = "telco"
DOMAIN_HR_ATTRITION = "hr_attrition"
DOMAIN_GENERIC = "generic"
DOMAIN_REMINDER = "reminder"  # payments and appointments: about a date, not a relationship
DOMAIN_SERVICE = "service"  # returns and complaints: about something going wrong

_PROBLEM_DOMAINS = {
    "default": DOMAIN_REMINDER,
    "late payment": DOMAIN_REMINDER,
    "missed appointment": DOMAIN_REMINDER,
    "product return": DOMAIN_SERVICE,
    "complaint": DOMAIN_SERVICE,
}

DEFAULT_DOMAIN = DOMAIN_GENERIC

_HR_FEATURE_MARKERS = {
    "overtime",
    "jobsatisfaction",
    "environmentsatisfaction",
    "worklifebalance",
    "yearsatcompany",
    "yearssincelastpromotion",
    "yearswithcurrmanager",
    "distancefromhome",
    "businesstravel",
    "monthlyincome",
    "numcompaniesworked",
    "stockoptionlevel",
    "trainingtimeslastyear",
    "jobinvolvement",
    "relationshipsatisfaction",
    "totalworkingyears",
    "percentsalaryhike",
}

_TELCO_FEATURE_MARKERS = {
    "monthlycharges",
    "totalcharges",
    "contract",
    "techsupport",
    "onlinesecurity",
    "internetservice",
    "streamingtv",
    "paymentmethod",
    "tenure",
    "phoneservice",
}


def _norm_token(name: str) -> str:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(name))
    s = s.lower().replace("-", "_").replace(" ", "_")
    return re.sub(r"_+", "", s).strip("_")  # collapse for marker match


def detect_domain(
    *,
    feature_columns: Optional[Iterable[str]] = None,
    features: Optional[dict[str, Any]] = None,
    project_name: Optional[str] = None,
    target_column: Optional[str] = None,
    target_description: Optional[str] = None,
) -> str:
    """
    Infer recommendation domain.

    Preference order: strong name/target hints, then feature-set markers.
    Falls back to the generic catalog when neither is clear.
    """
    problem = _PROBLEM_DOMAINS.get((target_description or "").strip().lower())
    if problem:
        return problem
    text = " ".join(
        str(x or "").lower()
        for x in (project_name, target_column, target_description)
    )
    if any(
        tok in text
        for tok in (
            "attrition",
            "employee",
            "workforce",
            "hr ",
            " hr",
            "turnover",
            "resign",
        )
    ):
        return DOMAIN_HR_ATTRITION
    if any(tok in text for tok in ("telco", "telecom")):
        return DOMAIN_TELCO

    cols = list(feature_columns or [])
    if not cols and features:
        cols = list(features.keys())
    norms = {_norm_token(c) for c in cols}

    hr_hits = sum(1 for m in _HR_FEATURE_MARKERS if m in norms or any(m in n for n in norms))
    telco_hits = sum(
        1 for m in _TELCO_FEATURE_MARKERS if m in norms or any(m in n for n in norms)
    )

    if hr_hits >= 3 and hr_hits > telco_hits:
        return DOMAIN_HR_ATTRITION
    if telco_hits >= 3:
        return DOMAIN_TELCO
    if hr_hits >= 2:
        return DOMAIN_HR_ATTRITION
    return DEFAULT_DOMAIN
