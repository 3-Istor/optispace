from functools import lru_cache
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    db_enabled: bool = True
    db_type: str = "sqlite"
    sqlite_path: str = "./app.db"
    db_host: str = "db"
    db_port: int = 5432
    db_name: str = "app_db"
    db_user: str = "postgres"
    db_password: str = "postgres"

    oidc_issuer: str = ""
    fm_group: str = "facility-managers"
    # Groups of the platform team: no company, no business data. Read as JSON from STAFF_GROUPS.
    staff_groups: list[str] = ["project-admins", "project-members"]
    # Local dev only, JSON claims {"sub", "email", "name", "groups", "organization"}: skips token checks. Ignored when oidc_issuer is set.
    dev_fake_user: str = ""
    device_api_key: str = ""
    # Fernet key from Vault; encrypts queued Wi-Fi credentials. Never derived from the telemetry key.
    device_command_key: SecretStr = SecretStr("")
    # Fernet key from Vault, distinct from DEVICE_COMMAND_KEY; encrypts calendar_url. Empty = no new link (503).
    calendar_key: SecretStr = SecretStr("")
    # Off by default so prod refuses simulator data; dev, tests and staging turn it on.
    allow_simulated_telemetry: bool = False
    # Staging demo only: 1-min booking grid, starts up to 5 min in the past, absence delay fixed at 30 s.
    demo_timing: bool = False
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = "mailto:support@3istor.com"

    # Set by the platform with `ai: enabled: true` (values-backend.yaml) once the app has AI access in the CMP.
    cnp_ai_gateway_url: str = ""
    cnp_ai_token_url: str = ""
    cnp_ai_client_id: str = ""
    cnp_ai_client_secret: SecretStr = SecretStr("")
    # Local dev only (`make ai-key`): the platform refuses a provider key in the app's namespace.
    # Neither set = AI helpers answer 503 AI_UNAVAILABLE.
    anthropic_api_key: SecretStr = SecretStr("")
    claude_search_model: str = "claude-haiku-5-5"
    claude_vision_model: str = "claude-sonnet-5-5"
    claude_assistant_model: str = "claude-haiku-5-5"

    model_config = SettingsConfigDict(env_file=("../.env", ".env"), env_file_encoding="utf-8")

    @property
    def database_url(self) -> str | None:
        if not self.db_enabled:
            return None

        if self.db_type == "sqlite":
            return f"sqlite:///{self.sqlite_path}"

        if self.db_type == "postgres":
            return (
                f"postgresql+psycopg://{self.db_user}:{self.db_password}"
                f"@{self.db_host}:{self.db_port}/{self.db_name}"
            )

        raise ValueError(f"Unsupported DB_TYPE: {self.db_type}")


@lru_cache
def get_settings() -> Settings:
    return Settings()
