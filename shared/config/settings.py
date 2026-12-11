import re
from typing import Literal, Self

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from shared.config.database import postgres_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="NEXUS_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
        hide_input_in_errors=True,
    )

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    cors_allowed_origins: tuple[str, ...] = ()
    database_mode: Literal["standalone", "postgresql"] = "standalone"
    database_url: SecretStr | None = None
    db_connect_timeout_seconds: int = Field(default=3, ge=2, le=30)
    db_readiness_timeout_seconds: float = Field(default=2, gt=0, le=30)
    db_pool_size: int = Field(default=3, ge=1, le=16)
    db_pool_timeout_seconds: float = Field(default=3, gt=0, le=30)
    auth_enabled: bool = False
    auth_signing_key: SecretStr | None = None
    auth_issuer: str = Field(default="urn:agent-nexus:gateway", min_length=1, max_length=160)
    auth_audience: str = Field(default="urn:agent-nexus:api", min_length=1, max_length=160)
    auth_access_seconds: int = Field(default=300, ge=30, le=900)
    auth_session_seconds: int = Field(default=604800, ge=900, le=2592000)
    auth_cookie_secure: bool = True
    auth_dev_invitations: bool = False

    @model_validator(mode="after")
    def validate_database_mode(self) -> Self:
        if self.database_mode == "postgresql":
            if self.database_url is None:
                raise ValueError("PostgreSQL mode requires NEXUS_DATABASE_URL.")
            postgres_url(
                self.database_url.get_secret_value(), username="nexus_app", driver="asyncpg"
            )
        return self

    @model_validator(mode="after")
    def validate_authentication(self) -> Self:
        if not self.auth_enabled:
            return self
        if self.database_mode != "postgresql":
            raise ValueError("Authentication requires PostgreSQL mode.")
        if self.auth_signing_key is None or not re.fullmatch(
            r"[0-9a-fA-F]{64}", self.auth_signing_key.get_secret_value()
        ):
            raise ValueError("Authentication requires a 32-byte hex signing key.")
        if not self.cors_allowed_origins:
            raise ValueError("Authentication requires an explicit trusted browser origin.")
        for origin in self.cors_allowed_origins:
            url = AnyHttpUrl(origin)
            loopback = url.host in {"localhost", "127.0.0.1", "[::1]"}
            if self.auth_cookie_secure and url.scheme != "https":
                raise ValueError("Secure cookies require HTTPS browser origins.")
            if (not self.auth_cookie_secure or self.auth_dev_invitations) and not loopback:
                raise ValueError("Local authentication exceptions require loopback origins.")
        return self

    @field_validator("cors_allowed_origins")
    @classmethod
    def validate_origins(cls, origins: tuple[str, ...]) -> tuple[str, ...]:
        for origin in origins:
            try:
                url = AnyHttpUrl(origin)
            except ValueError:
                raise ValueError("CORS origins must be exact HTTP(S) origins") from None
            if (
                url.username is not None
                or url.password is not None
                or url.path != "/"
                or url.query is not None
                or url.fragment is not None
                or str(url).removesuffix("/") != origin
            ):
                raise ValueError("CORS origins must be exact HTTP(S) origins")
        return origins

    @classmethod
    def load(cls) -> Self:
        try:
            return cls()
        except ValueError:
            raise RuntimeError(
                "Invalid gateway settings. Check the NEXUS_ configuration."
            ) from None
