"""Sign-in limits and password reset."""

import re
from datetime import datetime, timedelta

import pytest

from app.config import Settings, get_settings
from app.db.models import AuthAttempt, PasswordReset, User
from app.services import email_service

PASSWORD = "a-long-password"


@pytest.fixture(scope="module")
def owner(api):
    return api.signup()


@pytest.fixture(autouse=True)
def fresh_limits(api):
    yield
    with api.Session() as db:
        db.query(AuthAttempt).delete()
        db.commit()


def login(api, email, password, expect):
    return api.call("POST", "/auth/login", expect, json={"email": email, "password": password})


def join(api, email, role):
    invite = api.call("POST", "/auth/invitations", json={"email": email, "role": role})
    return api.call(
        "POST",
        "/auth/invitations/accept",
        json={"token": invite["token"], "name": role, "password": PASSWORD},
    )


def bearer(session):
    return {"Authorization": f"Bearer {session['access_token']}"}


def test_guessing_one_account_is_stopped(api, owner):
    email = owner["user"]["email"]
    for _ in range(get_settings().login_attempts_per_account):
        login(api, email, "wrong", 401)
    # Even the right password has to wait, whatever the spelling of the email
    login(api, email.upper(), PASSWORD, 429)
    with api.Session() as db:
        past = datetime.utcnow() - timedelta(minutes=get_settings().login_window_minutes + 1)
        db.query(AuthAttempt).update({"created_at": past})
        db.commit()
    login(api, email, PASSWORD, 200)


def test_unknown_accounts_look_the_same(api, owner):
    assert login(api, "nobody@acme.example.com", "x", 401) == login(
        api, owner["user"]["email"], "x", 401
    )


def test_guessing_many_accounts_is_stopped(api, owner, monkeypatch):
    monkeypatch.setattr(get_settings(), "login_attempts_per_address", 5)
    for i in range(4):
        login(api, f"user{i}@acme.example.com", "wrong", 401)
    # Signing in to your own account doesn't wipe the slate
    login(api, owner["user"]["email"], PASSWORD, 200)
    login(api, "user5@acme.example.com", "wrong", 401)
    login(api, "user6@acme.example.com", "wrong", 429)


def test_very_long_passwords_are_just_wrong(api, owner):
    login(api, owner["user"]["email"], "x" * 500, 401)


def test_reset_by_email(api, owner, monkeypatch):
    sent = []
    monkeypatch.setattr("app.routes.auth.send_email", lambda *a: sent.append(a))
    ask = {"email": owner["user"]["email"]}

    # Without a mail server nothing is made or sent
    reply = api.call("POST", "/auth/password-reset/request", json=ask)
    assert reply == {"email_enabled": False} and not sent

    monkeypatch.setattr(get_settings(), "smtp_host", "mail.example.com")
    known = api.call("POST", "/auth/password-reset/request", json=ask)
    unknown = api.call(
        "POST", "/auth/password-reset/request", json={"email": "nobody@acme.example.com"}
    )
    assert known == unknown and len(sent) == 1
    token = re.search(r"/reset-password#(\S+)", sent[0][2]).group(1)
    with api.Session() as db:
        assert token not in db.query(PasswordReset).one().token_hash

    body = {"token": token, "password": "a-brand-new-password"}
    api.call("POST", "/auth/password-reset/confirm", 400, json={**body, "password": "short"})
    api.call("POST", "/auth/password-reset/confirm", json=body)
    api.call("POST", "/auth/password-reset/confirm", 400, json=body)  # single use
    api.call("GET", "/auth/me", 401)  # old sessions end
    login(api, ask["email"], PASSWORD, 401)
    api.headers = bearer(login(api, ask["email"], body["password"], 200))
    api.call("GET", "/auth/me")

    # Asking over and over doesn't flood someone's inbox
    for _ in range(5):
        api.call("POST", "/auth/password-reset/request", json=ask)
    assert len(sent) <= 4


def test_reset_links_expire(api, owner):
    member = join(api, "slow@acme.example.com", "member")
    link = api.call("POST", f"/auth/members/{member['user']['id']}/password-reset")
    with api.Session() as db:
        db.query(PasswordReset).update({"expires_at": datetime.utcnow() - timedelta(seconds=1)})
        db.commit()
    body = {"token": link["token"], "password": "another-password"}
    api.call("POST", "/auth/password-reset/confirm", 400, json=body)


def test_admins_cannot_reach_upwards(api, owner):
    admin = join(api, "admin@acme.example.com", "admin")
    other = join(api, "admin2@acme.example.com", "admin")
    member = join(api, "member@acme.example.com", "member")

    def reset(user_id, expect, headers):
        path = f"/auth/members/{user_id}/password-reset"
        return api.call("POST", path, expect, headers=headers)

    reset(owner["user"]["id"], 400, bearer(admin))
    reset(other["user"]["id"], 400, bearer(admin))
    reset(admin["user"]["id"], 400, bearer(admin))
    reset(admin["user"]["id"], 403, bearer(member))
    reset(other["user"]["id"], 200, api.headers)
    first = reset(member["user"]["id"], 200, bearer(admin))
    second = reset(member["user"]["id"], 200, bearer(admin))
    body = {"password": "another-password"}
    # A newer link replaces the older one
    api.call("POST", "/auth/password-reset/confirm", 400, json={**body, "token": first["token"]})
    # A disabled account can't come back through a reset link
    path = f"/auth/members/{member['user']['id']}"
    api.call("PATCH", path, json={"is_active": False})
    api.call("POST", "/auth/password-reset/confirm", 400, json={**body, "token": second["token"]})
    api.call("PATCH", path, json={"is_active": True})

    mine, rival = api.headers, api.signup("rival")
    reset(member["user"]["id"], 400, bearer(rival))
    api.headers = mine


def test_email_settings_must_be_complete():
    with pytest.raises(ValueError, match="SMTP_FROM"):
        Settings(smtp_host="mail.example.com", _env_file=None)
    with pytest.raises(ValueError, match="PUBLIC_URL"):
        Settings(
            environment="production", jwt_secret="x" * 40, smtp_host="mail.example.com",
            smtp_from="a@example.com", _env_file=None,
        )


def test_mail_failures_do_not_leak_the_link(monkeypatch, caplog):
    monkeypatch.setattr(get_settings(), "smtp_host", "127.0.0.1")
    monkeypatch.setattr(get_settings(), "smtp_port", 1)
    monkeypatch.setattr(get_settings(), "smtp_from", "knowa@example.com")
    assert email_service.send_email("a@example.com", "Hi", "secret-link") is False
    assert "Could not send email" in caplog.text and "secret-link" not in caplog.text
