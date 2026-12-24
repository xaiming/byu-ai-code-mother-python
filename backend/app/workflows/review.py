import json
from collections.abc import Callable
from contextlib import aclosing

from fastapi import HTTPException
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import ValidationError

from app.ai.codegen import PROMPTS
from app.ai.models import generate
from app.workflows.state import QualityResult, Services


async def ask(
    services: Services,
    task: str,
    data: dict,
    timeout: int,
    on_text: Callable[[str], None] | None = None,
) -> str:
    prompt = (PROMPTS / f"workflow-{task}.txt").read_text(encoding="utf-8")
    messages = [
        SystemMessage(content=prompt),
        HumanMessage(content=json.dumps(data, ensure_ascii=False)),
    ]
    await services.charge()
    parts = []
    async with aclosing(
        generate(services.chat, messages, on_text is not None, timeout)
    ) as stream:
        async for text in stream:
            parts.append(text)
            if on_text:
                on_text(text)
    reply = "".join(parts).strip()
    if not reply:
        raise HTTPException(502, "工作流节点未收到有效回复")
    if reply.startswith("```json") and reply.endswith("```"):
        reply = reply[7:-3].strip()
    return reply


async def review(
    services: Services, prompt: str, files: dict[str, str]
) -> QualityResult:
    reply = await ask(
        services,
        "quality",
        {"需求": prompt, "文件": files},
        services.settings.chat_timeout_seconds,
    )
    try:
        result = QualityResult.model_validate_json(reply)
    except ValidationError:
        raise HTTPException(502, "质检服务返回格式错误，无法确认代码质量") from None
    if result.is_valid == bool(result.errors):
        raise HTTPException(502, "质检结论与错误列表不一致")
    return result
