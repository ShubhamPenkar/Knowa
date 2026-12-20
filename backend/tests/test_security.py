"""Access rules: secrets, keys, roles, invites and limits."""

import pytest

from app.config import Settings
from app.db.models import APIKey, Organization, User
from app.database import hash_plaintext_api_keys


@pytest.fixture(scope="module")
def owner(api):
    return api.signup()


def test_production_refuses_published_or_short_secrets():
    for secret in ("dev-secret-change-in-production", "change-me-in-production", "short"):
        with pytest.raises(ValueError, match="JWT_SECRET"):
            Settings(environment="production", jwt_secret=secret, _env_file=None)
    assert Settings(environment="production", jwt_secret="x" * 40, _env_file=None)


def test_failed_signup_leaves_nothing_behind(api, owner):
    body = {
        "organization_name": "Second",
        "organization_slug": "second",
        "email": owner["user"]["email"].upper(),
        "password": "a-long-password",
        "name": "Copy",
    }
    api.call("POST", "/auth/signup", 400, json=body)
    api.call("POST", "/auth/signup", 400, json={**body, "email": "n@x.example.com", "password": "short"})
    with api.Session() as db:
        assert db.query(Organization).filter_by(slug="second").count() == 0


def test_api_keys_are_hashed_and_limited_to_their_scope(api, owner):
    key = api.call("POST", "/auth/api-keys", json={"name": "CRM"})["key"]
    with api.Session() as db:
        stored = db.query(APIKey).one()
        assert key not in stored.key and stored.key_prefix == key[:10]
    headers = {"X-API-Key": key}
    api.call("GET", "/projects", headers=headers)
    api.call("GET", "/datasets", 403, headers=headers)
    api.call("POST", "/projects/any/train", 403, headers=headers)
    api.call("GET", "/projects", 401, headers={"X-API-Key": key + "x"})
    api.call("POST", "/auth/api-keys", 400, json={"name": "bad", "scopes": ["everything"]})


def test_old_plaintext_keys_keep_working(api, owner):
    with api.Session() as db:
        org = db.query(Organization).first()
        db.add(APIKey(organization_id=org.id, name="old", key="di_legacy-secret", scopes=["predict"]))
        db.commit()
        hash_plaintext_api_keys(db.connection())
        db.commit()
        assert db.query(APIKey).filter_by(key="di_legacy-secret").count() == 0
    api.call("GET", "/projects", headers={"X-API-Key": "di_legacy-secret"})


def test_invite_join_and_disable(api, owner):
    email = "viewer@acme.example.com"
    invite = api.call("POST", "/auth/invitations", json={"email": email, "role": "viewer"})
    token = {"token": invite["token"]}
    found = api.call("POST", "/auth/invitations/lookup", json=token)
    assert (found["email"], found["organization"]) == (email, "acme")

    join = {**token, "name": "Vic", "password": "another-password"}
    session = api.call("POST", "/auth/invitations/accept", json=join)
    api.call("POST", "/auth/invitations/accept", 400, json=join)  # single use

    viewer = {"Authorization": f"Bearer {session['access_token']}"}
    api.call("GET", "/projects", headers=viewer)
    api.call("DELETE", "/projects/any", 403, headers=viewer)
    api.call("POST", "/auth/invitations", 403, headers=viewer, json={"email": "z@z.example.com"})

    api.call("PATCH", f"/auth/members/{session['user']['id']}", json={"is_active": False})
    api.call("GET", "/projects", 401, headers=viewer)
    # The owner can't lock themselves out
    api.call("PATCH", f"/auth/members/{owner['user']['id']}", 400, json={"is_active": False})


def test_members_cannot_invite_owners(api, owner):
    api.call("POST", "/auth/invitations", 400, json={"email": "b@b.example.com", "role": "owner"})


def test_large_uploads_are_refused(api, owner, monkeypatch):
    import pandas as pd

    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "max_upload_mb", 1)
    big = pd.DataFrame({"a": ["x" * 100] * 12_000, "b": range(12_000)})
    error = api.upload("/datasets", big, 413, name="big")
    assert "1 MB" in error["detail"]
