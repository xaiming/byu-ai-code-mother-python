import json
from collections.abc import Callable
from contextlib import aclosing
from typing import Annotated

from fastapi import HTTPException
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.ai.codegen import PROMPTS
from app.ai.models import generate
from app.workflows.state import ImageResource, QualityResult, Services

# A curated, searchable URL index. No model-provided URLs are fetched server-side.
PHOTOS = {
    "书籍": "1497633762265-9d179a990aa6",
    "咖啡": "1447933601403-0c6688de566e",
    "电脑": "1496181133206-80ce9b88a853",
    "办公室": "1497366811353-6870744d04b2",
    "森林": "1441974231531-c6227db76b6e",
    "山景": "1470770841072-f978cf4d019e",
    "海滩": "1507525428034-b723cf961d3e",
    "樱花": "1522383225653-ed111181a951",
    "美食": "1512621776951-a57141f2eefd",
    "城市": "1480714378408-67cf0d13bc1b",
    "运动": "1538805060514-97d9cc17730c",
    "狗": "1552053831-71594a27632d",
    "猫": "1514888286974-6c03e2ca1dba",
}


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    tags: list[Annotated[str, Field(max_length=32)]] = Field(max_length=5)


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


async def collect(services: Services, prompt: str) -> list[ImageResource]:
    text = await ask(services, "images", {"需求": prompt, "素材目录": list(PHOTOS)}, 15)
    tags = Selection.model_validate_json(text).tags
    return [
        ImageResource(
            category="photo",
            description=tag,
            url=f"https://images.unsplash.com/photo-{PHOTOS[tag]}?w=1200&fit=max&q=80",
        )
        for tag in dict.fromkeys(tags)
        if tag in PHOTOS
    ]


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
