import json

import pytest
from langchain_core.messages import AIMessageChunk, HumanMessage
from pydantic import ValidationError

from app.ai.code_parser import MAX_BYTES, InvalidProject
from app.ai.file_tools import Workspace
from app.ai.models import build_model
from app.ai.tool_loop import ToolLoop, completed_reply
from app.core.config import Settings
from tests.provider import local_provider


def test_isolated_tool_permissions_and_exact_replacement():
    source = {"src/文案.js": "aaa\r\n第二行"}
    left, right = Workspace(source), Workspace(source)
    target = {"relativeFilePath": "src/文案.js"}
    for key in ("appId", "userId", "root", "version"):
        with pytest.raises(ValidationError):
            left.tools["readFile"].invoke({**target, key: "1"})
    for name, options in [
        ("deleteFile", {}),
        ("writeFile", {"content": "新"}),
        ("modifyFile", {"oldContent": "第二行", "newContent": ""}),
    ]:
        with pytest.raises(InvalidProject, match="readFile"):
            left.tools[name].invoke({**target, **options})
    assert left.list_files("src/") == "src/文案.js"
    for old in ("", "a", "aa", "不存在"):
        left.read_file("src/文案.js")
        with pytest.raises(InvalidProject, match="唯一"):
            left.modify("src/文案.js", old, "x")
    left.read_file("src/文案.js")
    left.modify("src/文案.js", "第二行", "")
    assert left.files == {"src/文案.js": "aaa\r\n"}
    left.delete("src/文案.js")
    assert not left.files and source == right.files
    assert right.read_file("src/文案.js") == "aaa\r\n第二行"


@pytest.mark.parametrize(
    "path",
    [
        "../1/2/versions/3/index.html",
        "D:/x.js",
        "src/.env",
        "src/../other.js",
        "src/CON.js",
        "src/node_modules/foo.js",
        "src/Pages/a.js",
        "src/pages/a.vue/child.js",
        "src/pages/A.vue",
        "style.css",
        "public/evil.exe",
    ],
)
def test_invalid_operations_never_change_snapshot(path):
    source = {"src/pages/a.vue": "original"}
    w = Workspace(source)
    for operation in (w.list_files, w.read_file, w.delete):
        with pytest.raises(InvalidProject):
            operation(path)
    with pytest.raises(InvalidProject):
        w.write(path, "blocked")
    assert source == w.files == {"src/pages/a.vue": "original"}


def test_tool_limits():
    w = Workspace({})
    for invalid in ("", " ", "x\x00", "中" * (MAX_BYTES // 3 + 1)):
        with pytest.raises(InvalidProject):
            w.write("src/a.js", invalid)
    assert w.files == {}
    for i in range(29):
        w.write(f"src/{i}.js", "x")
    with pytest.raises(InvalidProject):
        w.write("src/more.js", "x")
    assert len(w.files) == 29


@pytest.mark.parametrize(
    "finish,args",
    [
        ("length", "{}"),
        ("tool_calls", '{"relativeFilePath":"src/a.js","content":"oops'),
    ],
)
def test_never_execute_partial_arguments(finish, args):
    part = AIMessageChunk(
        content="",
        tool_call_chunks=[{"index": 0, "name": "writeFile", "id": "a", "args": args}],
        response_metadata={"finish_reason": finish},
    )
    with pytest.raises(InvalidProject):
        completed_reply([part])


@pytest.mark.anyio
async def test_real_langchain_stream_and_tool_replies():
    def stream(round_number):
        if round_number == 2:
            yield "这是首页。", "stop"
            return
        yield {"role": "assistant", "content": ""}, None
        for i, (name, parts) in enumerate(
            [
                ("readDir", ["{}"]),
                ("readFile", ['{"relativeFile', 'Path":"src/App.vue"}']),
            ]
        ):
            for j, part in enumerate(parts):
                call = {"index": i, "function": {"arguments": part}}
                if j == 0:
                    call.update(id=f"call_{i}", type="function")
                    call["function"]["name"] = name
                yield {"tool_calls": [call]}, None
        yield {}, "tool_calls"

    with local_provider(stream) as (url, requests):
        model = build_model(
            Settings(
                _env_file=None,
                deepseek_api_key="local-test-token",
                deepseek_base_url=url,
            ),
            codegen=True,
        )
        loop = ToolLoop({"src/App.vue": "<template>首页</template>"})
        events = [
            e async for e in loop.run(model, [HumanMessage(content="介绍一下")], 10)
        ]
        assert loop.answer == "这是首页。"
        assert [e["name"] for e in events if e["event"] == "tool_end"] == [
            "readDir",
            "readFile",
        ]
        assert "首页" not in json.dumps(events[:-1], ensure_ascii=False)
        functions = {t["function"]["name"]: t["function"] for t in requests[0]["tools"]}
        assert set(functions) == set(loop.workspace.tools)
        assert set(functions["readFile"]["parameters"]["properties"]) == {
            "relativeFilePath"
        }
        sent = requests[1]["messages"]
        assert [m["role"] for m in sent] == ["user", "assistant", "tool", "tool"]
        assert [m["tool_call_id"] for m in sent[-2:]] == ["call_0", "call_1"]
        assert sent[-1]["content"] == "<template>首页</template>"
