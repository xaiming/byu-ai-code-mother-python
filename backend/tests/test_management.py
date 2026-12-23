import os
from time import time
from uuid import uuid4

import jwt
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.auth import ISSUER, passwords
from app.core.config import Settings
from app.core.database import Base
from app.main import create_app
from app.models import Application, User
from app.promote import promote
from app.services.workspaces import code_directory

pytestmark = pytest.mark.anyio
PASSWORD = "test-password-123"
MYSQL = pytest.param(
    "mysql",
    marks=[
        pytest.mark.integration,
        pytest.mark.skipif(os.getenv("RUN_INTEGRATION") != "1", reason="needs MySQL"),
    ],
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def app(tmp_path, request):
    app = create_app(Settings(code_root=tmp_path / "code"))
    async with app.router.lifespan_context(app):
        if getattr(request, "param", None) == "mysql":
            # Each request commits a savepoint. Roll back the outer test transaction.
            async with app.state.engine.connect() as conn:
                transaction = await conn.begin()
                app.state.sessions = async_sessionmaker(
                    conn,
                    expire_on_commit=False,
                    join_transaction_mode="create_savepoint",
                )
                try:
                    yield app
                finally:
                    await transaction.rollback()
        else:
            engine = create_async_engine("sqlite+aiosqlite://")
            try:
                async with engine.begin() as conn:
                    await conn.run_sync(Base.metadata.create_all)
                app.state.sessions = async_sessionmaker(engine, expire_on_commit=False)
                yield app
            finally:
                await engine.dispose()


@pytest.fixture
async def client(app):
    async with AsyncClient(
        transport=ASGITransport(app), base_url="http://test/api/"
    ) as c:
        yield c


def credentials(account):
    return {"userAccount": account, "userPassword": PASSWORD}


async def signup(client, account):
    body = credentials(account)
    registered = await client.post(
        "user/register", json={**body, "checkPassword": PASSWORD}
    )
    assert registered.status_code == 201, registered.text
    assert "password" not in registered.text.lower()
    login = await client.post("user/login", json=body)
    assert login.status_code == 200, login.text
    assert login.json()["data"]["user"] == registered.json()["data"]
    token = login.json()["data"]["accessToken"]
    return registered.json()["data"]["id"], {"Authorization": f"Bearer {token}"}


@pytest.mark.parametrize(
    "extra",
    [
        {"userRole": "admin"},
        {"userAccount": "abc"},
        {"checkPassword": "other"},
        {"userPassword": "short", "checkPassword": "short"},
    ],
)
async def test_registration_validation(client, extra):
    body = {**credentials("alex"), "checkPassword": PASSWORD, **extra}
    response = await client.post("user/register", json=body)
    assert response.status_code == 422
    assert PASSWORD not in response.text


async def test_login_and_logout(client, app):
    uid, headers = await signup(client, "Alex")
    async with app.state.sessions() as db:
        user = await db.get(User, uid)
        assert user.password_hash.startswith("$argon2id$")
        assert passwords.verify(PASSWORD, user.password_hash)
    duplicate = {**credentials("alex"), "checkPassword": PASSWORD}
    assert (await client.post("user/register", json=duplicate)).status_code == 409
    wrong = {**credentials("alex"), "userPassword": "wrong-password"}
    assert (await client.post("user/login", json=wrong)).status_code == 401
    me = await client.get("user/me", headers=headers)
    assert me.json()["data"]["userAccount"] == "alex"
    assert me.json()["data"]["userRole"] == "user"
    profile = await client.patch(
        "user/profile", headers=headers, json={"userName": "阿明"}
    )
    assert profile.json()["data"]["userName"] == "阿明"
    assert (await client.post("user/logout", headers=headers)).status_code == 200
    assert (await client.get("user/me", headers=headers)).status_code == 401
    assert (await client.get("apps", headers=headers)).status_code == 401


async def test_jwt_verification(app, client):
    uid, _ = await signup(client, "testuser")
    secret = app.state.settings.jwt_secret.get_secret_value()
    claims = {"sub": str(uid), "iat": time() - 60, "iss": ISSUER, "ver": 0}
    for token in [
        "malformed",
        jwt.encode({**claims, "exp": time() - 10}, secret),
        jwt.encode({**claims, "exp": time() + 60}, "x" * 48),
        jwt.encode(claims, secret),
    ]:
        result = await client.get("apps", headers={"Authorization": f"Bearer {token}"})
        assert result.status_code == 401
        assert result.headers["www-authenticate"] == "Bearer"
    assert (await client.get("apps")).status_code == 401


@pytest.mark.parametrize("app", ["sqlite", MYSQL], indirect=True)
async def test_owner_crud_and_isolation(app, client):
    uid, alice = await signup(client, "alice_" + uuid4().hex)
    _, bob = await signup(client, "bob_" + uuid4().hex)
    body = {"initPrompt": "我的个人博客", "codeGenType": "vue_project"}
    spoof = await client.post("apps", headers=bob, json={**body, "userId": uid})
    assert spoof.status_code == 422
    created = await client.post("apps", headers=alice, json=body)
    assert created.status_code == 201, created.text
    data = created.json()["data"]
    assert data["userId"] == uid and data["appName"] == body["initPrompt"]
    assert data["codeGenType"] == "vue_project"
    app_id = data["id"]
    path = f"apps/{app_id}"
    directory = app.state.settings.workspace_root / str(uid) / str(app_id)
    assert directory.is_dir()
    (directory / "index.html").write_text("hello")
    assert (await client.get(path, headers=alice)).json()["data"] == data
    assert (await client.get("apps", headers=bob)).json()["data"]["total"] == 0
    assert (await client.get(path, headers=bob)).status_code == 404
    assert (
        await client.patch(path, headers=bob, json={"appName": "oops"})
    ).status_code == 404
    assert (await client.delete(path, headers=bob)).status_code == 404
    assert (await client.get(path, headers=alice)).json()["data"] == data
    rename = await client.patch(path, headers=alice, json={"appName": "  ../项目%  "})
    assert rename.json()["data"]["appName"] == "../项目%"
    assert directory.is_dir()
    await client.post("apps", headers=alice, json={"initPrompt": "another"})
    result = await client.get("apps?size=1&page=2", headers=alice)
    assert result.json()["data"]["total"] == 2
    assert result.json()["data"]["items"][0]["id"] == app_id
    filtered = await client.get("apps", headers=alice, params={"q": "%"})
    assert filtered.json()["data"]["total"] == 1
    assert (await client.delete(path, headers=alice)).status_code == 200
    assert not directory.exists()
    archive = directory.with_name(f".deleted-{app_id}")
    assert (archive / "index.html").read_text() == "hello"
    assert (await client.get(path, headers=alice)).status_code == 404
    assert (await client.delete(path, headers=alice)).status_code == 404
    assert (await client.get("apps", headers=alice)).json()["data"]["total"] == 1


async def test_admin_and_account_revocation(app, client):
    aid, admin = await signup(client, "admin_user")
    uid, regular = await signup(client, "regular")
    assert (await client.get("admin/users", headers=regular)).status_code == 403
    body = {"userRole": "admin", "isActive": True}
    path = f"admin/users/{uid}"
    assert (await client.patch(path, headers=regular, json=body)).status_code == 403
    async with app.state.sessions.begin() as db:
        await promote(db, "admin_user")
    assert (await client.get("admin/users", headers=admin)).status_code == 401
    refreshed = await client.post("user/login", json=credentials("admin_user"))
    admin = {"Authorization": "Bearer " + refreshed.json()["data"]["accessToken"]}
    assert (await client.get("admin/users", headers=admin)).json()["data"]["total"] == 2
    mine = await client.post("apps", headers=regular, json={"initPrompt": "private"})
    app_id = mine.json()["data"]["id"]
    assert (await client.get(f"apps/{app_id}", headers=admin)).status_code == 404
    disabled = {"userRole": "user", "isActive": False}
    assert (
        await client.patch(f"admin/users/{aid}", headers=admin, json=disabled)
    ).status_code == 403
    assert (await client.patch(path, headers=admin, json=disabled)).status_code == 200
    assert (await client.get("apps", headers=regular)).status_code == 401
    assert (
        await client.post("user/login", json=credentials("regular"))
    ).status_code == 401
    assert (await client.patch(path, headers=admin, json=body)).status_code == 200
    assert (await client.get("apps", headers=regular)).status_code == 401
    login = await client.post("user/login", json=credentials("regular"))
    assert login.json()["data"]["user"]["userRole"] == "admin"


async def test_directory_conflict_rolls_back(app, client):
    uid, headers = await signup(client, "tester")
    directory = app.state.settings.workspace_root / str(uid) / "1"
    directory.mkdir(parents=True)
    result = await client.post("apps", json={"initPrompt": "hello"}, headers=headers)
    assert result.status_code == 409
    async with app.state.sessions() as db:
        assert await db.scalar(select(Application)) is None
    assert directory.is_dir()


async def test_invalid_app_changes(client):
    _, headers = await signup(client, "sample01")
    for body in [
        {"initPrompt": " "},
        {"initPrompt": "site", "codeGenType": "invalid"},
        {"initPrompt": "site", "appName": "   "},
        {"initPrompt": "site", "codeDir": "../other"},
    ]:
        assert (
            await client.post("apps", headers=headers, json=body)
        ).status_code == 422
    response = await client.post("apps", headers=headers, json={"initPrompt": "site"})
    path = "apps/" + str(response.json()["data"]["id"])
    for body in [{"appName": "  "}, {"userId": 2, "appName": "new"}]:
        assert (await client.patch(path, headers=headers, json=body)).status_code == 422
    assert (await client.get(path, headers=headers)).json()["data"]["appName"] == "site"


async def test_archive_conflict_preserves_app(app, client):
    uid, headers = await signup(client, "sample02")
    result = await client.post("apps", headers=headers, json={"initPrompt": "site"})
    app_id = result.json()["data"]["id"]
    path = f"apps/{app_id}"
    owner = app.state.settings.workspace_root / str(uid)
    (owner / f".deleted-{app_id}").mkdir()
    assert (await client.delete(path, headers=headers)).status_code == 409
    assert (owner / str(app_id)).is_dir()
    assert (await client.get(path, headers=headers)).status_code == 200


async def test_commit_failure_restores_directory(app, client, monkeypatch):
    uid, headers = await signup(client, "tester")
    result = await client.post("apps", json={"initPrompt": "hello"}, headers=headers)
    app_id = result.json()["data"]["id"]
    directory = app.state.settings.workspace_root / str(uid) / str(app_id)

    async def fail(self):
        raise RuntimeError("commit failed")

    monkeypatch.setattr(AsyncSession, "commit", fail)
    with pytest.raises(RuntimeError, match="commit failed"):
        await client.delete(f"apps/{app_id}", headers=headers)
    assert directory.is_dir()
    assert (await client.get(f"apps/{app_id}", headers=headers)).status_code == 200
    with pytest.raises(RuntimeError, match="commit failed"):
        await client.post("apps", json={"initPrompt": "oops"}, headers=headers)
    assert list(directory.parent.iterdir()) == [directory]


def test_reject_linked_workspace(tmp_path, monkeypatch):
    # Windows junctions must be rejected even when the target is under code_root.
    app = Application(id=2, user_id=1)
    monkeypatch.setattr(type(tmp_path), "is_junction", lambda path: path.name == "1")
    with pytest.raises(OSError):
        code_directory(tmp_path, app)
