from collections.abc import Awaitable, Callable
from typing import Literal

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from app.workflows import images, intent, nodes
from app.workflows.state import QualityResult, Services, WorkflowState

ImageMode = Literal["subgraph", "concurrent"]

IMAGE_BRANCHES = {
    "subgraph": (
        ("content_image_subgraph", images.content_image_subgraph),
        ("illustration_subgraph", images.illustration_subgraph),
        ("diagram_subgraph", images.diagram_subgraph),
        ("logo_subgraph", images.logo_subgraph),
    ),
    "concurrent": (
        ("content_image_collector", images.content_image_collector),
        ("illustration_collector", images.illustration_collector),
        ("diagram_collector", images.diagram_collector),
        ("logo_collector", images.logo_collector),
    ),
}


def after_quality(state: WorkflowState) -> str:
    if state["status"] == "failed":
        return END
    if not QualityResult.model_validate(state["quality_result"]).is_valid:
        return "code_generator"
    return "project_builder" if state["generation_type"] == "vue_project" else END


def instrument(
    fn: Callable[[WorkflowState, Services], Awaitable[dict]], *, track_step: bool = True
):
    name = fn.__name__

    async def step(state: WorkflowState, runtime: Runtime[Services]):
        writer = get_stream_writer()
        count = state["retry_count"]
        if name == "code_generator" and count:
            writer(
                {
                    "event": "retry",
                    "retry_count": count,
                    "max_retries": runtime.context.settings.workflow_max_retries,
                }
            )
        writer({"event": "node_started", "node": name, "retry_count": count})
        services = runtime.context
        if services.load and name in {
            "code_generator",
            "code_quality_check",
            "project_builder",
            "chat",
        }:
            state = {
                **state,
                "draft_files": await services.load(state.get("draft_ref", "")),
            }
        update = await fn(state, services)
        info = {
            key: update[key]
            for key in (
                "image_plan",
                "content_images",
                "illustrations",
                "diagrams",
                "logos",
                "image_list",
                "enhanced_prompt",
                "generation_type",
                "build_status",
            )
            if key in update
        }
        if "draft_files" in update:
            info["file_count"] = len(update["draft_files"])
            if services.snapshot:
                update["draft_ref"] = await services.snapshot(update.pop("draft_files"))
        if services.snapshot and update.get("quality_result"):
            update["quality_result"] = update["quality_result"].model_dump()
        if "intent" in update:
            info["intent"] = update["intent"]
        writer(
            {
                "event": "node_completed",
                "node": name,
                "warnings": update.get("warnings", [])[len(state["warnings"]) :],
                **info,
            }
        )
        if not track_step:
            return update
        return {"current_step": name, **update}

    return step


def _add_image_stage(
    builder: StateGraph, image_mode: str
) -> list[tuple[str, Callable[[WorkflowState, Services], Awaitable[dict]]]]:
    branches = IMAGE_BRANCHES.get(image_mode)
    if branches is None:
        raise ValueError(f"未知图片工作流模式: {image_mode}")
    builder.add_node("image_plan", instrument(images.image_plan))
    for name, fn in branches:
        # Parallel branches may not write the same scalar channel in one step.
        builder.add_node(name, instrument(fn, track_step=False))
    builder.add_node("image_aggregator", instrument(images.image_aggregator))
    for name, _ in branches:
        builder.add_edge("image_plan", name)
        builder.add_edge(name, "image_aggregator")
    return list(branches)


def compile_workflow(checkpointer=None, *, image_mode: ImageMode = "subgraph"):
    graph = StateGraph(WorkflowState, context_schema=Services)
    _add_image_stage(graph, image_mode)
    for fn in (
        nodes.prompt_enhancer,
        nodes.router,
        nodes.code_generator,
        nodes.code_quality_check,
        nodes.project_builder,
    ):
        graph.add_node(fn.__name__, instrument(fn))
    if checkpointer is not None:
        graph.add_node("intent_router", instrument(intent.intent_router))
        graph.add_node("chat", instrument(intent.chat))
        graph.add_edge(START, "intent_router")
        graph.add_conditional_edges(
            "intent_router", intent.route, ["image_plan", "code_generator", "chat"]
        )
        graph.add_edge("chat", END)
    else:
        graph.add_edge(START, "image_plan")
    graph.add_edge("image_aggregator", "prompt_enhancer")
    graph.add_edge("prompt_enhancer", "router")
    graph.add_edge("router", "code_generator")
    graph.add_edge("code_generator", "code_quality_check")
    graph.add_conditional_edges(
        "code_quality_check", after_quality, ["code_generator", "project_builder", END]
    )
    graph.add_edge("project_builder", END)
    return graph.compile(checkpointer=checkpointer)


def compile_concurrent_workflow(checkpointer=None):
    """CodeGenConcurrentWorkflow: four plain collector nodes run in parallel."""
    return compile_workflow(checkpointer, image_mode="concurrent")


def compile_image_workflow(*, image_mode: ImageMode = "subgraph"):
    """The image stage alone, useful for testing fan-out, fan-in and isolation."""
    graph = StateGraph(WorkflowState, context_schema=Services)
    _add_image_stage(graph, image_mode)
    graph.add_edge(START, "image_plan")
    graph.add_edge("image_aggregator", END)
    return graph.compile()
