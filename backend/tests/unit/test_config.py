from pathlib import Path

import pytest
from pydantic import ValidationError

from byu_ai_code_mother.core.config import Settings


def test_environment_overrides_dotenv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("APP_NAME=本地应用\nAPP_DEBUG=true\n", encoding="utf-8")
    monkeypatch.delenv("APP_NAME", raising=False)
    monkeypatch.delenv("APP_DEBUG", raising=False)
    settings = Settings(_env_file=env_file)
    assert settings.app_name == "本地应用"
    assert settings.app_debug is True

    monkeypatch.setenv("APP_NAME", "环境变量优先")
    assert Settings(_env_file=env_file).app_name == "环境变量优先"


def test_invalid_debug_flag_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_DEBUG", "sometimes")
    with pytest.raises(ValidationError, match="app_debug"):
        Settings()
