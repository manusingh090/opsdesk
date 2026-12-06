from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All runtime configuration. Secrets come from the environment / .env, never from code."""

    model_config = SettingsConfigDict(
        env_prefix="OPSDESK_", env_file=(".env", "../.env"), extra="ignore"
    )

    db_host: str = "localhost"
    db_port: int = 55432
    db_name: str = "opsdesk"
    # Owner/superuser: used only for schema setup and seeding.
    db_admin_user: str = "postgres"
    db_admin_password: str
    # Least-privilege role the API runs as; row-level security applies to it.
    db_app_user: str = Field("opsdesk_app", pattern=r"^[a-z_][a-z0-9_]{0,62}$")
    db_app_password: str

    jwt_secret: str = Field(min_length=32)
    jwt_ttl_minutes: int = 720

    demo_mode: bool = True
    demo_password: str = Field(min_length=6)
    seed_on_start: bool = True
    seed_bulk_tickets: int = 300
    seed_history_tickets: int = 50000

    sla_sweep_seconds: int = 30
    # Shared secret the mail provider sends with inbound emails; empty disables the webhook.
    inbound_secret: str = ""
    # IMAP support mailbox the poller reads complaint emails from; empty host disables the poller.
    imap_host: str = ""
    imap_port: int = 993
    imap_ssl: bool = True  # False: plain connection upgraded with STARTTLS (never unencrypted)
    imap_user: str = ""
    imap_password: str = ""
    imap_folder: str = "INBOX"
    imap_poll_seconds: int = Field(30, ge=5)
    # Other addresses of the support desk (comma-separated); mail from them is never turned into tickets.
    imap_own_addresses: str = ""
    cors_origins: str = "http://localhost:5173,http://localhost:8080"

    @property
    def support_addresses(self) -> list[str]:
        return [a.strip() for a in self.imap_own_addresses.split(",") if a.strip()]

    @property
    def imap_enabled(self) -> bool:
        return bool(self.imap_host and self.imap_user and self.imap_password)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
