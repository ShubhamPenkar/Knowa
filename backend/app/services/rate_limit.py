"""Attempt limits, kept in the database so they hold across several server processes."""

from __future__ import annotations

import ipaddress
from datetime import datetime, timedelta
from typing import Optional

from fastapi import HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db.models import AuthAttempt, hash_secret

KEEP_FOR = timedelta(days=1)


def client_address(request: Request) -> str:
    """Who is calling. IPv6 users own a whole /64, so that counts as one caller.

    Forwarding headers are not read here because anyone can send them. Behind a
    proxy, run uvicorn with --proxy-headers and --forwarded-allow-ips.
    """
    host = request.client.host if request.client else "unknown"
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host
    if address.version == 6:
        return str(ipaddress.ip_network((address, 64), strict=False))
    return host


def _key(bucket: str, value: str) -> str:
    # Hashed so the table is not a list of people's emails and addresses
    return hash_secret(f"{bucket}:{value.strip().lower()}")


def take(db: Session, bucket: str, value: str, *, limit: int, window: timedelta) -> Optional[str]:
    """Use up one attempt. Returns its id, or None when the limit is reached.

    The attempt is saved before counting, so parallel requests can't slip past.
    Refused attempts are not kept: trying again doesn't extend the wait.
    """
    now = datetime.utcnow()
    attempt = AuthAttempt(key=_key(bucket, value), created_at=now)
    db.query(AuthAttempt).filter(AuthAttempt.created_at < now - KEEP_FOR).delete(
        synchronize_session=False
    )
    db.add(attempt)
    db.commit()
    attempt_id = attempt.id
    used = (
        db.query(func.count(AuthAttempt.id))
        .filter(AuthAttempt.key == attempt.key, AuthAttempt.created_at > now - window)
        .scalar()
    )
    if used > limit:
        give_back(db, attempt_id)
        return None
    return attempt_id


def give_back(db: Session, attempt_id: str) -> None:
    db.query(AuthAttempt).filter(AuthAttempt.id == attempt_id).delete(synchronize_session=False)
    db.commit()


def clear(db: Session, bucket: str, value: str) -> None:
    db.query(AuthAttempt).filter(AuthAttempt.key == _key(bucket, value)).delete(
        synchronize_session=False
    )
    db.commit()


def too_many(window: timedelta) -> HTTPException:
    minutes = int(window.total_seconds() // 60)
    return HTTPException(
        status_code=429,
        detail=f"Too many attempts. Wait {minutes} minutes and try again.",
        headers={"Retry-After": str(minutes * 60)},
    )
