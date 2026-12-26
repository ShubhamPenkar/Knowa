"""Shared API fixture: a fresh app, database and file store per test module."""

import io
import os

# A real key in .env or the shell must never be used by a test. Set before the app loads its settings.
os.environ.update(ASSISTANT_PROVIDER="gemini", GEMINI_API_KEY="", GOOGLE_API_KEY="", ASSISTANT_DAILY_LIMIT="50")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db


class Api:
    """Thin client that signs in and speaks CSV."""

    def __init__(self, client, Session):
        self.client, self.Session = client, Session
        self.headers = {}

    def signup(self, slug="acme"):
        r = self.client.post(
            "/api/auth/signup",
            json={
                "organization_name": slug,
                "organization_slug": slug,
                "email": f"owner@{slug}.example.com",
                "password": "a-long-password",
                "name": "Owner",
            },
        )
        assert r.status_code == 200, r.text
        self.headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
        return r.json()

    def call(self, method, path, expect=200, headers=None, **kwargs):
        r = self.client.request(method, f"/api{path}", headers=headers or self.headers, **kwargs)
        assert r.status_code == expect, f"{r.status_code}: {r.text}"
        return r.json()

    def upload(self, path, df, expect=200, **form):
        buffer = io.BytesIO(df.to_csv(index=False).encode())
        return self.call(
            "POST", path, expect, files={"file": ("data.csv", buffer, "text/csv")}, data=form
        )


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    from app.config import get_settings
    from app.main import app

    settings = get_settings()
    saved = {k: getattr(settings, k) for k in ("data_path", "model_path", "enable_optuna")}
    root = tmp_path_factory.mktemp("knowa")
    settings.data_path, settings.model_path = str(root), str(root / "models")
    settings.enable_optuna = False

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(autoflush=False, bind=engine)

    def override():
        with Session() as db:
            yield db

    app.dependency_overrides[get_db] = override
    yield Api(TestClient(app), Session)
    app.dependency_overrides.clear()
    engine.dispose()
    for key, value in saved.items():
        setattr(settings, key, value)
