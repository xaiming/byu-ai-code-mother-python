from datetime import UTC, datetime

from sqlalchemy import JSON, BigInteger, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.mysql import MEDIUMTEXT
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

ID = BigInteger().with_variant(Integer, "sqlite")


def utc_now() -> datetime:
    # Match MySQL DATETIME(0) before returning newly created or updated rows.
    return datetime.now(UTC).replace(tzinfo=None, microsecond=0)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(ID, primary_key=True)
    user_account: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(String(256))
    user_name: Mapped[str] = mapped_column(String(64))
    user_role: Mapped[str] = mapped_column(String(16), default="user")
    is_active: Mapped[bool] = mapped_column(default=True)
    token_version: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)


class Application(Base):
    __tablename__ = "apps"
    __table_args__ = (
        Index("ix_apps_owner_active", "user_id", "deleted_at", "id"),
        Index("ix_apps_featured", "priority", "deleted_at", "id"),
    )

    id: Mapped[int] = mapped_column(ID, primary_key=True)
    user_id: Mapped[int] = mapped_column(ID, ForeignKey("users.id"))
    app_name: Mapped[str] = mapped_column(String(128))
    cover: Mapped[str | None] = mapped_column(String(2048))
    priority: Mapped[int] = mapped_column(default=0, server_default="0")
    init_prompt: Mapped[str] = mapped_column(Text)
    code_gen_type: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(default=utc_now, onupdate=utc_now)
    deleted_at: Mapped[datetime | None]


class ChatTurn(Base):
    """A completed user/assistant pair, ordered by its database ID."""

    __tablename__ = "chat_history"
    __table_args__ = (Index("ix_chat_app_owner_id", "app_id", "user_id", "id"),)

    id: Mapped[int] = mapped_column(ID, primary_key=True)
    app_id: Mapped[int] = mapped_column(ID, ForeignKey("apps.id"))
    user_id: Mapped[int] = mapped_column(ID, ForeignKey("users.id"))
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text().with_variant(MEDIUMTEXT(), "mysql"))
    model: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(default=utc_now)


class Generation(Base):
    """An immutable project snapshot. File contents live in the app workspace."""

    __tablename__ = "code_generations"
    __table_args__ = (Index("ix_generation_app_owner_id", "app_id", "user_id", "id"),)

    id: Mapped[int] = mapped_column(ID, primary_key=True)
    app_id: Mapped[int] = mapped_column(ID, ForeignKey("apps.id"))
    user_id: Mapped[int] = mapped_column(ID, ForeignKey("users.id"))
    code_gen_type: Mapped[str] = mapped_column(String(32))
    instruction: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(String(128))
    manifest: Mapped[dict[str, str]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
