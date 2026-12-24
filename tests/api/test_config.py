from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_env_file_and_priority(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("JWT_SECRET", raising=False)
    monkeypatch.setenv("JWT_TTL_MINUTES", "30")
    Path(".env").write_text("JWT_SECRET=test-only\nJWT_TTL_MINUTES=15\n")

    settings = Settings()
    assert settings.jwt_ttl_minutes == 30
    assert settings.jwt_secret is not None
    assert settings.jwt_secret.get_secret_value() == "test-only"
    assert "test-only" not in repr(settings)


def test_invalid_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QWEN_TIMEOUT_SECONDS", "0")
    with pytest.raises(ValidationError, match="qwen_timeout_seconds"):
        Settings()
