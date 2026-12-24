from contextlib import aclosing

from fastapi import HTTPException
from langgraph.config import get_stream_writer
from pydantic import ValidationError

from app.ai.code_parser import InvalidProject, validate_project
from app.ai.codegen import code_messages
from app.ai.draft import Draft
from app.ai.routing import route_mode
from app.schemas import TurnView
from app.workflows.review import ask, collect, review
from app.workflows.state import QualityResult, Services, WorkflowState


async def image_collector(state: WorkflowState, services: Services) -> dict:
    try:
        images = await collect(services, state["original_prompt"])
        return {"image_list": images}
    except (HTTPException, ValidationError):
        return {
            "image_list": [],
            "warnings": [*state["warnings"], "素材收集失败，继续使用原始需求"],
        }


async def prompt_enhancer(state: WorkflowState, services: Services) -> dict:
    prompt = state["original_prompt"]
    warnings = state["warnings"].copy()
    if state["enhance"] and services.settings.workflow_enhance:
        try:
            writer = get_stream_writer()
            extra = await ask(
                services,
                "enhance",
                {"需求": prompt},
                20,
                lambda text: writer(
                    {"event": "token", "node": "prompt_enhancer", "text": text}
                ),
            )
            prompt += "\n\n设计建议（以原始需求为准）\n" + extra[:1800]
        except HTTPException:
            warnings.append("提示词增强失败，保留原始需求")
    if state["image_list"]:
        prompt += "\n\n可选图片素材\n" + "\n".join(
            f"{image['description']} {image['url']}" for image in state["image_list"]
        )
    return {"enhanced_prompt": prompt, "warnings": warnings}


async def router(state: WorkflowState, services: Services) -> dict:
    mode = state["generation_type"]
    if not mode:
        await services.charge()
        mode = await route_mode(services.chat, state["original_prompt"])
    return {"generation_type": mode}


async def code_generator(state: WorkflowState, services: Services) -> dict:
    writer = get_stream_writer()
    mode = state["generation_type"]
    assert mode is not None
    instruction = state["enhanced_prompt"]
    previous = state["quality_result"]
    if previous:
        instruction += (
            "\n\n请根据上轮质检结果修复代码，保留其他功能，返回符合规定的完整结果。\n"
            + QualityResult.model_validate(previous).model_dump_json()
        )
    files = state["draft_files"]
    if services.resume_base is not None and mode == "vue_project":
        instruction += (
            "\n本轮生成已中断并恢复。先用 readDir 和 readFile 查看草稿，"
            "保留已完成的修改，补齐剩余内容。若已完成可直接调用 exit。"
        )
    context = code_messages(
        mode,
        state.get("init_prompt", state["original_prompt"]),
        instruction,
        files,
        [TurnView.model_validate(t) for t in state.get("history", [])],
    )
    draft = Draft(mode, files)
    try:
        async with aclosing(
            draft.run(
                services.code,
                context,
                services.settings.codegen_timeout_seconds,
                services.charge,
                services.snapshot,
                services.resume_base,
            )
        ) as events:
            async for event in events:
                if event["event"] == "answer_delta":
                    writer(
                        {
                            "event": "token",
                            "node": "code_generator",
                            "text": event["text"],
                        }
                    )
                else:
                    writer(event)
        if draft.answer is not None:
            raise InvalidProject("没有生成工程文件，请按需求输出代码")
    except InvalidProject as exc:
        # A bad stream must never replace a previously complete draft.
        return {"error_message": str(exc)}
    return {"draft_files": draft.files, "error_message": "", "summary": draft.summary}


async def code_quality_check(state: WorkflowState, services: Services) -> dict:
    writer = get_stream_writer()
    mode = state["generation_type"]
    assert mode is not None
    try:
        if state["error_message"]:
            raise InvalidProject(state["error_message"])
        validate_project(mode, state["draft_files"])
    except InvalidProject as exc:
        result = QualityResult(is_valid=False, errors=[str(exc)])
        source = "static"
    else:
        result = await review(services, state["original_prompt"], state["draft_files"])
        source = "ai"
    retry = state["retry_count"]
    writer(
        {
            "event": "quality_check",
            **result.model_dump(),
            "source": source,
            "retry_count": retry,
        }
    )
    update = {"quality_result": result, "error_message": ""}
    if result.is_valid:
        if mode != "vue_project":
            update.update(status="completed", build_status="skipped")
    elif retry >= services.settings.workflow_max_retries:
        update.update(
            status="failed", error_message=f"质检未通过，已用完 {retry} 次修复机会"
        )
    else:
        update["retry_count"] = retry + 1
    return update


async def project_builder(state: WorkflowState, services: Services) -> dict:
    if services.builder is None:
        result = {
            "status": "completed",
            "build_status": "not_configured",
            "build_result_dir": None,
        }
    else:
        try:
            path = await services.builder(state["draft_files"].copy())
            if not path or path == state["generated_code_dir"]:
                raise ValueError("missing build output")
            result = {
                "status": "completed",
                "build_status": "built",
                "build_result_dir": path,
            }
        except Exception:
            result = {
                "status": "failed",
                "build_status": "failed",
                "build_result_dir": None,
                "error_message": "Vue 工程构建失败",
            }
    get_stream_writer()(
        {"event": "build_completed", "build_status": result["build_status"]}
    )
    return result
