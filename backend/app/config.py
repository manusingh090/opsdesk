from functools import lru_cache
from typing import Literal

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
    # Where people reach OpsDesk in a browser (links in emails, e.g. the satisfaction survey).
    public_base_url: str = "http://localhost:8080"

    # Demo-only helpers: the demo-account list on the login page and the Inbox test-email sender.
    # Off unless switched on, so a deployed instance never exposes them by accident.
    demo_mode: bool = False
    demo_password: str = Field(min_length=6)
    seed_on_start: bool = True
    # Resolved history tickets for the Insights / export / pilot demo (0 = only the six demo tickets).
    seed_history_tickets: int = Field(0, ge=0, le=500_000)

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

    # Outbound email: staff replies on email tickets are emailed to the agency.
    # off = nothing is sent (replies are marked "not emailed"); redirect = every email goes to
    # mail_redirect_to instead of the real recipient (for testing); live = real recipients.
    mail_send_mode: Literal["off", "redirect", "live"] = "off"
    mail_redirect_to: str = ""
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_ssl: bool = True  # False: plain connection upgraded with STARTTLS (never unencrypted)
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""  # defaults to smtp_user
    smtp_from_name: str = "TBO Ops Desk"
    outbox_poll_seconds: int = Field(10, ge=2)

    # LLM features (OpenRouter, OpenAI-compatible API). Empty key or model = off; the
    # classifier and rules then work exactly as before.
    llm_api_key: str = ""
    llm_base_url: str = "https://openrouter.ai/api/v1"
    llm_model: str = ""
    llm_embed_model: str = "openai/text-embedding-3-small"
    llm_timeout_seconds: float = Field(12.0, gt=0, le=60)
    # Cap on a thinking model's reasoning (OpenRouter "reasoning.effort"). Empty for models
    # without thinking: OpenRouter would refuse them because the parameter is required.
    llm_reasoning_effort: Literal["", "minimal", "low", "medium", "high"] = "low"
    # Calls stop for the rest of the UTC day once this much has been spent (USD, from usage.cost).
    llm_daily_budget_usd: float = Field(2.0, ge=0)
    # Calls stop for the day after this many reach the provider (0 = no limit). Free models
    # report no cost, so the budget never stops them; the provider's own daily cap would.
    llm_daily_call_limit: int = Field(500, ge=0)

    # Cost meter (Pilot page): Zendesk list price per staff seat per month, and OpsDesk's
    # monthly infrastructure estimate. LLM spend comes from the llm_calls log.
    cost_zendesk_seat_usd: float = Field(215.0, ge=0)
    cost_infra_monthly_usd: float = Field(150.0, ge=0)
    # Archiving: closed cases older than this move to the archive directory (object storage in production).
    archive_after_days: int = Field(365, ge=30)
    archive_dir: str = "/srv/archive"

    @property
    def support_addresses(self) -> list[str]:
        return [a.strip() for a in self.imap_own_addresses.split(",") if a.strip()]

    @property
    def imap_enabled(self) -> bool:
        return bool(self.imap_host and self.imap_user and self.imap_password)

    @property
    def mail_from(self) -> str:
        return (self.smtp_from or self.smtp_user).strip()

    @property
    def mail_send_problem(self) -> str | None:
        """Why emails can't be sent right now, or None when sending is set up."""
        if self.mail_send_mode == "off":
            return "email sending is off"
        if not (self.smtp_host and self.smtp_user and self.smtp_password and self.mail_from):
            return "SMTP is not set up"
        if self.mail_send_mode == "redirect" and "@" not in self.mail_redirect_to:
            return "redirect mode needs OPSDESK_MAIL_REDIRECT_TO"
        return None

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_api_key and self.llm_model)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
