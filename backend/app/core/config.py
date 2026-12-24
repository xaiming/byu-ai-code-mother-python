from pathlib import Path
from secrets import token_urlsafe
from typing import Literal

from pydantic import AnyHttpUrl, Field, RedisDsn, SecretStr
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
    remember_days: int = Field(default=7, ge=1, le=30)
    cookie_secure: bool = False
    code_root: Path = ROOT / "data" / "code"
    deepseek_api_key: SecretStr | None = None
    deepseek_base_url: AnyHttpUrl = Field(default="https://api.deepseek.com")
    deepseek_model: str = Field(default="deepseek-flash", min_length=1, max_length=128)
    chat_timeout_seconds: int = Field(default=120, ge=1, le=600)
    chat_max_tokens: int = Field(default=4096, ge=1, le=16384)
    chat_memory_turns: int = Field(default=10, ge=1, le=50)
    chat_memory_ttl: int = Field(default=604800, ge=60)
    codegen_timeout_seconds: int = Field(default=300, ge=1, le=900)
    codegen_max_tokens: int = Field(default=16000, ge=1, lt=20000)
    workflow_max_retries: int = Field(default=3, ge=0, le=6)
    workflow_timeout_seconds: int = Field(default=600, ge=1, le=1800)
    workflow_max_model_calls: int = Field(default=48, ge=1, le=150)
    workflow_enhance: bool = True
    workflow_redis_url: RedisDsn = Field(
        default="redis://127.0.0.1:16380/0", repr=False
    )
    vue_npm_registry: AnyHttpUrl = AnyHttpUrl("https://registry.npmjs.org")
    vue_install_timeout: int = Field(default=180, ge=1, le=600)
    vue_build_timeout: int = Field(default=90, ge=1, le=300)
    image_branch_timeout_seconds: float = Field(default=20, ge=0.1, le=120)
    image_max_concurrency: int = Field(default=4, ge=1, le=8)
    workflow_workers: int = Field(default=3, ge=0, le=16)

    @property
    def chat_configured(self) -> bool:
        return bool(
            self.deepseek_api_key and self.deepseek_api_key.get_secret_value().strip()
        )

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
