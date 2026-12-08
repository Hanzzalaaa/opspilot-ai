"""Tests run on an in-memory database with every integration faked: no network, no keys, no worker."""

import os
import tempfile

os.environ.update(
    DATABASE_URL="sqlite://",
    TASKS_EAGER="true",
    LLM_MODE="fake", GOOGLE_MODE="fake", HUBSPOT_MODE="fake", TWILIO_MODE="fake", VOICE_MODE="fake",
    QDRANT_URL="",
    STORAGE_DIR=tempfile.mkdtemp(prefix="opspilot-test-"),
    VOICE_TEST_NUMBER="+15550001111",
    TWILIO_FROM_NUMBER="+15550002222",
    SEED_PASSWORD="test-password",
    EMAIL_TEST_TO="", GMAIL_READ="false",
    QUIET_START_HOUR="0", QUIET_END_HOUR="0",  # no quiet hours unless a test sets them
    # Nothing is read from a developer's .env: the suite never sees a real key or secret.
    SERVICE_KEY="dev-service-key", JWT_SECRET="test-jwt-secret-that-is-long-enough-for-hs256", STREAM_SECRET="test-stream-secret",
    OPENAI_API_KEY="", GROQ_API_KEY="", TWILIO_ACCOUNT_SID="", TWILIO_AUTH_TOKEN="", TWILIO_API_KEY_SID="SKtest", TWILIO_API_KEY_SECRET="test-twilio-key-secret-long-enough-for-hs256", TWILIO_TWIML_APP_SID="APtest", HUBSPOT_TOKEN="",
    GOOGLE_CLIENT_ID="", GOOGLE_CLIENT_SECRET="", GOOGLE_REFRESH_TOKEN="",
    PUBLIC_URL="http://localhost:8000", COMPANY_NAME="Opperate", TIMEZONE="Asia/Karachi",
)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app import integrations, synthetic  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Job  # noqa: E402
from app.modules.sales import service as sales_service  # noqa: E402
from app.seed import seed  # noqa: E402

SERVICE = {"X-Service-Key": "dev-service-key"}


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    integrations.reset()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(sales_service, "fetch_site", lambda url: synthetic.SITE_TEXT if "demo-technologies" in url else "")
    with SessionLocal() as db:
        seed(db)
    yield


@pytest.fixture
def db():
    with SessionLocal() as s:
        yield s


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def auth(client):
    """auth("recruiter") gives that demo user's headers."""
    cache: dict[str, dict[str, str]] = {}

    def headers(role: str) -> dict[str, str]:
        if role not in cache:
            r = client.post("/api/auth/login", json={"email": f"{role}@opspilot.example", "password": "test-password"})
            assert r.status_code == 200, r.text
            cache[role] = {"Authorization": f"Bearer {r.json()['token']}"}
        return cache[role]

    return headers


@pytest.fixture
def job_id(db):
    return db.scalar(select(Job.id))


@pytest.fixture
def google():
    return integrations.google()


@pytest.fixture
def llm():
    return integrations.llm()


def pending(client, auth, entity_id: str, role: str = "admin") -> dict:
    r = client.get(f"/api/entities/{entity_id}/pending-approval", headers=auth(role))
    assert r.status_code == 200, r.text
    return r.json()


def decide(client, auth, entity_id: str, action: str, role: str, note: str = ""):
    approval = pending(client, auth, entity_id)
    assert approval["id"], f"no pending approval for {entity_id}"
    return client.post(f"/api/approvals/{approval['id']}/decide", json={"action": action, "note": note}, headers=auth(role))
