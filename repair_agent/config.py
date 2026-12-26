"""All settings, read once from the environment or a .env file."""

from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent
INDIA = ZoneInfo("Asia/Kolkata")

# LangSmith reads os.environ directly, so .env has to be exported, not only parsed.
load_dotenv(ROOT / ".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    llm_mode: str = "live"
    llm_provider: str = "azure_openai"
    azure_openai_endpoint: str = ""
    azure_openai_api_key: str = ""
    azure_openai_deployment: str = "gpt-4.1-mini"
    azure_openai_api_version: str = "2025-04-01-preview"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"

    postgres_url: str = "postgresql://postgres:postgres@localhost:5432/repair"
    mongo_url: str = "mongodb://localhost:27017"
    mongo_db: str = "repair"

    service_date: date | None = None
    ops_user: str = "ops"
    ops_password: str = ""

    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_from_number: str = ""
    twilio_test_number: str = ""
    public_url: str = ""

    # Conversation and scheduling policy
    max_call_attempts: int = 3
    max_wrong_keys: int = 3
    max_slot_tries: int = 2
    max_field_asks: int = 2
    max_turns: int = 14
    booking_horizon_days: int = 7
    parallel_calls: int = 4

    @field_validator("service_date", mode="before")
    @classmethod
    def _blank_means_tomorrow(cls, value):
        return value or None

    def day(self) -> date:
        """The day being confirmed: SERVICE_DATE if set, otherwise tomorrow in India."""
        return self.service_date or (datetime.now(INDIA).date() + timedelta(days=1))


@lru_cache
def settings() -> Settings:
    return Settings()
