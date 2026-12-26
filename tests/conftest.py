"""Tests run on their own databases and replay recorded model answers, so they need no API key.

To refresh the recordings after changing a prompt: LLM_MODE=record pytest
"""

import os

import psycopg
import pytest

ADMIN_URL = os.environ.get("POSTGRES_URL", "postgresql://postgres:postgres@localhost:5432/repair")
os.environ.setdefault("LLM_MODE", "replay")
os.environ["LANGSMITH_TRACING"] = os.environ.get("TEST_TRACING", "false")
os.environ["POSTGRES_URL"] = ADMIN_URL.rsplit("/", 1)[0] + "/repair_test"
os.environ["MONGO_DB"] = "repair_test"
os.environ["SERVICE_DATE"] = "2026-12-29"
os.environ["OPS_USER"], os.environ["OPS_PASSWORD"] = "ops", "test-password"
os.environ["TWILIO_AUTH_TOKEN"], os.environ["PUBLIC_URL"] = "test-token", "https://example.test"


@pytest.fixture(scope="session", autouse=True)
def test_database():
    with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = 'repair_test'").fetchone():
            conn.execute("CREATE DATABASE repair_test")


@pytest.fixture
def fresh():
    """The starting scenario: 10 visits, 3 technicians, 4 waiting customers."""
    from repair_agent import setup
    from repair_agent.config import settings

    setup.reset_all()
    return settings().day()
