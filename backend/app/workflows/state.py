import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Annotated, Literal, NotRequired, TypedDict
from uuid import uuid4

from fastapi import HTTPException
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.core.config import Settings
from app.schemas import CodeType, Input


class WorkflowRequest(Input):
    original_prompt: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)
    ]
    code_gen_type: CodeType | Literal["auto"] = "auto"
    enhance: bool = True


class ImageResource(TypedDict):
    category: str
    description: str
    url: str


type Issue = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]


class QualityResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    is_valid: bool
    errors: list[Issue] = Field(max_length=12)
    suggestions: list[Issue] = Field(default_factory=list, max_length=12)


class WorkflowState(TypedDict):
    app_name: NotRequired[str]
    init_prompt: NotRequired[str]
    history: NotRequired[list[dict]]
    intent: NotRequired[str]
    needs_images: NotRequired[bool]
    answer: NotRequired[str]
    summary: NotRequired[str]
    draft_ref: NotRequired[str]
    user_id: int
    app_id: int | None
    thread_id: str
    run_id: str
    base_version: int | None
    original_prompt: str
    enhanced_prompt: str
    enhance: bool
    generation_type: CodeType | None
    image_list: list[ImageResource]
    image_plan: NotRequired[dict | None]
    content_images: NotRequired[list[ImageResource]]
    illustrations: NotRequired[list[ImageResource]]
    diagrams: NotRequired[list[ImageResource]]
    logos: NotRequired[list[ImageResource]]
    content_error: NotRequired[str | None]
    illustration_error: NotRequired[str | None]
    diagram_error: NotRequired[str | None]
    logo_error: NotRequired[str | None]
    draft_files: dict[str, str]
    generated_code_dir: str | None
    quality_result: QualityResult | None
    build_status: Literal["pending", "skipped", "built", "failed"]
    build_result: NotRequired[dict]
    dist_files: NotRequired[dict[str, str]]
    build_result_dir: str | None
    retry_count: int
    current_step: str
    status: Literal["running", "completed", "failed"]
    error_message: str
    warnings: list[str]


def initial_state(body: WorkflowRequest, user_id: int) -> WorkflowState:
    run_id = uuid4().hex
    return WorkflowState(
        user_id=user_id,
        app_id=None,
        base_version=None,
        thread_id=run_id,
        run_id=run_id,
        original_prompt=body.original_prompt,
        enhanced_prompt=body.original_prompt,
        enhance=body.enhance,
        generation_type=None if body.code_gen_type == "auto" else body.code_gen_type,
        image_list=[],
        image_plan=None,
        content_images=[],
        illustrations=[],
        diagrams=[],
        logos=[],
        content_error=None,
        illustration_error=None,
        diagram_error=None,
        logo_error=None,
        draft_files={},
        generated_code_dir=None,
        quality_result=None,
        build_status="pending",
        build_result_dir=None,
        retry_count=0,
        current_step="start",
        status="running",
        error_message="",
        warnings=[],
    )


@dataclass
class Services:
    """Mutable call budget belongs to one run, never to the compiled graph."""

    settings: Settings
    chat: ChatOpenAI
    code: ChatOpenAI
    builder: Callable[..., Awaitable[tuple[dict[str, str], dict]]] | None = None
    store_dist: Callable[[dict[str, str]], Awaitable[str]] | None = None
    calls: int = 0

    reserve: Callable[[], Awaitable[None]] | None = None
    snapshot: Callable[[dict[str, str]], Awaitable[str]] | None = None
    load: Callable[[str], Awaitable[dict[str, str]]] | None = None
    # Baseline of an interrupted Vue node, distinct from its partial draft.
    resume_base: dict[str, str] | None = None
    # Shared by the four concurrent image branches of one run only.
    image_slots: asyncio.Semaphore | None = field(default=None, init=False, repr=False)

    def __post_init__(self):
        self.image_slots = asyncio.Semaphore(self.settings.image_max_concurrency)

    async def charge(self):
        if self.calls >= self.settings.workflow_max_model_calls:
            raise HTTPException(429, "工作流已达到模型调用次数上限")
        if self.reserve:
            await self.reserve()
        self.calls += 1
