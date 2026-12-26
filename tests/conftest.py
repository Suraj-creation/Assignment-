"""Tests run on their own databases and replay recorded model answers, so they need no API key.

To refresh the recordings after changing a prompt: LLM_MODE=record pytest
To run groups of tests side by side, give each its own database: TEST_DB=repair_test_2 pytest tests/test_day.py
"""

import os

import psycopg
import pytest
from psycopg import sql

ADMIN_URL = os.environ.get("POSTGRES_URL", "postgresql://postgres:postgres@localhost:5432/repair")
os.environ.setdefault("LLM_MODE", "replay")
TEST_DB = os.environ.get("TEST_DB", "repair_test")
os.environ["LANGSMITH_TRACING"] = os.environ.get("TEST_TRACING", "false")
os.environ["POSTGRES_URL"] = ADMIN_URL.rsplit("/", 1)[0] + f"/{TEST_DB}"
os.environ["MONGO_DB"] = TEST_DB
os.environ["SERVICE_DATE"] = "2026-12-29"
os.environ["OPS_USER"], os.environ["OPS_PASSWORD"] = "ops", "test-password"
os.environ["TWILIO_AUTH_TOKEN"], os.environ["PUBLIC_URL"] = "test-token", "https://example.test"


@pytest.fixture(scope="session", autouse=True)
def test_database():
    with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (TEST_DB,)).fetchone():
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(TEST_DB)))


@pytest.fixture
def fresh():
    """The starting scenario: 10 visits, 3 technicians, 4 waiting customers."""
    from repair_agent import setup
    from repair_agent.config import settings

    setup.reset_all()
    return settings().day()
