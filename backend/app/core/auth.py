from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import get_session
from app.models import User

Session = Annotated[AsyncSession, Depends(get_session)]
bearer = HTTPBearer(auto_error=False)
passwords = PasswordHash.recommended()
ISSUER = "byu-code-mother"
REFRESH_AUDIENCE = "byu-browser-refresh"


def issue_token(
    user: User,
    settings: Settings,
    *,
    refresh: bool = False,
    expires_at: int | None = None,
) -> str:
    now = datetime.now(UTC)
    lifetime = (
        timedelta(days=settings.remember_days)
        if refresh
        else timedelta(minutes=settings.jwt_ttl_minutes)
    )
    expiry = int((now + lifetime).timestamp())
    return jwt.encode(
        {
            "iss": ISSUER,
            "sub": str(user.id),
            "ver": user.token_version,
            "iat": now,
            "exp": min(expiry, expires_at) if expires_at is not None else expiry,
            **({"aud": REFRESH_AUDIENCE} if refresh else {}),
        },
        settings.jwt_secret.get_secret_value(),
        algorithm="HS256",
    )


def unauthorized() -> HTTPException:
    return HTTPException(401, "请重新登录", headers={"WWW-Authenticate": "Bearer"})


async def current_user(
    request: Request,
    session: Session,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User:
    if credentials is None:
        raise unauthorized()
    user, _ = await verify_token(
        credentials.credentials, request.app.state.settings, session
    )
    return user


async def verify_token(
    token: str, settings: Settings, session: AsyncSession, *, refresh: bool = False
) -> tuple[User, int]:
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            issuer=ISSUER,
            audience=REFRESH_AUDIENCE if refresh else None,
            options={"require": ["sub", "exp", "iat", "ver"]},
        )
        user_id = int(claims["sub"])
    except (jwt.InvalidTokenError, ValueError, TypeError) as exc:
        raise unauthorized() from exc
    user = await session.get(User, user_id)
    if not user or not user.is_active or user.token_version != claims["ver"]:
        raise unauthorized()
    return user, int(claims["exp"])


CurrentUser = Annotated[User, Depends(current_user)]


async def require_admin(user: CurrentUser) -> User:
    if user.user_role != "admin":
        raise HTTPException(403, "需要管理员权限")
    return user


Admin = Annotated[User, Depends(require_admin)]
