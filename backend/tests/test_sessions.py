from time import time

import jwt
import pytest

from app.models import User
from tests.helpers import credentials, signup

pytestmark = pytest.mark.anyio
BROWSER = {"X-BYU-Session": "1"}


async def remember(client):
    return await client.post(
        "user/login",
        json={**credentials("reader"), "rememberMe": True},
        headers=BROWSER,
    )


async def test_persistent_login_and_logout(app, client):
    uid, _ = await signup(client, "reader")
    assert "byu_refresh" not in client.cookies
    response = await remember(client)
    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    for flag in (
        "httponly",
        "samesite=strict",
        "path=/api/user/refresh",
        "max-age=604800",
    ):
        assert flag in cookie
    token = client.cookies["byu_refresh"]
    assert token not in response.text
    assert (await client.get("user/me")).status_code == 401
    assert (
        await client.get("user/me", headers={"Authorization": f"Bearer {token}"})
    ).status_code == 401
    assert (await client.post("user/refresh")).status_code == 403
    renewed = await client.post("user/refresh", headers=BROWSER)
    assert renewed.status_code == 200
    assert "set-cookie" not in renewed.headers
    assert renewed.headers["cache-control"] == "no-store"
    data = renewed.json()["data"]
    assert data["user"]["id"] == uid
    assert data["expiresIn"] == app.state.settings.jwt_ttl_minutes * 60
    auth = {"Authorization": "Bearer " + data["accessToken"]}
    assert (await client.get("user/me", headers=auth)).status_code == 200
    assert (await client.post("user/logout", headers=auth)).status_code == 200
    assert "byu_refresh" not in client.cookies
    client.cookies.set("byu_refresh", token)
    assert (await client.post("user/refresh", headers=BROWSER)).status_code == 401
    assert (await client.get("user/me", headers=auth)).status_code == 401


async def test_remember_opt_out_and_browser_header(client):
    await signup(client, "reader")
    body = {**credentials("reader"), "rememberMe": True}
    assert (await client.post("user/login", json=body)).status_code == 403
    await remember(client)
    assert client.cookies.get("byu_refresh")
    response = await client.post(
        "user/login", headers=BROWSER, json={**body, "rememberMe": False}
    )
    assert response.status_code == 200
    assert "byu_refresh" not in client.cookies
    assert (await client.post("user/refresh", headers=BROWSER)).status_code == 401
    client.cookies.set("byu_refresh", response.json()["data"]["accessToken"])
    assert (await client.post("user/refresh", headers=BROWSER)).status_code == 401


@pytest.mark.parametrize("change", ["disabled", "role"])
async def test_refresh_rechecks_account(client, app, change):
    uid, _ = await signup(client, "reader")
    await remember(client)
    async with app.state.sessions.begin() as db:
        user = await db.get(User, uid)
        if change == "disabled":
            user.is_active = False
        else:
            user.user_role = "admin"
            user.token_version += 1
    assert (await client.post("user/refresh", headers=BROWSER)).status_code == 401


async def test_refresh_has_fixed_deadline(client, app):
    await signup(client, "reader")
    await remember(client)
    key = app.state.settings.jwt_secret.get_secret_value()
    claims = jwt.decode(
        client.cookies["byu_refresh"],
        key,
        algorithms=["HS256"],
        audience="byu-browser-refresh",
    )
    client.cookies.clear()
    for offset in (45, -1):
        claims["exp"] = int(time()) + offset
        client.cookies.set("byu_refresh", jwt.encode(claims, key, algorithm="HS256"))
        response = await client.post("user/refresh", headers=BROWSER)
        if offset < 0:
            assert response.status_code == 401
        else:
            data = response.json()["data"]
            assert 0 < data["expiresIn"] <= offset
            issued = jwt.decode(data["accessToken"], key, algorithms=["HS256"])
            assert issued["exp"] == claims["exp"]
