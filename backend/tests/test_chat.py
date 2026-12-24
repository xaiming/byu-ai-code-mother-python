import asyncio
import json
from uuid import uuid4

import pytest
from fakeredis.aioredis import FakeRedis
from httpx import ASGITransport, AsyncClient
from langchain_core.messages import AIMessage, AIMessageChunk
from redis.exceptions import ConnectionError as RedisConnectionError

from app.ai.memory import Conversation
from app.ai.models import build_model
from app.core.config import Settings
from app.main import create_app
from tests.helpers import MYSQL, signup

pytestmark = pytest.mark.anyio


class Model:
    def __init__(self):
        self.calls = []
        self.finish = "stop"
        self.error = None

    async def ainvoke(self, messages):
        self.calls.append(messages)
        if self.error:
            raise self.error
        return AIMessage(
            content="收到", response_metadata={"finish_reason": self.finish}
        )

    async def astream(self, messages):
        self.calls.append(messages)
        yield AIMessageChunk(content="你好")
        if self.error:
            raise self.error
        yield AIMessageChunk(
            content="\n世界", response_metadata={"finish_reason": self.finish}
        )


@pytest.fixture
async def model(app):
    app.state.chat_model = Model()
    async with FakeRedis(decode_responses=True) as redis:
        app.state.redis = redis
        yield app.state.chat_model


async def create(client, name="应用一"):
    response = await client.post("apps", json={"initPrompt": name})
    assert response.status_code == 201
    return f"apps/{response.json()['data']['id']}/chat"


@pytest.fixture
async def path(client):
    _, headers = await signup(client, "tester")
    client.headers.update(headers)
    return await create(client)


def events(response):
    assert response.headers["content-type"].startswith("text/event-stream")
    return [
        (e.splitlines()[0][7:], json.loads(e.splitlines()[1][6:]))
        for e in response.text.strip().split("\r\n\r\n")
    ]


async def test_configuration_required(client, path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "do-not-reuse")
    assert build_model(Settings(_env_file=None, deepseek_api_key=None)) is None
    info = (await client.get(path + "/history")).json()["data"]
    assert not info["configured"]
    for suffix in ("", "/stream"):
        response = await client.post(path + suffix, json={"message": "test"})
        assert response.status_code == 503
        assert "do-not-reuse" not in response.text


async def test_isolation_and_paging(app, client, path, model):
    app.state.settings.chat_memory_turns = 2
    for question in ["一", "二", "三", "四"]:
        response = await client.post(path, json={"message": question})
        assert response.status_code == 200, response.text
    assert [m.content for m in model.calls[-1][2:]] == [
        "二",
        "收到",
        "三",
        "收到",
        "四",
    ]
    assert len(json.loads(await app.state.redis.get(Conversation(1, 1).key))) == 2
    newest = (await client.get(path + "/history?size=2")).json()["data"]
    assert [t["question"] for t in newest["items"]] == ["三", "四"]
    older = (
        await client.get(path + "/history", params={"before": newest["nextBefore"]})
    ).json()["data"]
    assert [t["question"] for t in older["items"]] == ["一", "二"]
    assert older["nextBefore"] is None
    other = await create(client, "独立应用")
    await client.post(other, json={"message": "新的需求"})
    assert [m.content for m in model.calls[-1][1:]] == [
        "应用初始需求：独立应用",
        "新的需求",
    ]


async def test_owner_required(client, path, model):
    assert (await client.post(path, json={"message": "  "})).status_code == 422
    assert (
        await client.post(path, json={"message": "hi", "userId": 1})
    ).status_code == 422
    _, other = await signup(client, "other")
    for suffix in ("", "/stream"):
        result = await client.post(path + suffix, json={"message": "hi"}, headers=other)
        assert result.status_code == 404
    assert (await client.get(path + "/history", headers=other)).status_code == 404
    assert (await client.delete(path.removesuffix("/chat"))).status_code == 200
    assert (await client.post(path, json={"message": "hi"})).status_code == 404
    assert not model.calls


async def test_stream_and_cache_miss(client, app, path, model):
    response = await client.post(path + "/stream", json={"message": "问题"})
    frames = events(response)
    assert [e for e, _ in frames] == ["start", "token", "token", "done"]
    assert "".join(d["text"] for e, d in frames if e == "token") == "你好\n世界"
    assert frames[-1][1]["answer"] == "你好\n世界"
    key = Conversation(1, 1).key
    await app.state.redis.delete(key)
    await client.post(path, json={"message": "继续"})
    assert [m.content for m in model.calls[-1][-3:]] == ["问题", "你好\n世界", "继续"]
    assert len(json.loads(await app.state.redis.get(key))) == 2


async def test_stale_or_corrupt_memory_is_rebuilt(client, app, path, model):
    key = Conversation(1, 1).key
    await client.post(path, json={"message": "第一轮"})
    old = await app.state.redis.get(key)
    await client.post(path, json={"message": "第二轮"})
    await app.state.redis.set(key, old)
    await client.post(path, json={"message": "第三轮"})
    assert model.calls[-1][-3].content == "第二轮"
    await app.state.redis.set(key, "invalid")
    await client.post(path, json={"message": "第四轮"})
    assert model.calls[-1][-3].content == "第三轮"
    assert len(json.loads(await app.state.redis.get(key))) == 4


@pytest.mark.parametrize("change", ["delete", "logout"])
async def test_change_during_inference(client, app, path, model, monkeypatch, change):
    async def reply(messages):
        if change == "delete":
            await client.delete(path.removesuffix("/chat"))
        else:
            await client.post("user/logout")
        return AIMessage(content="收到", response_metadata={"finish_reason": "stop"})

    monkeypatch.setattr(model, "ainvoke", reply)
    response = await client.post(path, json={"message": "问题"})
    assert response.status_code == (404 if change == "delete" else 401)
    conv = Conversation(1, 1)
    async with app.state.sessions() as db:
        assert await conv.latest_id(db) is None
    assert not await app.state.redis.exists(conv.key)


@pytest.mark.parametrize("reason", ["length", "timeout", "exception"])
async def test_incomplete_replies_not_saved(client, path, model, reason):
    if reason == "length":
        model.finish = reason
    else:
        model.error = (
            TimeoutError() if reason == "timeout" else ValueError("secret-value")
        )
    body = {"message": "问题"}
    response = await client.post(path + "/stream", json=body)
    expected = (
        ["start", "token", "token", "error"]
        if reason == "length"
        else ["start", "token", "error"]
    )
    assert [e for e, _ in events(response)] == expected
    assert events(response)[-1][0] == "error"
    assert "secret-value" not in response.text
    normal = await client.post(path, json=body)
    assert normal.status_code == (504 if reason == "timeout" else 502)
    assert (await client.get(path + "/history")).json()["data"]["items"] == []


async def test_lock_and_redis_failure(client, app, path, model, monkeypatch):
    conv = Conversation(1, 1)
    async with conv.exclusive(app.state.redis, 5):
        assert (await client.post(path, json={"message": "hi"})).status_code == 409

    async def fail(*args, **kwargs):
        raise RedisConnectionError()

    monkeypatch.setattr(app.state.redis, "set", fail)
    assert (await client.post(path, json={"message": "hi"})).status_code == 503
    assert not model.calls


async def test_abort_releases_lock(client, app, path, model, monkeypatch):
    running = asyncio.Event()

    async def slow(messages):
        yield AIMessageChunk(content="部分回复")
        running.set()
        await asyncio.sleep(30)

    monkeypatch.setattr(model, "astream", slow)
    task = asyncio.create_task(client.post(path + "/stream", json={"message": "hi"}))
    await asyncio.wait_for(running.wait(), timeout=3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not await app.state.redis.exists(Conversation(1, 1).key + ":lock")
    assert (await client.get(path + "/history")).json()["data"]["items"] == []


@pytest.mark.parametrize("app", [MYSQL], indirect=True)
async def test_live_redis_mysql_and_restart(app, client, compatible_server):
    base_url, requests = compatible_server
    uid, headers = await signup(client, "chat_" + uuid4().hex)
    client.headers.update(headers)
    path = await create(client)
    conv = Conversation(uid, int(path.split("/")[1]))
    settings = app.state.settings
    settings = Settings(
        code_root=settings.code_root,
        jwt_secret=settings.jwt_secret,
        deepseek_api_key="local-test-token",
        deepseek_base_url=base_url,
        deepseek_model="deepseek-flash",
        workflow_workers=0,
    )
    try:
        for i in range(2):
            restarted = create_app(settings)
            async with restarted.router.lifespan_context(restarted):
                restarted.state.sessions = app.state.sessions
                async with AsyncClient(
                    transport=ASGITransport(restarted),
                    base_url="http://test/api/",
                    headers=headers,
                ) as api:
                    if i == 0:
                        first = await api.post(path, json={"message": "请记住蓝色"})
                        assert first.status_code == 200, first.text
                        assert first.json()["data"]["answer"] == "已记住"
                        assert await restarted.state.redis.ttl(conv.key) > 0
                    else:
                        follow = await api.post(
                            path + "/stream", json={"message": "什么颜色？"}
                        )
                        assert events(follow)[-1][1]["answer"] == "蓝色"
                        assert (
                            len(
                                (await api.get(path + "/history")).json()["data"][
                                    "items"
                                ]
                            )
                            == 2
                        )
        assert requests[0]["model"] == settings.deepseek_model
        assert requests[0]["max_tokens"] == settings.chat_max_tokens
        assert requests[0]["thinking"]["type"] == "disabled"
        assert [m["content"] for m in requests[1]["messages"][-3:]] == [
            "请记住蓝色",
            "已记住",
            "什么颜色？",
        ]
    finally:
        await app.state.redis.delete(conv.key, conv.key + ":lock")
