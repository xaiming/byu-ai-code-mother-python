from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# 固定读取 backend/.env，避免从 IDE 和命令行启动时加载不同文件。
BACKEND_DIR = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8-sig",
        str_strip_whitespace=True,
        extra="ignore",
    )

    app_name: str = Field(default="Yu AI Code Mother Python", min_length=1)
    app_env: Literal["development", "test", "production"] = "development"
    app_debug: bool = False
