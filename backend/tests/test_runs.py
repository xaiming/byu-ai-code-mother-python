import asyncio
import json
import os
from uuid import uuid4

import pytest
from fastapi import HTTPException
from langchain_core.messages import AIMessage, AIMessageChunk
from sqlalchemy import func, select

from app.models import ChatTurn, Generation, WorkflowRun, utc_now
from app.services import vue_builder
from app.workflows.worker import Execution, WorkerPool, claim
from tests.helpers import DIST, MYSQL, fake_vue_build, signup
from tests.test_codegen import VUE, CodeModel
from tests.test_workflows import Reviewer

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.integration,
    pytest.mark.skipif(os.getenv("RUN_INTEGRATION") != "1", reason="Redis 8"),
]


class Chat(Reviewer):
    choice = "EDIT"

    async def ainvoke(self, messages):
        if "判断用户本轮意图" in messages[0].content:
            return AIMessage(
                content=self.choice, response_metadata={"finish_reason": "stop"}
            )
        return await super().ainvoke(messages)

    def bind_tools(self, tools):
        assert {t.name for t in tools} == {"readDir", "readFile"}
        return self

    async def astream(self, messages):
        if "你是应用开发助手" in messages[0].content:
            yield AIMessageChunk(
                content="我来解释", response_metadata={"finish_reason": "stop"}
            )
            return
        async for c in super().astream(messages):
            yield c


@pytest.fixture
async def setup(app, client, monkeypatch):
    monkeypatch.setattr(vue_builder, "build_vue", fake_vue_build)
    s = app.state
    s.settings.workflow_workers = 0
    s.chat_model = Chat()
    s.codegen_model = CodeModel()
    s.pool = WorkerPool(s)
    await s.pool.start()
    uid, headers = await signup(client, "run_" + uuid4().hex)
    s.test_users = [uid]
    client.headers.update(headers)
    try:
        yield s
    finally:
        async with s.sessions() as db:
            rows = list(
                await db.scalars(
                    select(WorkflowRun).where(WorkflowRun.user_id.in_(s.test_users))
                )
            )
        for row in rows:
            await s.pool.saver.adelete_thread(row.thread_id)
            await s.pool.redis.delete("byu:events:" + row.thread_id)
        await s.pool.stop()


async def new(client, mode="html"):
    response = await client.post(
        "apps", json={"initPrompt": "做个书架", "codeGenType": mode}
    )
    return "apps/" + str(response.json()["data"]["id"]) + "/runs"


async def submit(client, path, key="first", **data):
    r = await client.post(path, json={"requestId": key, **data})
    assert r.status_code == 202, r.text
    return r.json()["data"]["runId"]


async def execute(s):
    job = await claim(s.sessions)
    assert job
    await Execution(s.pool, job).execute()
    return job


async def test_publish_once_and_replay(setup, client):
    path = await new(client)
    rid = await submit(client, path)
    assert rid == await submit(client, path, baseVersion=None)
    assert (await client.post(path, json={"requestId": "other"})).status_code == 409
    await execute(setup)
    assert not await claim(setup.sessions)
    assert rid == await submit(client, path)
    url = path + "/" + rid
    row = (await client.get(url)).json()["data"]
    assert row["status"] == "COMPLETED" and row["resultVersionId"]
    assert row["intent"] == "CREATE"
    assert (await client.get(path + "/current")).json()["data"] is None
    stream = await client.get(url + "/events")
    assert (
        "event: run_finished" in stream.text and "event: quality_check" in stream.text
    )
    last = [line[4:] for line in stream.text.splitlines() if line.startswith("id: ")][
        -1
    ]
    replay = await client.get(url + "/events", headers={"Last-Event-ID": last})
    assert (
        "event: run_finished" in replay.text
        and "event: node_started" not in replay.text
    )
    assert (await client.post(url + "/resume")).json()["data"]["status"] == "COMPLETED"
    setup.chat_model.choice = "CHAT"
    await submit(client, path, "question", message="解释一下")
    await execute(setup)
    async with setup.sessions() as db:
        assert await db.scalar(select(func.count(ChatTurn.id))) == 2
        assert await db.scalar(select(func.count(Generation.id))) == 1
        assert (await db.get(ChatTurn, 2)).answer == "我来解释"


async def test_restart_recovers_saved_node_and_vue_files(setup, client):
    s = setup
    path = await new(client, "vue_project")
    rid = await submit(client, path)
    s.codegen_model.create_vue()
    url = path + "/" + rid
    original = s.codegen_model.astream

    async def pause(messages):
        if len(messages) == 2:
            assert (await client.post(url + "/pause")).status_code == 200
        async for c in original(messages):
            yield c

    s.codegen_model.astream = pause
    job = await execute(s)
    assert (await client.get(url)).json()["data"]["status"] == "PAUSED"
    async with s.sessions() as db:
        row = await db.get(WorkflowRun, job.id)
        assert row.draft_ref and row.checkpoint_id
    assert (await client.post(url + "/resume")).status_code == 200
    await s.pool.stop()
    s.pool = WorkerPool(s)
    await s.pool.start()
    await execute(s)
    assert len(s.codegen_model.calls) == 2
    published = (await client.get("apps/1/code")).json()["data"]
    assert published["files"] == VUE and published["dist"] == DIST
    result = (await client.get(url)).json()["data"]
    assert result["buildResult"]["status"] == "built"
    assert (await client.get(url)).json()["data"]["status"] == "COMPLETED"
    s.codegen_model.astream = original
    target = {"relativeFilePath": "src/pages/Home.vue"}
    s.codegen_model.steps = [
        ("", [("readFile", target)]),
        (
            "",
            [("modifyFile", {**target, "oldContent": "初始页", "newContent": "改好"})],
        ),
        ("好了", [("exit", {})]),
    ]
    await submit(client, path, "mod", message="改标题")
    await execute(s)
    assert (
        "改好"
        in (await client.get("apps/1/code")).json()["data"]["files"][
            "src/pages/Home.vue"
        ]
    )
    assert json.loads(s.codegen_model.calls[-1][1].content)["最近对话"]


async def test_permissions_and_cancel(setup, client):
    path = await new(client)
    rid = await submit(client, path)
    _, other = await signup(client, "run_other")
    url = path + "/" + rid
    for target in (path, url, url + "/events", path + "/current"):
        assert (await client.get(target, headers=other)).status_code == 404
    for action in ("pause", "resume", "retry", "cancel"):
        assert (await client.post(url + "/" + action, headers=other)).status_code == 404
    assert (
        await client.post(path, json={"requestId": "x", "userId": 1})
    ).status_code == 422
    assert (await client.post(url + "/cancel")).json()["data"]["status"] == "CANCELLED"
    assert await claim(setup.sessions) is None
    await submit(client, path, "new")
    await client.delete("apps/1")
    assert await claim(setup.sessions) is None


async def test_expired_lease_only_new_owner_can_publish(setup, client):
    from app.workflows.worker import LostLease

    path = await new(client)
    await submit(client, path)
    job = await claim(setup.sessions)
    async with setup.sessions.begin() as db:
        (await db.get(WorkflowRun, job.id)).lease_until = utc_now()
    other = await claim(setup.sessions)
    assert job.epoch < other.epoch
    with pytest.raises(LostLease):
        await Execution(setup.pool, job).record()
    await Execution(setup.pool, other).execute()


@pytest.mark.parametrize("app", [MYSQL], indirect=True)
async def test_mysql_homepage_activation_and_publication(app, setup, client):
    r = await client.post("apps", json={"initPrompt": "做个书架", "autoStart": True})
    aid = r.json()["data"]["id"]
    url = f"apps/{aid}/runs"
    current = (await client.get(url + "/current")).json()["data"]
    assert current["status"] == "PENDING"
    task = await claim(setup.sessions, current["runId"])
    await Execution(setup.pool, task).execute()
    assert (await client.get(url)).json()["data"]["items"][0]["status"] == "COMPLETED"
    assert (await client.get("apps")).json()["data"]["items"][0][
        "taskStatus"
    ] == "COMPLETED"
    assert (await client.get(f"apps/{aid}/code/versions")).json()["data"]["total"] == 1


async def test_model_error_resume_preserves_quota(setup, client):
    s = setup
    path = await new(client)
    rid = await submit(client, path)
    task = await claim(s.sessions)
    original = s.codegen_model.astream

    async def broken(messages):
        raise RuntimeError("private service error")
        yield

    s.codegen_model.astream = broken
    execution = Execution(s.pool, task)
    with pytest.raises(HTTPException) as error:
        await execution.execute()
    await execution.failed(error.value)
    failed = (await client.get(path + "/" + rid)).json()["data"]
    assert failed["status"] == "FAILED" and failed["retryable"]
    assert "private" not in failed["errorMessage"]
    s.codegen_model.astream = original
    assert (await client.post(path + "/" + rid + "/retry")).status_code == 200
    await execute(s)
    final = (await client.get(path + "/" + rid)).json()["data"]
    assert final["status"] == "COMPLETED"
    assert final["modelCalls"] == failed["modelCalls"] + 2


async def test_process_loss_after_vue_tools(setup, client):
    s = setup
    path = await new(client, "vue_project")
    rid = await submit(client, path)
    s.codegen_model.create_vue()
    original = s.codegen_model.astream
    waiting = asyncio.Event()

    async def wait_after_writes(messages):
        if len(messages) > 2:
            waiting.set()
            await asyncio.sleep(60)
        async for part in original(messages):
            yield part

    s.codegen_model.astream = wait_after_writes
    job = await claim(s.sessions)
    work = asyncio.create_task(Execution(s.pool, job).execute())
    await asyncio.wait_for(waiting.wait(), 10)
    work.cancel()
    with pytest.raises(asyncio.CancelledError):
        await work
    await s.pool.stop()
    async with s.sessions.begin() as db:
        row = await db.get(WorkflowRun, job.id)
        row.lease_until = utc_now()
        assert row.draft_ref and not row.result_version_id
    s.pool = WorkerPool(s)
    await s.pool.start()
    s.codegen_model.astream = original
    s.codegen_model.steps.insert(
        0, ("", [("readFile", {"relativeFilePath": "src/App.vue"})])
    )
    await execute(s)
    assert s.codegen_model.calls[-1][-1].content == VUE["src/App.vue"]
    assert (await client.get(path + "/" + rid)).json()["data"]["status"] == "COMPLETED"
    published = (await client.get("apps/1/code")).json()["data"]
    assert published["files"] == VUE and published["dist"] == DIST


async def test_vue_build_failure_is_explicit_and_not_retryable(
    setup, client, monkeypatch
):
    s = setup
    path = await new(client, "vue_project")
    rid = await submit(client, path)
    s.codegen_model.create_vue()

    async def fail(settings, files, emit):
        emit({"event": "build_log", "phase": "build", "text": "vite build"})
        result = {
            "status": "failed",
            "phase": "build",
            "durationMs": 5,
            "log": "vite build\nsrc/App.vue",
            "message": "Vue 编译失败，App.vue",
        }
        emit({"event": "build_completed", "build_status": "failed", "result": result})
        raise HTTPException(422, result["message"])

    monkeypatch.setattr(vue_builder, "build_vue", fail)
    job = await claim(s.sessions)
    execution = Execution(s.pool, job)
    with pytest.raises(HTTPException) as error:
        await execution.execute()
    assert error.value.status_code == 422
    await execution.failed(error.value)
    result = (await client.get(path + "/" + rid)).json()["data"]
    assert result["status"] == "FAILED" and not result["retryable"]
    assert result["buildResult"]["status"] == "failed"
    assert result["errorMessage"] == "Vue 编译失败，App.vue"
    assert result["resultVersionId"] is None
    stream = (await client.get(path + "/" + rid + "/events")).text
    assert "event: build_completed" in stream and "event: build_log" in stream
    assert (await client.get("apps/1/code")).json()["data"]["version"] is None
    assert (await client.post(path + "/" + rid + "/retry")).status_code == 409


@pytest.mark.parametrize("app", ["disk"], indirect=True)
async def test_parallel_users_and_apps_have_distinct_checkpoints(app, setup, client):
    s = setup
    paths = [await new(client), await new(client)]
    uid, headers = await signup(client, "parallel_user")
    s.test_users.append(uid)
    jobs = []
    for i, message in enumerate(["甲的书架", "甲的相册", "乙的书架"]):
        if i == 2:
            client.headers.update(headers)
            paths.append(await new(client))
        rid = await submit(client, paths[i], message=message)
        jobs.append(await claim(s.sessions, rid))
    assert len({job.thread_id for job in jobs}) == 3
    barrier = asyncio.Barrier(3)
    original = s.codegen_model.astream

    async def simultaneous(messages):
        await asyncio.wait_for(barrier.wait(), 10)
        async for part in original(messages):
            yield part

    s.codegen_model.astream = simultaneous
    await asyncio.gather(*(Execution(s.pool, job).execute() for job in jobs))
    async with s.sessions() as db:
        for job in jobs:
            row = await db.get(WorkflowRun, job.id)
            snap = await s.pool.graph.aget_state(
                {"configurable": {"thread_id": job.thread_id}}
            )
            turn = await db.get(ChatTurn, row.result_turn_id)
            assert row.status == "COMPLETED"
            assert turn.user_id == snap.values["user_id"] == job.user_id
            assert turn.app_id == snap.values["app_id"] == job.app_id
            assert turn.question == snap.values["original_prompt"] == job.user_message
    assert (await client.get(paths[0])).status_code == 404


async def test_timeout_retried_once_and_budget_persists(setup, client):
    s = setup
    path = await new(client)
    rid = await submit(client, path)
    task = await claim(s.sessions)
    count = 0

    async def timeout(messages):
        nonlocal count
        count += 1
        raise TimeoutError
        yield

    s.codegen_model.astream = timeout
    execution = Execution(s.pool, task)
    with pytest.raises(HTTPException) as error:
        await execution.execute()
    await execution.failed(error.value)
    assert count == 2
    assert (await client.get(path + "/" + rid)).json()["data"]["status"] == "FAILED"
    assert "event: model_retry" in (await client.get(path + "/" + rid + "/events")).text


async def test_missing_checkpoint_never_publishes(setup, client):
    s = setup
    path = await new(client)
    rid = await submit(client, path)
    job = await claim(s.sessions)
    async with s.sessions.begin() as db:
        row = await db.get(WorkflowRun, job.id)
        row.checkpoint_id = "lost"
        row.lease_until = utc_now()
    execution = Execution(s.pool, await claim(s.sessions))

    with pytest.raises(HTTPException) as error:
        await execution.execute()
    await execution.failed(error.value)
    result = (await client.get(path + "/" + rid)).json()["data"]
    assert not result["retryable"] and result["status"] == "FAILED"
    assert not result["resultVersionId"] and not result["resultTurnId"]


async def test_legacy_generation_replay_preserves_protocol(setup, client):
    path = await new(client)
    await submit(client, path, baseVersion=None)
    await execute(setup)
    reply = await client.post(
        "apps/1/code/generate",
        json={"baseVersion": None},
        headers={"Idempotency-Key": "first"},
    )
    assert reply.status_code == 200
    assert "event: start" in reply.text and "event: file_delta" in reply.text
    assert "event: done" in reply.text and "event: run_finished" not in reply.text
    assert await claim(setup.sessions) is None
    assert (
        await client.post(path, json={"requestId": "first", "baseVersion": 1})
    ).status_code == 409


async def test_cancel_inflight_prevents_publication(setup, client):
    s = setup
    path = await new(client)
    rid = await submit(client, path)
    original = s.codegen_model.astream

    async def cancelled(messages):
        assert (await client.post(path + "/" + rid + "/cancel")).status_code == 200
        async for part in original(messages):
            yield part

    s.codegen_model.astream = cancelled
    from app.workflows.worker import LostLease

    with pytest.raises(LostLease):
        await execute(s)
    async with s.sessions() as db:
        assert await db.scalar(select(func.count(ChatTurn.id))) == 0
        assert await db.scalar(select(func.count(Generation.id))) == 0
    assert (await client.get(path + "/" + rid)).json()["data"]["status"] == "CANCELLED"
