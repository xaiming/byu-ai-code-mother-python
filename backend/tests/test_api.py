import asyncio
import os
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import text
from starlette.requests import Request

from app.api import health
from app.core.config import Settings
from app.core.database import get_session
from app.main import create_app

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def app():
    app = create_app(Settings(probe_timeout=5))

    @app.get("/test/{number}")
    async def fail(number: int):
        raise RuntimeError("private details")

    return app


@pytest.fixture
async def client(app):
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


def test_settings(monkeypatch):
    monkeypatch.setenv("MYSQL_PASSWORD", "a@b:c/%#")
    settings = Settings(_env_file=None)
    assert settings.database_url.password == "a@b:c/%#"
    assert "a@b:c" not in repr(settings)
    with pytest.raises(ValidationError):
        Settings(probe_timeout=0)


async def test_liveness_and_schema(client):
    assert (await client.get("/api/health/")).text == "healthy"
    paths = (await client.get("/api/openapi.json")).json()["paths"]
    assert "503" in paths["/api/health/ready"]["get"]["responses"]


@pytest.mark.parametrize(
    ("path", "status"),
    [("/no-route", 404), ("/test/invalid", 422), ("/test/1", 500)],
)
async def test_error_contract(client, path, status):
    response = await client.get(path)
    assert response.status_code == status
    assert response.json()["code"] == status * 100
    assert response.json()["data"] is None
    assert "private details" not in response.text


@pytest.mark.parametrize(
    "mysql_ok,redis_ok", [(True, True), (False, True), (True, False)]
)
async def test_dependency_status(app, client, monkeypatch, mysql_ok, redis_ok):
    mysql = AsyncMock(return_value=True)
    if not mysql_ok:
        mysql.side_effect = ConnectionError("private details")
    monkeypatch.setattr(health, "ping_database", mysql)
    monkeypatch.setattr(app.state.redis, "ping", AsyncMock(return_value=redis_ok))
    response = await client.get("/api/health/ready")
    ready = mysql_ok and redis_ok
    assert response.status_code == (200 if ready else 503)
    assert response.json()["code"] == (0 if ready else 50300)
    data = response.json()["data"]
    assert data["mysql"]["ok"] is mysql_ok
    assert data["redis"]["ok"] is redis_ok
    assert "private details" not in response.text


async def test_probe_timeout():
    check = await health.probe("slow", lambda: asyncio.sleep(2), 0.01)
    assert not check.ok


@pytest.mark.integration
@pytest.mark.skipif(os.getenv("RUN_INTEGRATION") != "1", reason="set RUN_INTEGRATION=1")
async def test_live_dependencies(app, client):
    response = await client.get("/api/health/ready")
    assert response.status_code == 200, response.text
    assert all(service["ok"] for service in response.json()["data"].values())
    request = Request({"type": "http", "app": app})
    async for session in get_session(request):
        assert await session.scalar(text("SELECT 1")) == 1
