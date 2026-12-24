from collections.abc import Awaitable, Callable

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from app.workflows import nodes
from app.workflows.state import Services, WorkflowState


def after_quality(state: WorkflowState) -> str:
    if state["status"] == "failed":
        return END
    if not state["quality_result"].is_valid:
        return "code_generator"
    return "project_builder" if state["generation_type"] == "vue_project" else END


def instrument(fn: Callable[[WorkflowState, Services], Awaitable[dict]]):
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
        update = await fn(state, runtime.context)
        info = {
            key: update[key]
            for key in (
                "image_list",
                "enhanced_prompt",
                "generation_type",
                "build_status",
            )
            if key in update
        }
        if "draft_files" in update:
            info["file_count"] = len(update["draft_files"])
        writer(
            {
                "event": "node_completed",
                "node": name,
                "warnings": update.get("warnings", [])[len(state["warnings"]) :],
                **info,
            }
        )
        return {"current_step": name, **update}

    return step


def compile_workflow():
    graph = StateGraph(WorkflowState, context_schema=Services)
    for fn in (
        nodes.image_collector,
        nodes.prompt_enhancer,
        nodes.router,
        nodes.code_generator,
        nodes.code_quality_check,
        nodes.project_builder,
    ):
        graph.add_node(fn.__name__, instrument(fn))
    graph.add_edge(START, "image_collector")
    graph.add_edge("image_collector", "prompt_enhancer")
    graph.add_edge("prompt_enhancer", "router")
    graph.add_edge("router", "code_generator")
    graph.add_edge("code_generator", "code_quality_check")
    graph.add_conditional_edges(
        "code_quality_check", after_quality, ["code_generator", "project_builder", END]
    )
    graph.add_edge("project_builder", END)
    return graph.compile()
