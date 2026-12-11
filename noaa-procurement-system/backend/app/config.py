"""Application configuration using Pydantic Settings."""
import re
from datetime import date
from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.models.estimate import MAX_UNIT_PRICE


# The bounds of PREPARATION_TIMEOUT_SECONDS (see the setting).
MIN_PREPARATION_TIMEOUT_SECONDS = 30
MAX_PREPARATION_TIMEOUT_SECONDS = 540


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    # Application
    APP_NAME: str = "NOAA Procurement System"
    APP_ENV: str = "development"
    DEBUG: bool = False
    LOG_LEVEL: str = "INFO"

    # API
    API_V1_PREFIX: str = "/api"
    CORS_ORIGINS: list[str] = ["http://localhost:3000", "http://localhost:5173"]

    # LLM Provider Configuration
    LLM_PROVIDER: str = "gemini"  # gemini | bedrock | ollama
    # AWS Bedrock Configuration (used when LLM_PROVIDER=bedrock)
    BEDROCK_MODEL_ID: str | None = None
    AWS_REGION: str = "us-east-1"
    # Google Vertex AI Configuration
    VERTEX_PROJECT_ID: str | None = None
    VERTEX_LOCATION: str = "us-central1"
    GEMINI_MODEL: str = "gemini-2.5-flash"
    GOOGLE_APPLICATION_CREDENTIALS: str | None = None
    OLLAMA_BASE_URL: str = "http://ollama:11434"
    OLLAMA_MODEL: str = "llama3.2"
    # Price research for the independent estimate: agent | off. "agent" takes
    # effect only when the LLM provider supports search (Gemini on Vertex AI).
    RESEARCH_MODE: str = "agent"

    # SAM.gov Entity API key for the sourcing checks (manufacturer and vendor
    # registration). Use a federal user's key: a non-federal key without a SAM
    # role allows only 10 requests a day. Unset means the SAM checks are skipped.
    SAM_API_KEY: str | None = None
    # The day the SAM.gov key expires, as YYYY-MM-DD (a key must be renewed every so often, at
    # sam.gov, by the person it belongs to). Optional. From 14 days before that day, and after
    # it, a warning at startup and a note on every prepared purchase say that the key needs
    # renewing. Nothing checks it against SAM.gov: write the new date when the key is renewed.
    SAM_API_KEY_EXPIRES: date | None = None

    # --- Shared deployment behind a sign-in proxy (all optional; unset = single-user behaviour) ---
    # Request header carrying the signed-in person's email, e.g. Cf-Access-Authenticated-User-Email.
    # When set, every intake has an owner and a person sees only their own.
    # SECURITY: the header is trusted as given. Nothing here checks that the proxy sent it (no
    # token or signature is verified), so anyone who can reach this backend directly can send
    # the header and be anyone, an administrator included. The backend must be reachable ONLY
    # through the sign-in proxy that sets the header (and that strips it from what clients
    # send). A warning says so at startup.
    IDENTITY_HEADER: str | None = None
    # People who see every intake and may change Settings. JSON list in the environment.
    ADMIN_EMAILS: list[str] = []
    # Shared secret for /api/service (the workflow app). Unset = the service API does not exist.
    # At least 32 characters (space around it is ignored); a shorter one counts as unset, with a
    # warning at startup.
    SERVICE_API_TOKEN: str | None = None
    # A return link is accepted only when it starts with this, e.g. https://workflow.example.gov/
    RETURN_URL_PREFIX: str | None = None
    # How the workflow app's references begin, e.g. PROC-. When set, the wizard does not start
    # a NEW intake, or file a quote, under a number that begins with it (letter case ignored):
    # those numbers are handed out by the workflow app, in sequence, and are not for anyone to
    # take in advance. The service API and intakes it has made are not affected.
    SERVICE_REFERENCE_PREFIX: str | None = None

    # --- "Prepare this purchase" (service API only; needs SERVICE_API_TOKEN) ---
    # The whole unattended run's limit, in seconds: from 30 to 540. Under 30 a run can do
    # nothing (one lookup in SAM.gov alone is waited for up to 20). The workflow app takes a
    # preparation it asked for 600 seconds ago as lost and lets it be asked for again, so the
    # limit here must have passed before then. Anything else stops the application at startup.
    PREPARATION_TIMEOUT_SECONDS: float = Field(default=180, allow_inf_nan=False)
    # Items researched per preparation; a request naming more gets a note.
    PREPARATION_MAX_ITEMS: int = Field(default=10, ge=1)
    # The micropurchase threshold, in dollars: the most one unit may cost in a price taken from
    # a mandatory source (a larger one is not kept). The workflow app has a threshold of its own.
    # An amount a price can be: from a cent to the most the estimate takes for one unit,
    # in dollars and cents and no finer.
    MICROPURCHASE_THRESHOLD: float = Field(default=10_000, ge=0.01, le=MAX_UNIT_PRICE, allow_inf_nan=False)

    # File paths
    TEMPLATES_DIR: str = "/app/templates"
    UPLOAD_DIR: str = "/app/uploads"
    OUTPUT_DIR: str = "/app/output"

    @field_validator("MICROPURCHASE_THRESHOLD")
    @classmethod
    def _in_dollars_and_cents(cls, value: float) -> float:
        # A price is held against the threshold to the cent: a part of a cent in it is a mistake.
        if round(value, 2) != value:
            raise ValueError("must be an amount in dollars and cents, with no more than two decimals")
        return value

    @field_validator("PREPARATION_TIMEOUT_SECONDS")
    @classmethod
    def _a_limit_a_run_can_work_in(cls, value: float) -> float:
        if not MIN_PREPARATION_TIMEOUT_SECONDS <= value <= MAX_PREPARATION_TIMEOUT_SECONDS:
            raise ValueError(
                f"must be a number of seconds from {MIN_PREPARATION_TIMEOUT_SECONDS} to "
                f"{MAX_PREPARATION_TIMEOUT_SECONDS}: a shorter run can do nothing, and the workflow app takes a "
                "preparation as lost after 600 seconds")
        return value

    @field_validator("SAM_API_KEY_EXPIRES", mode="before")
    @classmethod
    def _a_day(cls, value: object) -> object:
        # Read here, strictly: left to itself a number would be taken as a count of seconds, and
        # a key would be said to have expired long ago. Nothing set, or blank, is no date.
        if value is None or isinstance(value, date):
            return value
        text = value.strip() if isinstance(value, str) else None
        if text == "":
            return None
        try:
            if text is None or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
                raise ValueError
            return date.fromisoformat(text)
        except ValueError:
            raise ValueError("must be a date written as YYYY-MM-DD, for example 2027-03-31, "
                             "or be left unset") from None

    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()
