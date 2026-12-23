from time import time
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from app.core.auth import (
    Admin,
    CurrentUser,
    Session,
    issue_token,
    passwords,
    unauthorized,
    verify_token,
)
from app.core.config import Settings
from app.core.responses import Result
from app.models import User
from app.schemas import (
    AccessUpdate,
    LoginInput,
    LoginView,
    Page,
    Profile,
    Registration,
    UserView,
)

router = APIRouter(tags=["用户与权限"])
REFRESH_COOKIE = "byu_refresh"
REFRESH_PATH = "/api/user/refresh"


def browser_request(request: Request) -> None:
    # The same-origin UI can set this header. A cross-origin form cannot.
    if request.headers.get("X-BYU-Session") != "1":
        raise HTTPException(403, "请从工作台登录")


def set_refresh_cookie(request: Request, response: Response, user: User | None) -> None:
    settings = request.app.state.settings
    response.set_cookie(
        REFRESH_COOKIE,
        issue_token(user, settings, refresh=True) if user else "",
        path=REFRESH_PATH,
        max_age=settings.remember_days * 86400 if user else 0,
        httponly=True,
        secure=settings.cookie_secure or request.url.scheme == "https",
        samesite="strict",
    )


def login_result(
    user: User, settings: Settings, deadline: int | None = None
) -> Result[LoginView]:
    now = int(time())
    expiry = now + settings.jwt_ttl_minutes * 60
    if deadline is not None:
        expiry = min(expiry, deadline)
    if expiry <= now:
        raise unauthorized()
    return Result(
        data=LoginView(
            access_token=issue_token(user, settings, expires_at=expiry),
            expires_in=expiry - now,
            user=UserView.model_validate(user),
        )
    )


@router.post("/user/register", status_code=201)
async def register(body: Registration, session: Session) -> Result[UserView]:
    user = User(
        user_account=body.user_account,
        user_name=body.user_account,
        password_hash=await run_in_threadpool(
            passwords.hash, body.user_password.get_secret_value()
        ),
    )
    session.add(user)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(409, "账号已注册") from exc
    return Result(data=UserView.model_validate(user))


@router.post("/user/login")
async def login(
    body: LoginInput, session: Session, request: Request, response: Response
) -> Result[LoginView]:
    if body.remember_me:
        browser_request(request)
    user = await session.scalar(
        select(User).where(User.user_account == body.user_account)
    )
    password = body.user_password.get_secret_value()
    if user is None:
        # Keep the expensive password work on both paths.
        await run_in_threadpool(passwords.hash, password)
    elif await run_in_threadpool(passwords.verify, password, user.password_hash):
        if user.is_active:
            settings = request.app.state.settings
            response.headers["Cache-Control"] = "no-store"
            if body.remember_me or request.headers.get("X-BYU-Session") == "1":
                set_refresh_cookie(
                    request, response, user if body.remember_me else None
                )
            return login_result(user, settings)
    raise HTTPException(401, "账号或密码错误，或账号已停用")


@router.post("/user/refresh")
async def refresh(
    request: Request, response: Response, session: Session
) -> Result[LoginView]:
    browser_request(request)
    token = request.cookies.get(REFRESH_COOKIE)
    if not token:
        raise unauthorized()
    settings = request.app.state.settings
    user, expiry = await verify_token(token, settings, session, refresh=True)
    response.headers["Cache-Control"] = "no-store"
    # The login deadline remains fixed even when a tab keeps renewing its access.
    return login_result(user, settings, expiry)


@router.get("/user/me")
async def me(user: CurrentUser) -> Result[UserView]:
    return Result(data=UserView.model_validate(user))


@router.patch("/user/profile")
async def profile(
    body: Profile, user: CurrentUser, session: Session
) -> Result[UserView]:
    user.user_name = body.user_name
    await session.commit()
    return Result(data=UserView.model_validate(user))


@router.post("/user/logout")
async def logout(
    user: CurrentUser, session: Session, request: Request, response: Response
) -> Result[bool]:
    """退出此账号的所有登录会话。"""
    await session.execute(
        update(User)
        .where(User.id == user.id)
        .values(token_version=User.token_version + 1)
    )
    await session.commit()
    set_refresh_cookie(request, response, None)
    return Result(data=True)


@router.get("/admin/users")
async def list_users(
    admin: Admin,
    session: Session,
    page: Annotated[int, Query(ge=1, le=1000000)] = 1,
    size: Annotated[int, Query(ge=1, le=50)] = 20,
) -> Result[Page[UserView]]:
    total = await session.scalar(select(func.count(User.id)))
    users = await session.scalars(
        select(User).order_by(User.id.desc()).offset((page - 1) * size).limit(size)
    )
    return Result(data=Page[UserView](total=total, items=list(users)))


@router.patch("/admin/users/{user_id}")
async def set_access(
    user_id: int, body: AccessUpdate, admin: Admin, session: Session
) -> Result[UserView]:
    if admin.id == user_id:
        raise HTTPException(403, "不能修改自己的权限")
    target = await session.get(User, user_id, with_for_update=True)
    if not target:
        raise HTTPException(404, "用户不存在")
    if (target.user_role, target.is_active) != (body.user_role, body.is_active):
        target.user_role, target.is_active = body.user_role, body.is_active
        target.token_version += 1
        await session.commit()
    return Result(data=UserView.model_validate(target))
