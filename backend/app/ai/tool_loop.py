"""Drive Vue generation with LangChain tool calls and one unpublished draft."""

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import aclosing

from langchain_core.messages import (
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    ToolMessage,
    message_chunk_to_message,
)
from langchain_openai import ChatOpenAI
from pydantic import ValidationError

from app.ai.code_parser import MAX_BYTES, InvalidProject
from app.ai.file_tools import Workspace
from app.ai.models import model_request

MAX_ROUNDS = 40
MAX_CALLS = 96
MAX_FAILURES = 6
MUTATIONS = {"writeFile", "modifyFile", "deleteFile"}


def file_events(path: str, files: dict[str, str]):
    if path not in files:
        yield {"event": "file_delete", "path": path}
        return
    yield {"event": "file_start", "path": path}
    text = files[path]
    for start in range(0, len(text), 4096):
        yield {"event": "file_delta", "path": path, "text": text[start : start + 4096]}
    yield {"event": "file_end", "path": path}


def completed_reply(chunks: list[AIMessageChunk]):
    if not chunks:
        raise InvalidProject("模型没有返回内容")
    merged = chunks[0] + chunks[1:]
    reply = message_chunk_to_message(merged)
    finish = reply.response_metadata.get("finish_reason")
    if finish not in {"stop", "tool_calls"} or (
        finish == "tool_calls" and not merged.tool_call_chunks
    ):
        raise InvalidProject("模型回复未完整结束，请缩小本次修改范围")
    ids = set()
    for call in merged.tool_call_chunks:
        if not call["id"] or call["id"] in ids or not call["name"]:
            raise InvalidProject("模型返回的工具调用标识无效")
        ids.add(call["id"])
        # LangChain can infer partial JSON for display. Never execute a repaired
        # fragment (e.g. an unfinished writeFile string) as a complete call.
        try:
            args = json.loads(call["args"] or "{}")
            json.dumps(args, ensure_ascii=False).encode()
            if not isinstance(args, dict):
                raise ValueError
        except (ValueError, RecursionError):
            raise InvalidProject("工具参数不是完整的 JSON 对象") from None
    if reply.invalid_tool_calls or len(reply.tool_calls) != len(ids):
        raise InvalidProject("模型返回的工具参数无效")
    return reply


class ToolLoop:
    def __init__(self, original: dict[str, str], *, read_only: bool = False):
        self.workspace = Workspace(original)
        if read_only:
            self.workspace.tools = {
                k: self.workspace.tools[k] for k in ("readDir", "readFile")
            }
        self.answer: str | None = None
        self.summary = ""
        self.failures = 0
        self.unresolved: set[str] = set()

    def execute(self, name: str, args: dict, single: bool) -> tuple[bool, str]:
        tools = self.workspace.tools
        try:
            if name not in tools:
                raise InvalidProject("未知工具，请使用已注册的文件工具")
            if name == "exit":
                if not single:
                    raise InvalidProject("请等待其他工具返回后单独调用 exit")
                if self.unresolved:
                    raise InvalidProject("仍有未完成的文件操作，请先修正失败的修改")
            # Validate the raw object before LangChain interprets any reserved
            # fields such as "type" as an invocation envelope.
            tools[name].get_input_schema().model_validate(args)
            result = tools[name].invoke(args)
        except ValidationError:
            error = "参数不符合工具定义，请检查字段名称和类型"
        except InvalidProject as exc:
            error = str(exc)
        else:
            if name in MUTATIONS:
                self.unresolved.discard(args["relativeFilePath"])
                self.unresolved.discard("")
            return True, result

        self.failures += 1
        if name in MUTATIONS:
            path = args.get("relativeFilePath")
            # A failed edit on an existing file must be repaired on that file.
            self.unresolved.add(
                path if isinstance(path, str) and path in self.workspace.files else ""
            )
        return False, error

    async def run(
        self,
        model: ChatOpenAI,
        context: list[BaseMessage],
        timeout: int,
        before_call: Callable[[], Awaitable[None]] | None = None,
        on_file: Callable[[dict[str, str]], Awaitable[str]] | None = None,
    ) -> AsyncIterator[dict]:
        tools = self.workspace.tools
        bound = model.bind_tools(list(tools.values()))
        messages = list(context)
        calls = size = 0
        reminded = False
        async with model_request(timeout):
            for _ in range(MAX_ROUNDS):
                if before_call:
                    await before_call()
                chunks = []
                async with aclosing(bound.astream(messages)) as stream:
                    async for chunk in stream:
                        chunks.append(chunk)
                        size += len(chunk.text.encode())
                        for part in chunk.tool_call_chunks:
                            size += len((part["args"] or "").encode())
                            if part["name"] in tools:
                                yield {"event": "tool_start", "name": part["name"]}
                        if size > 2 * MAX_BYTES:
                            raise InvalidProject("本轮工具输出超过大小限制")
                        if chunk.text:
                            yield {"event": "answer_delta", "text": chunk.text}
                reply = completed_reply(chunks)
                messages.append(reply)
                text = reply.text.strip().removeprefix("【仅回答】").strip()
                if not reply.tool_calls:
                    if (
                        self.workspace.files == self.workspace.original
                        and text
                        and not self.unresolved
                    ):
                        self.answer = text
                        return
                    if reminded:
                        raise InvalidProject("工具流程未完成，未保存本次修改")
                    reminded = True
                    messages.append(
                        HumanMessage(
                            content="请修复失败操作，完成修改后单独调用 exit。"
                        )
                    )
                    continue

                calls += len(reply.tool_calls)
                if calls > MAX_CALLS:
                    raise InvalidProject("工具调用次数超出限制，未保存本次修改")
                for call in reply.tool_calls:
                    name, args = call["name"], call["args"]
                    ok, result = self.execute(name, args, len(reply.tool_calls) == 1)
                    messages.append(
                        ToolMessage(
                            content=result,
                            tool_call_id=call["id"],
                            status="success" if ok else "error",
                        )
                    )
                    path = args.get("relativeFilePath", args.get("relativeDirPath", ""))
                    if ok and name in MUTATIONS:
                        if on_file:
                            await on_file(self.workspace.files)
                        for event in file_events(path, self.workspace.files):
                            yield event
                    yield {
                        "event": "tool_end",
                        "name": name if name in tools else "unknown",
                        "ok": ok,
                        "path": path if ok else "",
                        "message": "" if ok else result,
                    }
                    if self.failures >= MAX_FAILURES:
                        raise InvalidProject("工具多次失败，未保存本次修改。" + result)
                    if ok and name == "exit":
                        self.summary = text
                        return
            raise InvalidProject("工具调用轮数超出限制，未保存本次修改")
