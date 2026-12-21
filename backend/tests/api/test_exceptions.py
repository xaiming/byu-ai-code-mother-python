import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from byu_ai_code_mother.core.exceptions import BusinessError


async def test_missing_route(client: AsyncClient) -> None:
    response = await client.get("/api/v1/missing")
    assert response.status_code == 404
    assert response.json()["code"] == 40400
    assert response.json()["data"] is None


async def test_method_not_allowed_preserves_headers(client: AsyncClient) -> None:
    response = await client.post("/api/v1/health")
    assert response.status_code == 405
    assert "GET" in response.headers["allow"]
    assert response.json()["code"] == 40500


async def test_validation_error(app: FastAPI, client: AsyncClient) -> None:
    @app.get("/items/{item_id}")
    async def get_item(item_id: int) -> int:
        return item_id

    response = await client.get("/items/invalid")
    assert response.status_code == 422
    assert response.json() == {"code": 40000, "data": None, "message": "请求参数错误"}


async def test_business_error(app: FastAPI, client: AsyncClient) -> None:
    @app.get("/restricted")
    async def restricted() -> None:
        raise BusinessError(40101, "无权限", status_code=403)

    response = await client.get("/restricted")
    assert response.status_code == 403
    assert response.json() == {"code": 40101, "data": None, "message": "无权限"}


async def test_unexpected_error_is_logged_but_not_exposed(
    app: FastAPI, client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    @app.get("/broken")
    async def broken() -> None:
        raise RuntimeError("internal details")

    response = await client.get("/broken")
    assert response.status_code == 500
    assert response.json() == {"code": 50000, "data": None, "message": "系统内部异常"}
    assert "internal details" in caplog.text
