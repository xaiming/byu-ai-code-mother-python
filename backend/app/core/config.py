from pathlib import Path
from secrets import token_urlsafe
from typing import Literal

from pydantic import Field, RedisDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    mysql_host: str = "127.0.0.1"
    mysql_port: int = Field(default=13306, ge=1, le=65535)
    mysql_user: str = "byu"
    mysql_password: SecretStr = SecretStr("byu_local_dev")
    mysql_database: str = "byu_code_mother"
    redis_url: RedisDsn = Field(default="redis://127.0.0.1:16379/0", repr=False)
    probe_timeout: float = Field(default=3, gt=0, le=30)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    jwt_secret: SecretStr = Field(
        default_factory=lambda: SecretStr(token_urlsafe(48)), min_length=32
    )
    jwt_ttl_minutes: int = Field(default=60, ge=1, le=1440)
    code_root: Path = ROOT / "data" / "code"

    @property
    def workspace_root(self) -> Path:
        return ROOT / self.code_root

    @property
    def database_url(self) -> URL:
        return URL.create(
            "mysql+asyncmy",
            username=self.mysql_user,
            password=self.mysql_password.get_secret_value(),
            host=self.mysql_host,
            port=self.mysql_port,
            database=self.mysql_database,
            query={"charset": "utf8mb4"},
        )
