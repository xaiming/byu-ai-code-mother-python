import os

import pytest

PASSWORD = "test-password-123"
DIST = {
    "index.html": (
        '<html><body><div id="app"></div>'
        '<script type="module" src="./assets/main.js"></script>'
        "</body></html>"
    ),
    "assets/main.js": "document.querySelector('#app').textContent = 'built'",
}
BUILD_RESULT = {
    "status": "built",
    "phase": "validate",
    "durationMs": 12,
    "log": "npm install\nnpm run build\ndist 校验通过",
    "fileCount": len(DIST),
    "size": sum(len(text.encode()) for text in DIST.values()),
}


async def fake_vue_build(settings, files, emit):
    """Deterministic builder used outside the real Docker build test."""
    emit({"event": "build_log", "phase": "install", "text": "npm install"})
    emit(
        {
            "event": "build_completed",
            "build_status": "built",
            "result": dict(BUILD_RESULT),
        }
    )
    return dict(DIST), dict(BUILD_RESULT)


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
