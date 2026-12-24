import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import aclosing

from fastapi import HTTPException

from app.workflows.graph import compile_workflow
from app.workflows.state import Services, WorkflowState

logger = logging.getLogger(__name__)
graph = compile_workflow()


async def run_workflow(state: WorkflowState, services: Services) -> AsyncIterator[dict]:
    run = state["run_id"]
    current = "start"
    yield {
        "event": "workflow_started",
        "run_id": run,
        "max_retries": services.settings.workflow_max_retries,
    }
    final = None
    status_code = 502
    try:
        async with asyncio.timeout(services.settings.workflow_timeout_seconds):
            async with aclosing(
                graph.astream(
                    state,
                    context=services,
                    config={
                        "recursion_limit": 16
                        + 2 * services.settings.workflow_max_retries
                    },
                    stream_mode=["custom", "values"],
                    version="v2",
                )
            ) as events:
                async for part in events:
                    if part["type"] == "values":
                        final = part["data"]
                    elif part["type"] == "custom":
                        event = part["data"]
                        if event["event"] == "node_started":
                            current = event["node"]
                        yield event
        if final is None or final["status"] == "running":
            raise RuntimeError("Workflow did not reach an end state")
        if final["status"] == "completed":
            yield {
                "event": "workflow_completed",
                "run_id": run,
                "generation_type": final["generation_type"],
                "files": final["draft_files"],
                "image_list": final["image_list"],
                "enhanced_prompt": final["enhanced_prompt"],
                "quality_result": final["quality_result"].model_dump(),
                "build_status": final["build_status"],
                "dist": final.get("dist_files"),
                "build_result": final.get("build_result"),
                "warnings": final["warnings"],
                "retry_count": final["retry_count"],
                "model_calls": services.calls,
            }
            return
        message = final["error_message"]
    except TimeoutError:
        status_code = 504
        message = "工作流执行超时，请缩小需求后重试"
    except HTTPException as exc:
        status_code = exc.status_code
        message = exc.detail
    except Exception as exc:
        status_code = 500
        logger.error("Workflow %s failed at %s (%s)", run, current, type(exc).__name__)
        message = "工作流执行异常，请稍后重试"
    yield {
        "event": "workflow_error",
        "status_code": status_code,
        "run_id": run,
        "node": current,
        "message": message,
        "retry_count": final["retry_count"] if final else 0,
        "model_calls": services.calls,
    }
