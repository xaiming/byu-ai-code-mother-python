"""Shared generation with no storage or publication side effects."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import aclosing

from langchain_core.messages import BaseMessage
from langchain_openai import ChatOpenAI

from app.ai.code_parser import FileStream
from app.ai.models import generate
from app.ai.tool_loop import ToolLoop
from app.schemas import CodeType


class Draft:
    def __init__(self, mode: CodeType, original: dict[str, str]):
        self.mode = mode
        self.files = original
        self.answer: str | None = None
        self.summary = ""

    async def run(
        self,
        model: ChatOpenAI,
        context: list[BaseMessage],
        timeout: int,
        before_call: Callable[[], Awaitable[None]] | None = None,
        on_file: Callable[[dict[str, str]], Awaitable[str]] | None = None,
        resume_base: dict[str, str] | None = None,
    ) -> AsyncIterator[dict]:
        if self.mode == "vue_project":
            loop = ToolLoop(self.files)
            if resume_base is not None:
                loop.workspace.original = resume_base
            async with aclosing(
                loop.run(model, context, timeout, before_call, on_file)
            ) as output:
                async for event in output:
                    yield event
            self.files = loop.workspace.files
            self.answer = loop.answer
            self.summary = loop.summary
            return
        if before_call:
            await before_call()
        parser = FileStream(self.mode)
        async with aclosing(generate(model, context, True, timeout)) as output:
            async for text in output:
                for event in parser.feed(text):
                    yield event
        for event in parser.finish():
            yield event
        self.answer = parser.answer()
        self.files = parser.files
