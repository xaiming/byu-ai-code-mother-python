import asyncio
import json

import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import select

from app.ai.models import build_model
from app.core.config import Settings
from app.models import Application, ChatTurn, Generation
from app.workflows.basic import basic_graph
from app.workflows.runner import graph, run_workflow
from app.workflows.state import Services, WorkflowRequest, initial_state
from tests.helpers import DIST, fake_vue_build, signup
from tests.provider import local_provider
from tests.test_codegen import SAMPLES, VUE, CodeModel


def test_basic_graph():
    demo = basic_graph()
    assert demo.invoke({"steps": []}) == {"steps": ["A", "B"]}
    assert list(demo.stream({"steps": []}, stream_mode="updates")) == [
        {"a": {"steps": ["A"]}},
        {"b": {"steps": ["A", "B"]}},
    ]


class Reviewer:
    def __init__(self):
        self.failures = 0
        self.requests = []
        self.images = '{"content_image_tasks":[{"query":"书籍"}]}'
        self.extra = "增加卡片间距"
        self.result = None

    async def astream(self, messages):
        yield await self.ainvoke(messages)

    async def ainvoke(self, messages):
        prompt = messages[0].content
        self.requests.append(messages)
        if "图片素材规划师" in prompt:
            text = self.images
        elif "细化网站需求" in prompt:
            text = self.extra
        elif "代码审查员" in prompt:
            if self.result is not None:
                text = self.result
            elif self.failures:
                self.failures -= 1
                text = '{"is_valid":false,"errors":["缺少收藏按钮"]}'
            else:
                text = '{"is_valid":true,"errors":[],"suggestions":["调整间距"]}'
        else:
            assert "代码生成方案路由器" in prompt
            text = "HTML"
        return AIMessage(content=text, response_metadata={"finish_reason": "stop"})


def services(**options):
    return Services(
        Settings(_env_file=None, deepseek_api_key=None, **options),
        Reviewer(),
        CodeModel(),
    )


def initial(mode="auto", uid=1):
    return initial_state(
        WorkflowRequest(originalPrompt="做个书架", codeGenType=mode), uid
    )


async def collect(s, mode="auto"):
    return [e async for e in run_workflow(initial(mode), s)]


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["html", "multi_file", "vue_project"])
async def test_workflow_modes(mode):
    svc = services()
    if mode == "vue_project":
        svc.code.create_vue()
        svc.builder = fake_vue_build
    else:
        svc.code.raw = SAMPLES[mode][0]
    events = await collect(svc, mode)
    assert events[0]["event"] == "workflow_started"
    assert events[-1]["event"] == "workflow_completed", events[-1]
    final = events[-1]
    assert final["files"] == SAMPLES[mode][1]
    assert final["generation_type"] == mode
    assert len(final["image_list"]) == 1
    assert (
        "书籍" in final["enhanced_prompt"]
        and "增加卡片间距" in final["enhanced_prompt"]
    )
    assert "增加卡片间距" in svc.code.calls[0][1].content
    steps = [
        "image_plan",
        "content_image_subgraph",
        "illustration_subgraph",
        "diagram_subgraph",
        "logo_subgraph",
        "image_aggregator",
        "prompt_enhancer",
        "router",
        "code_generator",
        "code_quality_check",
    ]
    if mode == "vue_project":
        steps.append("project_builder")
        assert final["build_status"] == "built"
        assert final["dist"] == DIST
        assert final["build_result"]["status"] == "built"
        assert any(e["event"] == "build_log" for e in events)
        assert any(
            e["event"] == "build_completed" and e["build_status"] == "built"
            for e in events
        )
        assert any(e["event"] == "tool_end" for e in events)
    else:
        assert final["build_status"] == "skipped"
        assert final["dist"] is None
        for kind in ("node_started", "node_completed"):
            names = [e["node"] for e in events if e["event"] == kind]
            assert names[0] == "image_plan"
            assert set(names[1:5]) == set(steps[1:5])
            assert names[5:] == steps[5:]


@pytest.mark.anyio
async def test_concurrent_image_workflow_variant_reaches_completion():
    from app.workflows.graph import compile_concurrent_workflow

    svc = services()
    final = await compile_concurrent_workflow().ainvoke(initial("html"), context=svc)
    assert final["status"] == "completed"
    assert len(final["image_list"]) == 1
    assert final["content_images"] == final["image_list"]
    assert final["warnings"] == []


@pytest.mark.anyio
async def test_ai_review_retry_uses_previous_draft():
    svc = services()
    svc.chat.failures = 1
    events = await collect(svc)
    assert events[-1]["event"] == "workflow_completed"
    assert events[-1]["retry_count"] == 1
    assert [e["is_valid"] for e in events if e["event"] == "quality_check"] == [
        False,
        True,
    ]
    assert len([e for e in events if e["event"] == "retry"]) == 1
    assert len(svc.code.calls) == 2
    assert json.loads(svc.code.calls[1][1].content)["当前文件"] == SAMPLES["html"][1]
    assert "缺少收藏按钮" in svc.code.calls[1][1].content
    assert [e["node"] for e in events if e["event"] == "node_started"].count(
        "router"
    ) == 1
    assert svc.calls == 7


@pytest.mark.anyio
async def test_vue_fix_uses_tools_and_only_builds_after_passing():
    svc = services()
    svc.chat.failures = 1
    svc.code.create_vue()
    target = {"relativeFilePath": "src/pages/Home.vue"}
    svc.code.steps.extend(
        [
            ("", [("readDir", {})]),
            ("", [("readFile", target)]),
            (
                "",
                [
                    (
                        "modifyFile",
                        {
                            **target,
                            "oldContent": "初始页",
                            "newContent": "<button>收藏</button>",
                        },
                    )
                ],
            ),
            ("完成", [("exit", {})]),
        ]
    )
    builds = []
    stored = []

    async def build(settings, files, emit):
        builds.append(files)
        emit({"event": "build_completed", "build_status": "built", "result": {}})
        return DIST.copy(), {"status": "built", "log": "ok"}

    async def store(dist):
        stored.append(dist)
        return "dist-ref"

    svc.builder = build
    svc.store_dist = store
    final = await graph.ainvoke(initial("vue_project"), context=svc)
    assert final["status"] == "completed" and final["build_result_dir"] == "dist-ref"
    assert stored == [DIST] and "dist_files" not in final
    assert final["build_result"] == {"status": "built", "log": "ok"}
    assert len(builds) == 1 and "收藏" in builds[0]["src/pages/Home.vue"]
    assert "缺少收藏按钮" in svc.code.calls[-1][1].content
    assert final["draft_files"]["src/main.js"] == VUE["src/main.js"]


@pytest.mark.anyio
async def test_builder_failure_is_not_success():
    svc = services()
    svc.code.create_vue()

    async def build(settings, files, emit):
        raise OSError("secret path")

    svc.builder = build
    events = await collect(svc, "vue_project")
    assert events[-1]["event"] == "workflow_error"
    assert events[-1]["node"] == "project_builder"
    assert "secret path" not in str(events)


@pytest.mark.anyio
@pytest.mark.parametrize("bad", ["```html\n未闭合", "```html\n<html>\n```"])
async def test_static_check_retries_are_bounded(bad):
    svc = services(workflow_max_retries=2)
    svc.code.raw = bad
    events = await collect(svc, "html")
    assert events[-1]["event"] == "workflow_error"
    assert events[-1]["retry_count"] == 2
    assert len(svc.code.calls) == 3
    assert len(svc.chat.requests) == 2
    assert [e["source"] for e in events if e["event"] == "quality_check"] == [
        "static"
    ] * 3


@pytest.mark.anyio
async def test_degradation_and_invalid_quality():
    svc = services()
    svc.chat.images = "oops"
    svc.chat.extra = ""
    svc.chat.result = '{"is_valid":true,"errors":["矛盾"]}'
    events = await collect(svc, "html")
    assert events[-1]["event"] == "workflow_error"
    assert "不一致" in events[-1]["message"]
    assert sum(len(e.get("warnings", [])) for e in events) == 2
    assert json.loads(svc.code.calls[0][1].content)["本次要求"] == "做个书架"


@pytest.mark.anyio
async def test_budget_and_no_enhancement():
    svc = services(workflow_max_model_calls=1, workflow_enhance=False)
    events = await collect(svc, "html")
    assert (
        events[-1]["event"] == "workflow_error" and "次数上限" in events[-1]["message"]
    )
    assert len(svc.chat.requests) == 1 and not svc.code.calls


@pytest.mark.anyio
async def test_stop_and_timeout_cancel_model():
    for cancel in (True, False):
        svc = services(workflow_timeout_seconds=1)
        started = asyncio.Event()
        stopped = asyncio.Event()

        async def slow(messages, started=started, stopped=stopped):
            started.set()
            try:
                await asyncio.sleep(30)
            finally:
                stopped.set()
            yield

        svc.code.astream = slow
        task = asyncio.create_task(collect(svc))
        await asyncio.wait_for(started.wait(), 3)
        if cancel:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            assert "超时" in (await task)[-1]["message"]
        await asyncio.wait_for(stopped.wait(), 1)


@pytest.mark.anyio
async def test_parallel_runs_are_isolated():
    left, right = services(), services()
    right.code.raw = SAMPLES["html"][0].replace("测试", "另一个用户")
    a, b = await asyncio.gather(
        graph.ainvoke(initial(uid=1), context=left),
        graph.ainvoke(initial(uid=2), context=right),
    )
    assert (a["user_id"], b["user_id"]) == (1, 2)
    assert a["thread_id"] != b["thread_id"]
    assert a["draft_files"] != b["draft_files"]


@pytest.mark.anyio
async def test_langgraph_and_chat_openai_over_loopback():
    def completion(payload):
        system = payload["messages"][0]["content"]
        if "图片素材规划师" in system:
            return '{"content_image_tasks":[{"query":"咖啡"}]}'
        if "代码审查员" in system:
            return '{"is_valid":true,"errors":[]}'
        return "HTML"

    def stream(number):
        if number == 2:
            return [("暖色", None), ("调", "stop")]
        return [(SAMPLES["html"][0], None), ("", "stop")]

    with local_provider(stream, completion) as (url, requests):
        settings = Settings(
            _env_file=None, deepseek_base_url=url, deepseek_api_key="local-test-token"
        )
        svc = Services(
            settings, build_model(settings), build_model(settings, codegen=True)
        )
        try:
            events = await collect(svc)
        finally:
            await svc.chat.root_async_client.close()
            await svc.code.root_async_client.close()
        assert events[-1]["event"] == "workflow_completed", events[-1]
        assert "".join(e["text"] for e in events if e["event"] == "token") == "暖色调"
        assert events[-1]["files"] == SAMPLES["html"][1]
        assert [r["stream"] for r in requests] == [False, True, False, True, False]
        assert "暖色调" in requests[3]["messages"][1]["content"]


@pytest.mark.anyio
async def test_authenticated_workflow_api_and_no_persistence(client, app):
    endpoint = "workflow/execute-sse"
    body = {"originalPrompt": "书架", "codeGenType": "html"}
    assert (await client.post(endpoint, json=body)).status_code == 401
    _, headers = await signup(client, "workflow_user")
    client.headers.update(headers)
    assert (await client.post(endpoint, json=body)).status_code == 503
    app.state.chat_model = Reviewer()
    app.state.codegen_model = CodeModel()
    for key in ["userId", "appId", "threadId", "draftFiles", "generatedCodeDir"]:
        assert (await client.post(endpoint, json={**body, key: 1})).status_code == 422
    response = await client.post(endpoint, json=body)
    assert response.status_code == 200
    events = [
        line[7:] for line in response.text.splitlines() if line.startswith("event: ")
    ]
    assert events[0] == "workflow_started" and events[-1] == "workflow_completed"
    assert "quality_check" in events and "file_delta" in events
    assert "token" in events
    normal = await client.post("workflow/execute", json=body)
    assert normal.json()["data"]["files"] == SAMPLES["html"][1]
    async with app.state.sessions() as db:
        for entity in (Application, Generation, ChatTurn):
            assert await db.scalar(select(entity)) is None
