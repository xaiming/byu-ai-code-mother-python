import os

import pytest

PASSWORD = "test-password-123"
MYSQL = pytest.param(
    "mysql",
    marks=[
        pytest.mark.integration,
        pytest.mark.skipif(os.getenv("RUN_INTEGRATION") != "1", reason="needs MySQL"),
    ],
)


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
