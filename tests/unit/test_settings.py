from pathlib import Path

import pytest
from pydantic import ValidationError
from pydantic_settings import SettingsError

from shared.config.settings import Settings


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("NEXUS_LOG_LEVEL", raising=False)
    monkeypatch.delenv("NEXUS_CORS_ALLOWED_ORIGINS", raising=False)
    monkeypatch.delenv("NEXUS_AUTH_ENABLED", raising=False)
    for key in (
        "DATABASE_MODE",
        "DATABASE_URL",
        "DB_CONNECT_TIMEOUT_SECONDS",
        "DB_READINESS_TIMEOUT_SECONDS",
        "DB_POOL_SIZE",
        "DB_POOL_TIMEOUT_SECONDS",
    ):
        monkeypatch.delenv(f"NEXUS_{key}", raising=False)


def test_safe_defaults() -> None:
    settings = Settings()
    assert settings.log_level == "INFO"
    assert settings.cors_allowed_origins == ()


def test_dotenv_and_environment_precedence(monkeypatch: pytest.MonkeyPatch) -> None:
    Path(".env").write_text(
        "NEXUS_LOG_LEVEL=WARNING\n"
        'NEXUS_CORS_ALLOWED_ORIGINS=["http://localhost:3000","https://portal.example"]\n'
        "UNRELATED_SETTING=ignored\n",
        encoding="utf-8",
    )
    assert Settings().log_level == "WARNING"
    monkeypatch.setenv("NEXUS_LOG_LEVEL", "ERROR")
    settings = Settings()
    assert settings.log_level == "ERROR"
    assert settings.cors_allowed_origins == ("http://localhost:3000", "https://portal.example")


@pytest.mark.parametrize(
    "origin",
    [
        "*",
        "null",
        "ftp://localhost",
        "http://localhost:3000/",
        "https://portal.example/path",
        "https://portal.example?private",
        "https://portal.example#private",
        "https://user:private@portal.example",
    ],
)
def test_invalid_cors_origin_is_rejected(origin: str) -> None:
    with pytest.raises(ValidationError, match="CORS origins must be exact HTTP"):
        Settings(cors_allowed_origins=(origin,))


def test_malformed_origin_list_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NEXUS_CORS_ALLOWED_ORIGINS", "http://localhost:3000")
    with pytest.raises(SettingsError):
        Settings()
    with pytest.raises(RuntimeError, match="Invalid gateway settings") as error:
        Settings.load()
    assert error.value.__suppress_context__


def test_invalid_log_level_hides_the_input(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NEXUS_LOG_LEVEL", "sensitive-input")
    with pytest.raises(ValidationError) as error:
        Settings()
    assert "sensitive-input" not in str(error.value)
