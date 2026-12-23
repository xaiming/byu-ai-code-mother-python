from uuid import uuid4

import pytest

from app.promote import promote
from tests.helpers import MYSQL, credentials, signup

pytestmark = pytest.mark.anyio


@pytest.fixture
async def admin(app, client):
    account = "manager_" + uuid4().hex
    await signup(client, account)
    async with app.state.sessions.begin() as db:
        await promote(db, account)
    response = await client.post("user/login", json=credentials(account))
    return {"Authorization": "Bearer " + response.json()["data"]["accessToken"]}


async def create(client, owner, name, mode="html"):
    body = {"appName": name, "initPrompt": "仅所有者可操作的需求", "codeGenType": mode}
    response = await client.post("apps", headers=owner, json=body)
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


@pytest.mark.parametrize("app", ["sqlite", MYSQL], indirect=True)
async def test_manage_and_feature_apps(app, client, admin):
    uid, owner = await signup(client, "maker_" + uuid4().hex)
    key = uuid4().hex
    aid = await create(client, owner, key, "vue_project")
    second = await create(client, owner, key + "2")
    path = f"admin/apps/{aid}"
    params = {
        "userId": uid,
        "q": key,
        "codeGenType": "vue_project",
        "priority": 0,
        "id": aid,
    }
    page = await client.get("admin/apps", headers=admin, params=params)
    assert page.status_code == 200, page.text
    assert page.json()["data"]["total"] == 1
    assert page.json()["data"]["items"][0]["id"] == aid
    assert (await client.get(path, headers=admin)).json()["data"]["userId"] == uid
    assert (await client.get(f"apps/{aid}", headers=admin)).status_code == 404
    assert (await client.get(f"apps/{aid}/code", headers=admin)).status_code == 404
    assert (
        await client.get(f"apps/{aid}/chat/history", headers=admin)
    ).status_code == 404

    patch = {"priority": 99, "cover": "https://example.org/a.png"}
    result = await client.patch(path, headers=admin, json=patch)
    assert result.json()["data"]["appName"] == key
    result = await client.patch(path, headers=admin, json={"appName": key + "1"})
    assert result.json()["data"]["cover"] == patch["cover"]
    assert result.json()["data"]["priority"] == 99
    await client.patch(f"admin/apps/{second}", headers=admin, json={"priority": 99})
    listing = await client.get(
        "apps/featured",
        headers=admin,
        params={"q": key, "sort": "appName", "order": "asc", "size": 1, "page": 1},
    )
    data = listing.json()["data"]
    assert data["total"] == 2 and len(data["items"]) == 1
    item = data["items"][0]
    assert item["id"] == aid and item["cover"] == patch["cover"]
    assert "userId" not in item and "initPrompt" not in item
    result = await client.patch(
        path, headers=admin, json={"cover": None, "priority": 0}
    )
    assert result.json()["data"]["cover"] is None
    listings = await client.get("apps/featured", headers=owner, params={"q": key})
    assert listings.json()["data"]["total"] == 1
    await client.patch(path, headers=admin, json={"priority": 99})
    assert (await client.delete(path, headers=admin)).status_code == 200
    assert (app.state.settings.workspace_root / str(uid) / f".deleted-{aid}").is_dir()
    assert (await client.get(f"apps/{aid}", headers=owner)).status_code == 404
    assert (await client.get(path, headers=admin)).status_code == 404
    assert (await client.delete(path, headers=admin)).status_code == 404
    assert (await client.patch(path, headers=admin, json=patch)).status_code == 404
    deleted = await client.get(
        "admin/apps", headers=admin, params={"deleted": "true", "userId": uid}
    )
    assert deleted.json()["data"]["items"][0]["deletedAt"]
    visible = await client.get("apps/featured", headers=owner, params={"q": key})
    assert [item["id"] for item in visible.json()["data"]["items"]] == [second]


async def test_management_guards(client, admin):
    uid, owner = await signup(client, "author")
    aid = await create(client, owner, "示例")
    path = f"admin/apps/{aid}"
    assert (await client.get("apps/featured")).status_code == 401
    assert (await client.get("admin/apps", headers=owner)).status_code == 403
    assert (await client.get(path, headers=owner)).status_code == 403
    assert (await client.delete(path, headers=owner)).status_code == 403
    assert (
        await client.patch(path, headers=owner, json={"priority": 99})
    ).status_code == 403
    assert (
        await client.patch(
            f"apps/{aid}", headers=owner, json={"appName": "X", "priority": 99}
        )
    ).status_code == 422
    for fields in [
        {},
        {"userId": uid},
        {"initPrompt": "改写"},
        {"priority": -1},
        {"priority": None},
        {"appName": " "},
        {"cover": "javascript:alert(1)"},
        {"cover": "https://user:pass@example.com/"},
    ]:
        assert (await client.patch(path, headers=admin, json=fields)).status_code == 422
    for url in (
        "admin/apps?sort=unknown",
        "admin/apps?size=0",
        "admin/apps?userId=-1",
        "apps/featured?priority=0",
    ):
        assert (await client.get(url, headers=admin)).status_code == 422
    assert (await client.get("apps/featured", headers=owner)).json()["data"][
        "total"
    ] == 0
