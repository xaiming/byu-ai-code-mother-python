import asyncio
import io
import json
import zipfile
from uuid import uuid4

import pytest
from fakeredis.aioredis import FakeRedis
from fastapi import HTTPException
from langchain_core.messages import AIMessage, AIMessageChunk
from sqlalchemy import select

from app.ai.code_parser import FileStream, InvalidProject, check_path, validate_project
from app.ai.codegen import system_prompt
from app.ai.memory import Conversation
from app.models import Generation
from app.services import vue_builder
from tests.helpers import DIST, MYSQL, fake_vue_build, signup

HTML = "<!DOCTYPE html>\n<html><body>测试 🐳</body></html>\n"
MULTI = {
    "index.html": '<html><head><link href="./style.css" rel="stylesheet"></head>'
    '<body><script src="./script.js"></script></body></html>\n',
    "style.css": "body { color: #fff; }\n\n",
    "script.js": "const text = '```';\nconsole.log(text);\n",
}
VUE = {
    "index.html": '<html><body><div id="app"></div>'
    '<script type="module" src="/src/main.js"></script></body></html>\n',
    "package.json": json.dumps(
        {
            "dependencies": {"vue": "^3.3.4", "vue-router": "^4.2.4"},
            "devDependencies": {"vite": "^4.4.5", "@vitejs/plugin-vue": "^4.2.3"},
            "scripts": {"dev": "vite", "build": "vite build"},
        }
    )
    + "\n",
    "vite.config.js": "export default {base:'./'}\n",
    "src/main.js": "import App from './App.vue'\nimport router from './router'\n",
    "src/App.vue": "<template><router-view/></template>\n",
    "src/router/index.js": (
        "import Home from '@/pages/Home.vue'\ncreateWebHashHistory()\n"
    ),
    "src/pages/Home.vue": "<template>初始页</template>\n",
}


def blocks(files):
    result = []
    for name, content in files.items():
        lang = name.rsplit(".", 1)[-1]
        result.append(f"{name}\n```{lang}\n{content}```")
    return "\n\n".join(result)


SAMPLES = {
    "html": ("说明\n```html\n" + HTML + "```", {"index.html": HTML}),
    "multi_file": (blocks(MULTI).replace("```js\n", "```javascript\n"), MULTI),
    "vue_project": ("计划：生成示例\n" + blocks(VUE), VUE),
}


@pytest.mark.parametrize("mode", SAMPLES)
@pytest.mark.parametrize("step", [1, 7, 10000])
def test_parser_roundtrip(mode, step):
    raw, files = SAMPLES[mode]
    raw = raw.replace("\n", "\r\n")
    parser = FileStream(mode)
    events = []
    for i in range(0, len(raw), step):
        events.extend(parser.feed(raw[i : i + step]))
    events.extend(parser.finish())
    assert parser.answer() is None
    validate_project(mode, parser.files)
    assert parser.files == {k: v.replace("\n", "\r\n") for k, v in files.items()}
    for name, text in parser.files.items():
        parts = [e for e in events if e["path"] == name]
        assert parts[0]["event"] == "file_start" and parts[-1]["event"] == "file_end"
        assert "".join(e["text"] for e in parts[1:-1]) == text
    assert ("调用一次 `exit`" in system_prompt(mode)) == (mode == "vue_project")


@pytest.mark.parametrize(
    "path",
    [
        "../a.js",
        "src/../../outside.js",
        "src\\a.js",
        "C:/a.js",
        "/index.html",
        "src/aux.vue",
        "src/component.js:secret",
        "src/.env",
        "src/node_modules/m.js",
        "public/a.exe",
        "src//x.vue",
    ],
)
def test_unsafe_paths(path):
    with pytest.raises(InvalidProject):
        check_path(path)


@pytest.mark.parametrize(
    "raw",
    [
        "```html\n" + HTML,
        "```html\n \n```",
        SAMPLES["html"][0] + "\n" + SAMPLES["html"][0],
    ],
)
def test_reject_unclosed_empty_or_duplicate(raw):
    with pytest.raises(InvalidProject):
        parser = FileStream("html")
        parser.feed(raw)
        parser.finish()


def test_validate_incomplete_projects():
    for files in [
        {k: v for k, v in VUE.items() if k != "src/pages/Home.vue"},
        VUE | {"package.json": "[]"},
        VUE | {"src/app.vue": "alias"},
        VUE | {"src/router/index.js": "createWebHistory()"},
    ]:
        with pytest.raises(InvalidProject):
            validate_project("vue_project", files)
    with pytest.raises(InvalidProject):
        validate_project("multi_file", MULTI | {"index.html": HTML})


@pytest.mark.parametrize(
    ("mode", "raw"),
    [
        ("html", HTML),
        ("vue_project", blocks(VUE) + "\nsrc/pages/NewPage.vue"),
        ("vue_project", blocks({"script.js": "console.log(1)\n"})),
        ("multi_file", "【仅回答】\n" + blocks(MULTI)),
        ("multi_file", "【仅回答】"),
    ],
)
def test_reject_ambiguous_output(mode, raw):
    parser = FileStream(mode)
    with pytest.raises(InvalidProject):
        parser.feed(raw)
        parser.finish()
        parser.answer()


def test_project_limits():
    with pytest.raises(InvalidProject):
        FileStream("html").feed("中" * 180_000)
    too_many = VUE | {f"src/{i}.js": "export {}" for i in range(23)}
    with pytest.raises(InvalidProject):
        validate_project("vue_project", too_many)


def test_fragmented_answer_marker():
    parser = FileStream("multi_file")
    events = []
    for char in " \n【仅回答】可以。\n建议用蓝色。":
        events.extend(parser.feed(char))
    events.extend(parser.finish())
    assert all(event["event"] == "answer_delta" for event in events)
    assert (
        "".join(event["text"] for event in events)
        == parser.answer()
        == "可以。\n建议用蓝色。"
    )


class CodeModel:
    def __init__(self):
        self.raw = SAMPLES["html"][0]
        self.finish = "stop"
        self.calls = []
        self.steps = []

    def bind_tools(self, tools):
        assert {t.name for t in tools} == {
            "readDir",
            "readFile",
            "writeFile",
            "modifyFile",
            "deleteFile",
            "exit",
        }
        return self

    def create_vue(self, files=VUE):
        self.steps = [
            (
                "生成页面",
                [
                    ("writeFile", {"relativeFilePath": path, "content": text})
                    for path, text in files.items()
                ],
            ),
            ("已生成页面。", [("exit", {})]),
        ]

    async def astream(self, messages):
        self.calls.append(list(messages))
        if self.steps:
            text, tools = self.steps.pop(0)
            yield AIMessageChunk(
                content=text,
                tool_calls=[
                    {"name": name, "args": args, "id": f"call_{len(self.calls)}_{i}"}
                    for i, (name, args) in enumerate(tools)
                ],
                response_metadata={"finish_reason": "tool_calls" if tools else "stop"},
            )
            return
        for i in range(0, len(self.raw), 9):
            yield AIMessageChunk(content=self.raw[i : i + 9])
        yield AIMessageChunk(
            content="", response_metadata={"finish_reason": self.finish}
        )


@pytest.fixture
async def model(app, request):
    app.state.codegen_model = CodeModel()
    if request.node.get_closest_marker("integration"):
        yield app.state.codegen_model
    else:
        async with FakeRedis(decode_responses=True) as redis:
            app.state.redis = redis
            yield app.state.codegen_model


@pytest.fixture(autouse=True)
def fake_build(monkeypatch):
    # Docker and npm have their own opt-in test; all other tests stay offline.
    monkeypatch.setattr(vue_builder, "build_vue", fake_vue_build)


async def new_app(client, mode="html"):
    r = await client.post("apps", json={"initPrompt": "示例网站", "codeGenType": mode})
    return "apps/" + str(r.json()["data"]["id"]) + "/code"


@pytest.fixture
async def owner(client):
    uid, headers = await signup(client, "gen_" + uuid4().hex)
    client.headers.update(headers)
    return uid


async def run(client, path, body=None):
    response = await client.post(path + "/generate", json=body or {})
    assert response.status_code == 200, response.text
    events = []
    for frame in response.text.strip().split("\r\n\r\n"):
        lines = frame.splitlines()
        if lines[0].startswith("event:"):
            events.append((lines[0][7:], json.loads(lines[1][6:])))
    return events


@pytest.mark.anyio
@pytest.mark.parametrize("app", ["sqlite", MYSQL], indirect=True)
async def test_generation_roundtrip(app, client, owner, model):
    for mode, (raw, expected) in SAMPLES.items():
        path = await new_app(client, mode)
        model.raw = raw
        if mode == "vue_project":
            model.create_vue()
        events = await run(client, path, {"baseVersion": None})
        assert events[0][0] == "start"
        assert events[-1][0] == "done", events[-1]
        version = events[-1][1]["version"]
        assert version["codeGenType"] == mode
        assert model.calls[-1][0].content == system_prompt(mode)
        data = (await client.get(path)).json()["data"]
        files = data["files"]
        assert files == expected
        assert data["dist"] == (DIST if mode == "vue_project" else None)
        if mode == "vue_project":
            kinds = [name for name, _ in events]
            assert "build_log" in kinds and "build_completed" in kinds
        history = (await client.get(path + "/versions")).json()["data"]
        assert history == {"items": [version], "total": 1}
        folder = (
            app.state.settings.workspace_root
            / str(owner)
            / path.split("/")[1]
            / "versions"
            / str(version["id"])
        )
        for name, text in files.items():
            assert (folder / name).read_bytes() == text.encode()
        if mode == "vue_project":
            for name, text in DIST.items():
                assert (folder / "dist" / name).read_bytes() == text.encode()


@pytest.mark.anyio
async def test_versions_and_vue_partial_edit(client, owner, model):
    path = await new_app(client, "vue_project")
    model.create_vue()
    first = (await run(client, path))[-1][1]["version"]["id"]
    change = {"src/pages/Home.vue": "<template>修改后</template>\n"}
    target = {"relativeFilePath": "src/pages/Home.vue"}
    model.steps = [
        ("", [("readDir", {})]),
        ("", [("readFile", target)]),
        (
            "",
            [
                (
                    "modifyFile",
                    {**target, "oldContent": "初始页", "newContent": "修改后"},
                )
            ],
        ),
        ("已更新主页。", [("exit", {})]),
    ]
    events = await run(client, path, {"message": "修改主页", "baseVersion": first})
    assert events[-1][0] == "done"
    assert "当前文件" not in json.loads(model.calls[-1][1].content)
    assert model.calls[-2][-1].content == VUE["src/pages/Home.vue"]
    assert model.calls[-2][-1].tool_call_id == "call_4_0"
    history = (await client.get(path.replace("/code", "/chat/history"))).json()
    assert "已更新主页。" in history["data"]["items"][-1]["answer"]
    assert (await client.get(path)).json()["data"]["files"] == VUE | change
    assert (await client.get(path, params={"version": first})).json()["data"][
        "files"
    ] == VUE
    assert (await run(client, path, {"baseVersion": first}))[-1][1]["code"] == 40900
    assert len(model.calls) == 6
    assert (await client.get(path + "/versions?size=1&page=2")).json()["data"]["items"][
        0
    ]["id"] == first


@pytest.mark.anyio
async def test_vue_recovers_invalid_exit_and_edit_and_deletes(client, owner, model):
    path = await new_app(client, "vue_project")
    home = "src/pages/Home.vue"
    extra = "src/unused.js"
    files = {name: text for name, text in VUE.items() if name != home}
    model.create_vue(files | {extra: "export default 1"})
    model.steps.extend(
        [
            ("", [("writeFile", {"relativeFilePath": home, "content": VUE[home]})]),
            ("完成", [("exit", {})]),
        ]
    )
    first = await run(client, path)
    assert first[-1][0] == "done"
    assert model.calls[2][-1].status == "error"
    assert "本地文件" in model.calls[2][-1].content
    target = {"relativeFilePath": home}
    unused = {"relativeFilePath": extra}
    model.steps = [
        ("", [("readFile", target), ("readFile", unused)]),
        (
            "",
            [
                ("deleteFile", unused),
                ("modifyFile", {**target, "oldContent": "不存在", "newContent": "新"}),
            ],
        ),
        ("", [("readFile", target)]),
        ("", [("modifyFile", {**target, "oldContent": "初始页", "newContent": "新"})]),
        ("完成", [("exit", {})]),
    ]
    events = await run(client, path, {"message": "更名并移除无用文件"})
    assert ("file_delete", {"path": extra}) in events
    assert events[-1][0] == "done"
    assert any(name == "tool_end" and not data["ok"] for name, data in events)
    assert (await client.get(path)).json()["data"]["files"] == VUE | {
        home: VUE[home].replace("初始页", "新")
    }
    assert extra in (await client.get(path + "?version=1")).json()["data"]["files"]


@pytest.mark.anyio
async def test_vue_other_owner_cannot_use_tools_or_read_files(client, owner, model):
    path = await new_app(client, "vue_project")
    model.create_vue()
    await run(client, path)
    _, headers = await signup(client, "another_user")
    client.headers.update(headers)
    assert (await client.post(path + "/generate", json={})).status_code == 404
    assert (await client.get(path + "?version=1")).status_code == 404
    assert len(model.calls) == 2
    other = await new_app(client, "vue_project")
    model.steps = [
        (
            "",
            [
                ("readFile", {"relativeFilePath": "src/pages/Home.vue", "appId": 1}),
                ("readFile", {"relativeFilePath": "src/pages/Home.vue"}),
                ("readDir", {"relativeDirPath": "../../1/1/versions/1"}),
                ("runShell", {}),
            ],
        ),
        ("没有文件。", []),
    ]
    events = await run(client, other)
    assert events[-1] == ("done", {"answer": "没有文件。", "version": None})
    assert all(m.status == "error" for m in model.calls[-1][-4:])
    assert "初始页" not in str(model.calls[-1])
    assert (await client.get(other + "/versions")).json()["data"]["total"] == 0


@pytest.mark.anyio
async def test_vue_no_publication_after_unresolved_failures_or_missing_exit(
    client, owner, model
):
    path = await new_app(client, "vue_project")
    model.create_vue()
    await run(client, path)
    extra = ("writeFile", {"relativeFilePath": "src/new.js", "content": "export {}"})
    model.steps = [("", [extra]), ("已写入", []), ("已完成", [])]
    assert (await run(client, path))[-1][0] == "error"
    model.steps = [
        ("", [extra, ("deleteFile", {"relativeFilePath": "src/App.vue"})]),
        *[("", [("exit", {})]) for _ in range(5)],
    ]
    assert (await run(client, path))[-1][0] == "error"
    assert (await client.get(path)).json()["data"]["files"] == VUE
    assert (await client.get(path + "/versions")).json()["data"]["total"] == 1
    history = (await client.get(path.replace("/code", "/chat/history"))).json()
    assert len(history["data"]["items"]) == 1


@pytest.mark.anyio
async def test_vue_cancel_after_writes_drops_draft(
    app, client, owner, model, monkeypatch
):
    path = await new_app(client, "vue_project")
    model.create_vue()
    stream = model.astream
    waiting = asyncio.Event()

    async def slow(messages):
        if len(messages) == 2:
            async for part in stream(messages):
                yield part
            return
        waiting.set()
        await asyncio.sleep(30)

    monkeypatch.setattr(model, "astream", slow)
    task = asyncio.create_task(run(client, path))
    await asyncio.wait_for(waiting.wait(), 3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert (await client.get(path)).json()["data"]["files"] == {}
    assert (await client.get(path + "/versions")).json()["data"]["total"] == 0
    assert not await app.state.redis.exists(Conversation(owner, 1).key + ":lock")


@pytest.mark.anyio
async def test_incomplete_and_answer_preserve_version(client, owner, model):
    path = await new_app(client, "multi_file")
    model.raw = SAMPLES["multi_file"][0]
    await run(client, path)
    model.finish = "length"
    assert (await run(client, path))[-1][0] == "error"
    model.finish = "stop"
    model.raw = blocks({"index.html": HTML})
    assert (await run(client, path))[-1][0] == "error"
    model.raw = "【仅回答】请选择标题"
    assert (await run(client, path))[-1] == (
        "done",
        {"version": None, "answer": "请选择标题"},
    )
    assert (await client.get(path)).json()["data"]["files"] == MULTI
    assert (await client.get(path + "/versions")).json()["data"]["total"] == 1


@pytest.mark.anyio
async def test_permissions_and_conflicts(client, app, owner, model):
    path = await new_app(client)
    assert (
        await client.post(path + "/generate", json={"userId": 99})
    ).status_code == 422
    async with Conversation(owner, 1).exclusive(app.state.redis, 10):
        assert (await run(client, path))[-1][1]["code"] == 40900
    version = (await run(client, path))[-1][1]["version"]["id"]
    other = await new_app(client)
    assert (await client.get(other, params={"version": version})).status_code == 404
    _, stranger = await signup(client, "outsider")
    for ext in ["", "/versions"]:
        assert (await client.get(path + ext, headers=stranger)).status_code == 404
    assert (
        await client.post(path + "/generate", json={}, headers=stranger)
    ).status_code == 404
    assert (await client.delete("apps/1")).status_code == 200
    assert (await client.get(path)).status_code == 404
    assert (await client.post(path + "/generate", json={})).status_code == 404
    assert len(model.calls) == 1


@pytest.mark.anyio
async def test_tampered_file_is_rejected(app, client, owner, model):
    path = await new_app(client)
    await run(client, path)
    await run(client, path)
    target = app.state.settings.workspace_root / "1/1/versions/2/index.html"
    target.write_text("altered")
    assert (await client.get(path)).status_code == 409
    assert (await run(client, path))[-1][0] == "error"
    assert (await client.get(path + "/versions")).json()["data"]["total"] == 2
    original = (await client.get(path + "?version=1")).json()["data"]
    assert original["files"] == {"index.html": HTML}
    assert len(model.calls) == 2


@pytest.mark.anyio
async def test_disconnect_does_not_publish(client, app, owner, model, monkeypatch):
    path = await new_app(client)
    started = asyncio.Event()

    async def slow(questions):
        yield AIMessageChunk(content="```html\n<html>")
        started.set()
        await asyncio.sleep(30)

    monkeypatch.setattr(model, "astream", slow)
    task = asyncio.create_task(client.post(path + "/generate", json={}))
    await asyncio.wait_for(started.wait(), 3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    async with app.state.sessions() as db:
        assert await db.scalar(select(Generation)) is None
    assert not await app.state.redis.exists(Conversation(owner, 1).key + ":lock")


@pytest.mark.anyio
async def test_write_error_rolls_back(app, client, owner, model, monkeypatch):
    path = await new_app(client)

    def fail(*args):
        raise OSError("private")

    monkeypatch.setattr("app.services.generation.write_version", fail)
    assert (await run(client, path))[-1][0] == "error"
    assert (await client.get(path)).json()["data"]["version"] is None


@pytest.mark.anyio
async def test_generation_unconfigured(client, owner):
    path = await new_app(client)
    assert (await client.post(path + "/generate", json={})).status_code == 503


@pytest.mark.anyio
@pytest.mark.parametrize(
    "reply,mode",
    [
        ("HTML", "html"),
        (" MULTI_FILE\n", "multi_file"),
        ("VUE_PROJECT", "vue_project"),
        ("unexpected", "multi_file"),
        (None, "multi_file"),
    ],
)
async def test_auto_route(client, app, owner, reply, mode):
    class Router:
        async def ainvoke(self, messages):
            assert "代码生成方案路由器" in messages[0].content
            assert messages[1].content == "多个页面的旅行手册"
            return AIMessage(content=reply, response_metadata={"finish_reason": "stop"})

    app.state.chat_model = Router() if reply else None
    response = await client.post(
        "apps", json={"initPrompt": "多个页面的旅行手册", "codeGenType": "auto"}
    )
    assert response.status_code == 201
    assert response.json()["data"]["codeGenType"] == mode


@pytest.mark.anyio
async def test_one_conversation_for_code_and_answers(client, owner, model):
    path = await new_app(client)
    history = path.removesuffix("/code") + "/chat/history"
    await run(client, path, {"message": "做一个旅行网站"})
    model.raw = "建议使用蓝色。"
    await run(client, path, {"message": "选什么颜色？"})
    model.raw = SAMPLES["html"][0]
    await run(client, path, {"message": "按你的建议改"})
    turns = (await client.get(history)).json()["data"]["items"]
    assert [t["question"] for t in turns] == [
        "做一个旅行网站",
        "选什么颜色？",
        "按你的建议改",
    ]
    assert "版本 #1" in turns[0]["answer"]
    assert turns[1]["answer"] == "建议使用蓝色。"
    assert "版本 #2" in turns[2]["answer"]
    assert (
        json.loads(model.calls[-1][1].content)["最近对话"][-1]["助手"]
        == "建议使用蓝色。"
    )
    assert (await client.get(path + "/versions")).json()["data"]["total"] == 2
    model.finish = "length"
    await run(client, path)
    assert (await client.get(history)).json()["data"]["items"] == turns


@pytest.mark.anyio
async def test_vue_build_failure_keeps_previous_version(
    client, owner, model, monkeypatch
):
    path = await new_app(client, "vue_project")
    model.create_vue()

    async def fail(settings, files, emit):
        emit({"event": "build_log", "phase": "build", "text": "vite build"})
        raise HTTPException(422, "Vue 编译失败，App.vue 语法错误")

    monkeypatch.setattr(vue_builder, "build_vue", fail)
    events = await run(client, path)
    assert events[-1][0] == "error"
    assert events[-1][1]["code"] == 42200
    assert "编译失败" in events[-1][1]["message"]
    assert ("build_log", {"phase": "build", "text": "vite build"}) in events
    data = (await client.get(path)).json()["data"]
    assert data["version"] is None and data["dist"] is None and data["files"] == {}
    assert (await client.get(path + "/versions")).json()["data"]["total"] == 0
    history = (await client.get(path.replace("/code", "/chat/history"))).json()
    assert history["data"]["items"] == []


@pytest.mark.anyio
async def test_vue_dist_tamper_blocks_only_preview(app, client, owner, model):
    path = await new_app(client, "vue_project")
    model.create_vue()
    version = (await run(client, path))[-1][1]["version"]["id"]
    async with app.state.sessions.begin() as db:
        row = await db.get(Generation, version)
        original = row.dist_manifest
        row.dist_manifest = None
    data = (await client.get(path)).json()["data"]
    assert data["dist"] is None and data["buildError"] is None
    assert data["files"] == VUE
    async with app.state.sessions.begin() as db:
        (await db.get(Generation, version)).dist_manifest = original
    folder = (
        app.state.settings.workspace_root
        / str(owner)
        / path.split("/")[1]
        / "versions"
        / str(version)
        / "dist"
    )
    (folder / "index.html").write_text("<html></html>")
    data = (await client.get(path)).json()["data"]
    assert data["dist"] is None
    assert "构建产物" in data["buildError"]
    assert data["files"] == VUE


@pytest.mark.anyio
async def test_manual_edit_saves_new_version_and_zip_download(client, owner, model):
    path = await new_app(client)
    first = (await run(client, path))[-1][1]["version"]["id"]
    edited = HTML.replace("测试 🐳", "手动编辑 🐳")
    response = await client.put(
        path + "/file",
        json={"baseVersion": first, "path": "index.html", "content": edited},
    )
    assert response.status_code == 200, response.text
    version = response.json()["data"]
    assert version["id"] > first
    assert version["model"] == "manual"
    assert version["instruction"] == "手动编辑 index.html"
    data = (await client.get(path)).json()["data"]
    assert data["version"]["id"] == version["id"]
    assert data["files"] == {"index.html": edited}
    old = (await client.get(path, params={"version": first})).json()["data"]
    assert old["files"] == {"index.html": HTML}
    history = (await client.get(path.replace("/code", "/chat/history"))).json()
    assert history["data"]["items"][-1]["question"] == "手动编辑 index.html"
    assert "版本 #" in history["data"]["items"][-1]["answer"]

    download = await client.get(path + "/download")
    assert download.status_code == 200
    assert download.headers["content-type"] == "application/zip"
    assert "filename*=UTF-8''" in download.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(download.content)) as archive:
        assert archive.namelist() == ["index.html"]
        assert archive.read("index.html").decode() == edited
    old_zip = await client.get(path + "/download", params={"version": first})
    with zipfile.ZipFile(io.BytesIO(old_zip.content)) as archive:
        assert archive.read("index.html").decode() == HTML


@pytest.mark.anyio
async def test_manual_edit_rejects_invalid_stale_and_foreign_requests(
    client, owner, model
):
    path = await new_app(client)
    first = (await run(client, path))[-1][1]["version"]["id"]
    missing = await client.put(
        path + "/file",
        json={"baseVersion": first, "path": "missing.html", "content": HTML},
    )
    assert missing.status_code == 404
    invalid = await client.put(
        path + "/file",
        json={"baseVersion": first, "path": "index.html", "content": "<html>broken"},
    )
    assert invalid.status_code == 422
    saved = await client.put(
        path + "/file",
        json={
            "baseVersion": first,
            "path": "index.html",
            "content": HTML + "<!-- x -->",
        },
    )
    assert saved.status_code == 200
    latest = saved.json()["data"]["id"]
    stale = await client.put(
        path + "/file",
        json={"baseVersion": first, "path": "index.html", "content": HTML},
    )
    assert stale.status_code == 409
    _, other = await signup(client, "manual_edit_other")
    foreign = await client.put(
        path + "/file",
        json={"baseVersion": latest, "path": "index.html", "content": HTML},
        headers=other,
    )
    assert foreign.status_code == 404
    versions = (await client.get(path + "/versions")).json()["data"]
    assert versions["total"] == 2


@pytest.mark.anyio
async def test_vue_manual_edit_rebuilds_dist_and_download_includes_it(
    client, owner, model, monkeypatch
):
    path = await new_app(client, "vue_project")
    model.create_vue()
    first = (await run(client, path))[-1][1]["version"]["id"]
    builds = []

    async def tracked(settings, files, emit):
        builds.append(dict(files))
        return await fake_vue_build(settings, files, emit)

    monkeypatch.setattr(vue_builder, "build_vue", tracked)
    home = "src/pages/Home.vue"
    changed = "<template>手动页面</template>\n"
    response = await client.put(
        path + "/file",
        json={"baseVersion": first, "path": home, "content": changed},
    )
    assert response.status_code == 200, response.text
    latest = response.json()["data"]["id"]
    assert len(builds) == 1 and builds[0][home] == changed
    data = (await client.get(path)).json()["data"]
    assert data["files"] == VUE | {home: changed}
    assert data["dist"] == DIST
    download = await client.get(path + "/download")
    with zipfile.ZipFile(io.BytesIO(download.content)) as archive:
        assert home in archive.namelist()
        assert archive.read(home).decode() == changed
        assert "dist/index.html" in archive.namelist()
        assert archive.read("dist/index.html").decode() == DIST["index.html"]

    async def fail(settings, files, emit):
        raise HTTPException(422, "Vue 编译失败，App.vue 语法错误")

    monkeypatch.setattr(vue_builder, "build_vue", fail)
    failed = await client.put(
        path + "/file",
        json={
            "baseVersion": latest,
            "path": home,
            "content": "<template>再次</template>\n",
        },
    )
    assert failed.status_code == 422
    assert "编译失败" in failed.json()["message"]
    assert (await client.get(path + "/versions")).json()["data"]["total"] == 2
    assert (await client.get(path)).json()["data"]["files"][home] == changed
    history = (await client.get(path.replace("/code", "/chat/history"))).json()
    assert len(history["data"]["items"]) == 2


@pytest.mark.anyio
async def test_download_requires_version_and_owner(client, owner, model):
    path = await new_app(client)
    assert (await client.get(path + "/download")).status_code == 404
    await run(client, path)
    _, other = await signup(client, "download_other")
    assert (await client.get(path + "/download", headers=other)).status_code == 404
    assert (
        await client.get(path + "/download", params={"version": 99999})
    ).status_code == 404
