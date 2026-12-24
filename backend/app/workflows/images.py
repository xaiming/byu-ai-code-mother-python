"""Stage 9: image planning, independent collector subgraphs and aggregation.

The four branches share no mutable objects. Each branch only writes its own
result and error channel, so one failure or timeout cannot overwrite another
branch's images.
"""

import asyncio
import base64
import hashlib
import html
import inspect
import logging
from typing import Annotated, NotRequired, TypedDict

from fastapi import HTTPException
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
)

from app.workflows.review import ask
from app.workflows.state import ImageResource, Services, WorkflowState

logger = logging.getLogger(__name__)
MAX_IMAGES = 8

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
PHOTO_HINTS = {
    "书": "书籍",
    "book": "书籍",
    "阅读": "书籍",
    "coffee": "咖啡",
    "饮品": "咖啡",
    "tech": "电脑",
    "code": "电脑",
    "编程": "电脑",
    "work": "办公室",
    "办公": "办公室",
    "forest": "森林",
    "树": "森林",
    "mountain": "山景",
    "旅行": "山景",
    "徒步": "山景",
    "beach": "海滩",
    "海": "海滩",
    "沙滩": "海滩",
    "sakura": "樱花",
    "花": "樱花",
    "food": "美食",
    "餐": "美食",
    "city": "城市",
    "建筑": "城市",
    "sport": "运动",
    "健身": "运动",
    "dog": "狗",
    "cat": "猫",
}

ImageQuery = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
]
DiagramLabel = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)
]
ImageText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)
]


class ContentImageTask(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    query: ImageQuery


class IllustrationTask(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    query: ImageQuery


class DiagramTask(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    description: ImageText
    labels: Annotated[list[DiagramLabel], Field(min_length=2, max_length=5)]


class LogoTask(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8)
    ]
    description: ImageText


class ImagePlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    content_image_tasks: list[ContentImageTask] = Field(
        default_factory=list, max_length=3
    )
    illustration_tasks: list[IllustrationTask] = Field(
        default_factory=list, max_length=2
    )
    diagram_tasks: list[DiagramTask] = Field(default_factory=list, max_length=1)
    logo_tasks: list[LogoTask] = Field(default_factory=list, max_length=1)


def plan_task_count(plan: dict | None) -> int:
    if not plan:
        return 0
    return sum(
        len(plan.get(field) or [])
        for field in (
            "content_image_tasks",
            "illustration_tasks",
            "diagram_tasks",
            "logo_tasks",
        )
    )


def match_photo_tag(query: str) -> str | None:
    text = query.strip()
    if not text:
        return None
    if text in PHOTOS:
        return text
    for tag in PHOTOS:
        if tag in text or text in tag:
            return tag
    lower = text.lower()
    for hint, tag in PHOTO_HINTS.items():
        if hint in text or hint in lower:
            return tag
    return None


def photo_url(tag: str) -> str:
    return f"https://images.unsplash.com/photo-{PHOTOS[tag]}?w=1200&fit=max&q=80"


def collect_content_images(plan: ImagePlan) -> list[ImageResource]:
    result: list[ImageResource] = []
    seen: set[str] = set()
    for task in plan.content_image_tasks:
        tag = match_photo_tag(task.query)
        if tag is None or tag in seen:
            continue
        seen.add(tag)
        result.append(
            ImageResource(category="content", description=tag, url=photo_url(tag))
        )
    return result


PALETTES = (
    ("#4f46e5", "#06b6d4", "#eef2ff"),
    ("#db2777", "#f59e0b", "#fff7ed"),
    ("#0f766e", "#84cc16", "#ecfdf5"),
    ("#7c3aed", "#ec4899", "#faf5ff"),
)


def _palette(seed: str) -> tuple[str, str, str]:
    index = hashlib.sha256(seed.encode("utf-8")).digest()[0] % len(PALETTES)
    return PALETTES[index]


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _svg_url(svg: str) -> str:
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode(
        "ascii"
    )


def _illustration_svg(query: str) -> str:
    primary, accent, soft = _palette("illustration:" + query)
    title = html.escape(_clip(query, 40), quote=True)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 400" role="img" '
        f'aria-label="{title} 插画"><title>{title} · 插画</title>'
        '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0" stop-color="{primary}"/>'
        f'<stop offset="1" stop-color="{accent}"/></linearGradient></defs>'
        f'<rect width="640" height="400" rx="28" fill="{soft}"/>'
        f'<circle cx="498" cy="104" r="142" fill="url(#g)" opacity=".28"/>'
        f'<circle cx="112" cy="318" r="76" fill="{accent}" opacity=".22"/>'
        '<rect x="108" y="72" width="236" height="180" rx="20" fill="#ffffff" '
        'opacity=".9"/>'
        f'<rect x="128" y="94" width="196" height="18" rx="9" fill="{primary}" '
        'opacity=".75"/>'
        '<rect x="128" y="126" width="134" height="12" rx="6" fill="#94a3b8" '
        'opacity=".55"/>'
        '<rect x="128" y="150" width="168" height="12" rx="6" fill="#94a3b8" '
        'opacity=".4"/>'
        '<rect x="128" y="186" width="88" height="34" rx="17" fill="url(#g)"/>'
        '<rect x="392" y="136" width="142" height="142" rx="28" fill="url(#g)" '
        'opacity=".85"/>'
        '<path d="M418 238l42-58 34 38 22-24 34 44z" fill="#ffffff" opacity=".85"/>'
        '<circle cx="484" cy="174" r="14" fill="#ffffff" opacity=".9"/>'
        '<text x="48" y="374" font-family="sans-serif" font-size="18" '
        f'fill="#475569">{title}</text></svg>'
    )


def _diagram_svg(task: DiagramTask) -> str:
    primary, accent, soft = _palette("diagram:" + task.description)
    labels = [_clip(label, 10) for label in task.labels]
    count = len(labels)
    margin, gap, height, top = 36, 24, 76, 150
    box = min(150, (860 - 2 * margin - gap * (count - 1)) // count)
    left = (860 - (count * box + gap * (count - 1))) // 2
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 860 360" '
        'role="img" aria-label="流程图示意">',
        f'<rect width="860" height="360" rx="28" fill="{soft}"/>',
        '<text x="430" y="62" text-anchor="middle" font-size="24" '
        'font-weight="600" fill="#0f172a">'
        f"{html.escape(_clip(task.description, 36))}</text>",
    ]
    for index, label in enumerate(labels):
        x = left + index * (box + gap)
        mid = top + height / 2
        parts.extend(
            [
                f'<rect x="{x}" y="{top}" width="{box}" height="{height}" rx="16" '
                f'fill="#ffffff" stroke="{primary}" stroke-width="2"/>',
                f'<text x="{x + box / 2}" y="{mid}" text-anchor="middle" '
                'dominant-baseline="middle" font-size="18" fill="#1e293b">'
                f"{html.escape(label)}</text>",
            ]
        )
        if index < count - 1:
            start, end = x + box + 3, x + box + gap - 4
            parts.extend(
                [
                    f'<line x1="{start}" y1="{mid}" x2="{end}" y2="{mid}" '
                    f'stroke="{accent}" stroke-width="3"/>',
                    f'<path d="M{end} {mid} l-8 -6 v12 z" fill="{accent}"/>',
                ]
            )
    parts.append(
        '<text x="430" y="318" text-anchor="middle" font-size="16" '
        f'fill="#64748b">流程示意 · {count} 个步骤</text></svg>'
    )
    return "".join(parts)


def _logo_svg(task: LogoTask) -> str:
    primary, accent, _ = _palette("logo:" + task.name + task.description)
    name = task.name.strip()
    if name.isascii():
        initials = "".join(word[0] for word in name.split() if word)
        monogram = (initials[:2] or name[:2]).upper()
    else:
        monogram = name[:2]
    size = 76 if len(monogram) <= 1 else 64
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" role="img" '
        f'aria-label="{html.escape(name, quote=True)} 标志">'
        f"<title>{html.escape(name)}</title>"
        '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0" stop-color="{primary}"/>'
        f'<stop offset="1" stop-color="{accent}"/></linearGradient></defs>'
        '<rect width="256" height="256" rx="56" fill="url(#g)"/>'
        '<circle cx="128" cy="128" r="104" fill="none" stroke="#ffffff" '
        'stroke-width="4" opacity=".38"/>'
        f'<text x="128" y="132" text-anchor="middle" dominant-baseline="middle" '
        f'font-size="{size}" font-weight="700" fill="#ffffff">'
        f"{html.escape(monogram)}</text></svg>"
    )


def collect_illustrations(plan: ImagePlan) -> list[ImageResource]:
    result: list[ImageResource] = []
    seen: set[str] = set()
    for task in plan.illustration_tasks:
        key = task.query.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(
            ImageResource(
                category="illustration",
                description=task.query,
                url=_svg_url(_illustration_svg(task.query)),
            )
        )
    return result


def collect_diagrams(plan: ImagePlan) -> list[ImageResource]:
    return [
        ImageResource(
            category="architecture",
            description=task.description,
            url=_svg_url(_diagram_svg(task)),
        )
        for task in plan.diagram_tasks
    ]


def collect_logos(plan: ImagePlan) -> list[ImageResource]:
    return [
        ImageResource(
            category="logo",
            description=task.name,
            url=_svg_url(_logo_svg(task)),
        )
        for task in plan.logo_tasks
    ]


async def plan_images(services: Services, prompt: str) -> ImagePlan:
    text = await ask(
        services,
        "image-plan",
        {"需求": prompt, "素材目录": list(PHOTOS)},
        20,
    )
    return ImagePlan.model_validate_json(text)


async def image_plan(state: WorkflowState, services: Services) -> dict:
    try:
        plan = await plan_images(services, state["original_prompt"])
    except (HTTPException, ValidationError):
        return {
            "image_plan": None,
            "warnings": [*state["warnings"], "图片素材规划失败，继续使用原始需求"],
        }
    return {"image_plan": plan.model_dump(mode="json")}


async def image_aggregator(state: WorkflowState, services: Services) -> dict:
    images: list[ImageResource] = []
    seen: set[str] = set()
    for field in ("content_images", "illustrations", "diagrams", "logos"):
        for item in state.get(field) or []:
            url = item.get("url") if isinstance(item, dict) else None
            if not url or url in seen:
                continue
            seen.add(url)
            images.append(item)
    warnings = list(state.get("warnings") or [])
    for field in (
        "content_error",
        "illustration_error",
        "diagram_error",
        "logo_error",
    ):
        message = state.get(field)
        if message:
            warnings.append(message)
    return {"image_list": images[:MAX_IMAGES], "warnings": warnings}


class ImageBranchState(TypedDict):
    image_plan: NotRequired[dict]
    content_images: NotRequired[list[ImageResource]]
    illustrations: NotRequired[list[ImageResource]]
    diagrams: NotRequired[list[ImageResource]]
    logos: NotRequired[list[ImageResource]]
    content_error: NotRequired[str | None]
    illustration_error: NotRequired[str | None]
    diagram_error: NotRequired[str | None]
    logo_error: NotRequired[str | None]


async def _maybe_await(value):
    if inspect.isawaitable(value):
        return await value
    return value


async def _content_image_step(
    state: ImageBranchState, runtime: Runtime[Services]
) -> dict:
    plan = ImagePlan.model_validate(state.get("image_plan") or {})
    return {"content_images": await _maybe_await(collect_content_images(plan))}


async def _illustration_step(
    state: ImageBranchState, runtime: Runtime[Services]
) -> dict:
    plan = ImagePlan.model_validate(state.get("image_plan") or {})
    return {"illustrations": await _maybe_await(collect_illustrations(plan))}


async def _diagram_step(state: ImageBranchState, runtime: Runtime[Services]) -> dict:
    plan = ImagePlan.model_validate(state.get("image_plan") or {})
    return {"diagrams": await _maybe_await(collect_diagrams(plan))}


async def _logo_step(state: ImageBranchState, runtime: Runtime[Services]) -> dict:
    plan = ImagePlan.model_validate(state.get("image_plan") or {})
    return {"logos": await _maybe_await(collect_logos(plan))}


def _compile_subgraph(step):
    graph = StateGraph(ImageBranchState, context_schema=Services)
    graph.add_node(step.__name__, step)
    graph.add_edge(START, step.__name__)
    graph.add_edge(step.__name__, END)
    return graph.compile()


def build_content_image_subgraph():
    return _compile_subgraph(_content_image_step)


def build_illustration_subgraph():
    return _compile_subgraph(_illustration_step)


def build_diagram_subgraph():
    return _compile_subgraph(_diagram_step)


def build_logo_subgraph():
    return _compile_subgraph(_logo_step)


CONTENT_IMAGE_SUBGRAPH = build_content_image_subgraph()
ILLUSTRATION_SUBGRAPH = build_illustration_subgraph()
DIAGRAM_SUBGRAPH = build_diagram_subgraph()
LOGO_SUBGRAPH = build_logo_subgraph()


async def _invoke_subgraph(graph, field: str, state, services):
    result = await graph.ainvoke(
        {"image_plan": state.get("image_plan")}, context=services
    )
    return result.get(field) or []


async def _guarded(
    name: str,
    label: str,
    output: str,
    error: str,
    state: WorkflowState,
    services: Services,
    run,
) -> dict:
    try:
        async with services.image_slots:
            async with asyncio.timeout(services.settings.image_branch_timeout_seconds):
                images = await run()
    except TimeoutError:
        logger.warning("Image branch %s timed out", name)
        return {output: [], error: f"{label}收集超时，已跳过"}
    except Exception as exc:
        logger.warning("Image branch %s failed (%s)", name, type(exc).__name__)
        return {output: [], error: f"{label}收集失败，已跳过"}
    if not isinstance(images, list):
        logger.warning("Image branch %s returned an invalid result", name)
        return {output: [], error: f"{label}收集失败，已跳过"}
    return {output: images, error: None}


async def content_image_subgraph(state: WorkflowState, services: Services) -> dict:
    return await _guarded(
        "content_image_subgraph",
        "内容图片",
        "content_images",
        "content_error",
        state,
        services,
        lambda: _invoke_subgraph(
            CONTENT_IMAGE_SUBGRAPH, "content_images", state, services
        ),
    )


async def illustration_subgraph(state: WorkflowState, services: Services) -> dict:
    return await _guarded(
        "illustration_subgraph",
        "插画",
        "illustrations",
        "illustration_error",
        state,
        services,
        lambda: _invoke_subgraph(
            ILLUSTRATION_SUBGRAPH, "illustrations", state, services
        ),
    )


async def diagram_subgraph(state: WorkflowState, services: Services) -> dict:
    return await _guarded(
        "diagram_subgraph",
        "架构图",
        "diagrams",
        "diagram_error",
        state,
        services,
        lambda: _invoke_subgraph(DIAGRAM_SUBGRAPH, "diagrams", state, services),
    )


async def logo_subgraph(state: WorkflowState, services: Services) -> dict:
    return await _guarded(
        "logo_subgraph",
        "Logo ",
        "logos",
        "logo_error",
        state,
        services,
        lambda: _invoke_subgraph(LOGO_SUBGRAPH, "logos", state, services),
    )


async def content_image_collector(state: WorkflowState, services: Services) -> dict:
    async def run():
        plan = ImagePlan.model_validate(state.get("image_plan") or {})
        return await _maybe_await(collect_content_images(plan))

    return await _guarded(
        "content_image_collector",
        "内容图片",
        "content_images",
        "content_error",
        state,
        services,
        run,
    )


async def illustration_collector(state: WorkflowState, services: Services) -> dict:
    async def run():
        plan = ImagePlan.model_validate(state.get("image_plan") or {})
        return await _maybe_await(collect_illustrations(plan))

    return await _guarded(
        "illustration_collector",
        "插画",
        "illustrations",
        "illustration_error",
        state,
        services,
        run,
    )


async def diagram_collector(state: WorkflowState, services: Services) -> dict:
    async def run():
        plan = ImagePlan.model_validate(state.get("image_plan") or {})
        return await _maybe_await(collect_diagrams(plan))

    return await _guarded(
        "diagram_collector",
        "架构图",
        "diagrams",
        "diagram_error",
        state,
        services,
        run,
    )


async def logo_collector(state: WorkflowState, services: Services) -> dict:
    async def run():
        plan = ImagePlan.model_validate(state.get("image_plan") or {})
        return await _maybe_await(collect_logos(plan))

    return await _guarded(
        "logo_collector",
        "Logo ",
        "logos",
        "logo_error",
        state,
        services,
        run,
    )
