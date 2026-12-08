"""Every setting, read from the environment (.env in development).

An integration runs for real when its credentials are present and its mode is "auto" or "real". With no
credentials, or with mode "fake", it records what it would have done and returns realistic data, so the
whole product runs and is tested without any external account.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    environment: str = "development"
    database_url: str = "sqlite:///./opspilot.db"
    redis_url: str = "redis://localhost:6379/0"
    qdrant_url: str = ""  # empty: an in-process Qdrant (tests, a laptop without docker)
    storage_dir: str = "./storage"
    public_url: str = "http://localhost:8000"  # where Twilio reaches us (an ngrok address in development)
    web_url: str = "http://localhost:3000"

    # Our own secrets. Development defaults; set real ones anywhere else.
    jwt_secret: str = "dev-only-change-me-before-any-real-use"
    jwt_minutes: int = 720
    service_key: str = "dev-service-key"  # n8n and other machines send it as X-Service-Key
    stream_secret: str = "dev-stream-secret"
    seed_password: str = "opspilot-demo"  # the password of every seeded demo user

    # Run background work inside the request (tests, or no worker running).
    tasks_eager: bool = False

    # LLM
    llm_mode: str = "auto"  # auto | real | fake
    openai_api_key: str = ""
    text_model: str = "gpt-6-luna"
    embedding_model: str = "text-embedding-3-small"
    groq_api_key: str = ""  # used only when OpenAI fails
    groq_model: str = "llama-3.3-70b-versatile"
    cost_text_in: float = 0.10  # dollars per million tokens
    cost_text_out: float = 0.50

    # Voice: GPT-Live speaks and listens, GPT-6 Luna behind it calls our tools.
    voice_mode: str = "auto"
    live_model: str = "gpt-live-1"
    live_backend_model: str = "gpt-6-luna"
    live_url: str = "wss://api.openai.com/v1/live/sessions"
    live_voice: str = "marin"
    cost_live_per_minute: float = 0.05
    cost_call_out_per_minute: float = 0.014
    cost_stream_per_minute: float = 0.0044
    call_max_seconds: int = 420

    # Twilio
    twilio_mode: str = "auto"
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_from_number: str = ""
    twilio_api_key_sid: str = ""  # browser calls: signs the short-lived token the dashboard uses
    twilio_api_key_secret: str = ""
    twilio_twiml_app_sid: str = ""  # the Twilio app whose voice address is PUBLIC_URL/api/voice/browser-twiml
    voice_test_number: str = ""  # the only number an outbound call may ring

    # Google (Gmail, Calendar, Sheets) through one OAuth refresh token
    google_mode: str = "auto"
    google_client_id: str = ""
    google_client_secret: str = ""
    google_refresh_token: str = ""
    google_calendar_id: str = "primary"
    google_sender: str = "OpsPilot <opspilot@example.com>"
    # Development: every outgoing email goes to this address instead of the real recipient.
    email_test_to: str = ""
    gmail_read: bool = False  # read replies from the inbox; needs the gmail.readonly scope on the refresh token

    # HubSpot
    hubspot_mode: str = "auto"
    hubspot_token: str = ""

    # Business defaults
    timezone: str = "Asia/Karachi"
    company_name: str = "Opperate"
    work_start_hour: int = 9
    work_end_hour: int = 18
    quiet_start_hour: int = 20  # no outreach from 20:00 to 08:00 in the lead's timezone
    quiet_end_hour: int = 8
    outreach_max_per_week: int = 3
    supported_currencies: str = "USD,EUR,GBP,PKR,AED"

    def real(self, name: str) -> bool:
        """Whether the named integration runs for real."""
        mode = getattr(self, f"{name}_mode")
        if mode == "fake":
            return False
        have = {
            "llm": bool(self.openai_api_key),
            "voice": bool(self.openai_api_key and self.twilio_account_sid),
            "twilio": bool(self.twilio_account_sid and self.twilio_auth_token and self.twilio_from_number),
            "google": bool(self.google_client_id and self.google_client_secret and self.google_refresh_token),
            "hubspot": bool(self.hubspot_token),
        }[name]
        if mode == "real" and not have:
            raise RuntimeError(f"{name}_mode is real but its credentials are missing")
        return have

    @property
    def currencies(self) -> set[str]:
        return {c.strip().upper() for c in self.supported_currencies.split(",") if c.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
