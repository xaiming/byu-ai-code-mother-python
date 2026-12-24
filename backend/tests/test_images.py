import asyncio
import base64

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.core.config import Settings
from app.workflows import graph, images
from app.workflows.state import Services, WorkflowRequest, initial_state


def sample_plan() -> images.ImagePlan:
    return images.ImagePlan(
        content_image_tasks=[images.ContentImageTask(query="咖啡")],
        illustration_tasks=[images.IllustrationTask(query="咖啡与书")],
        diagram_tasks=[
            images.DiagramTask(description="点单流程", labels=["点单", "制作", "取餐"])
        ],
        logo_tasks=[images.LogoTask(name="晴日咖啡", description="暖色极简咖啡店标志")],
    )


def settings(**options):
    return Settings(_env_file=None, deepseek_api_key=None, **options)


def services(**options):
    return Services(settings(**options), None, None)


def empty_state():
    return initial_state(
        WorkflowRequest(originalPrompt="做个书架", codeGenType="html"), 1
    )


def test_plan_schema_defaults_and_limits():
    plan = images.ImagePlan.model_validate_json(
        '{"content_image_tasks":[{"query":" 咖啡 "}]}'
    )
    assert plan.content_image_tasks[0].query == "咖啡"
    assert plan.illustration_tasks == plan.diagram_tasks == plan.logo_tasks == []
    assert images.plan_task_count(plan.model_dump()) == 1

    invalid = [
        '{"content_image_tasks":[{"query":"a"},{"query":"b"},{"query":"c"},'
        '{"query":"d"}]}',
        '{"diagram_tasks":[{"description":"x","labels":["only"]}]}',
        '{"illustration_tasks":[{"query":""}]}',
        '{"content_image_tasks":[{"query":"x","url":"https://bad.test"}]}',
        '{"logo_tasks":[{"name":"123456789","description":"x"}]}',
    ]
    for payload in invalid:
        with pytest.raises(ValidationError):
            images.ImagePlan.model_validate_json(payload)


def test_content_photos_and_generated_svg_resources():
    plan = images.ImagePlan.model_validate(
        {
            "content_image_tasks": [
                {"query": "咖啡店"},
                {"query": "一本书"},
                {"query": "coffee"},
            ]
        }
    )
    photos = images.collect_content_images(plan)
    assert [photo["description"] for photo in photos] == ["咖啡", "书籍"]
    assert all(
        photo["category"] == "content"
        and photo["url"].startswith("https://images.unsplash.com/")
        for photo in photos
    )
    assert images.match_photo_tag("zzz") is None

    plan = sample_plan()
    generated = (
        images.collect_illustrations(plan)
        + images.collect_diagrams(plan)
        + images.collect_logos(plan)
    )
    assert [image["category"] for image in generated] == [
        "illustration",
        "architecture",
        "logo",
    ]
    for image in generated:
        assert image["url"].startswith("data:image/svg+xml;base64,")
        body = base64.b64decode(image["url"].split(",", 1)[1]).decode()
        assert body.startswith("<svg") and body.endswith("</svg>")


def test_generated_svg_escapes_model_text():
    plan = images.ImagePlan(
        illustration_tasks=[images.IllustrationTask(query="<b>潮汐</b>")],
        diagram_tasks=[
            images.DiagramTask(
                description="<script>alert(1)</script>",
                labels=["<b>点单", "制作 & 取餐"],
            )
        ],
        logo_tasks=[images.LogoTask(name="<b>咖啡", description="标志")],
    )
    generated = (
        images.collect_illustrations(plan)
        + images.collect_diagrams(plan)
        + images.collect_logos(plan)
    )
    bodies = [
        base64.b64decode(image["url"].split(",", 1)[1]).decode() for image in generated
    ]
    assert all("<script>" not in body for body in bodies)
    assert any("&lt;script&gt;alert(1)&lt;/script&gt;" in body for body in bodies)
    assert any("&lt;b&gt;点单" in body for body in bodies)


@pytest.mark.anyio
async def test_subgraphs_share_plan_but_only_write_their_own_slice():
    plan = sample_plan().model_dump()
    svc = services()
    branches = [
        (images.build_content_image_subgraph(), "content_images", "content"),
        (images.build_illustration_subgraph(), "illustrations", "illustration"),
        (images.build_diagram_subgraph(), "diagrams", "architecture"),
        (images.build_logo_subgraph(), "logos", "logo"),
    ]
    fields = {field for _, field, _ in branches}
    for subgraph, field, category in branches:
        result = await subgraph.ainvoke({"image_plan": plan}, context=svc)
        assert result[field][0]["category"] == category
        assert result[field][0]["description"]
        assert set(result) == {"image_plan", field}
        assert fields - {field} == fields - set(result)


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["subgraph", "concurrent"])
async def test_four_branches_reach_the_same_barrier(monkeypatch, mode):
    plan = sample_plan()

    async def plan_ready(services, prompt):
        return plan

    monkeypatch.setattr(images, "plan_images", plan_ready)
    barrier = asyncio.Barrier(4)

    async def wait(plan):
        await asyncio.wait_for(barrier.wait(), 2)
        return []

    for name in (
        "collect_content_images",
        "collect_illustrations",
        "collect_diagrams",
        "collect_logos",
    ):
        monkeypatch.setattr(images, name, wait)

    svc = services(image_branch_timeout_seconds=5, image_max_concurrency=8)
    final = await graph.compile_image_workflow(image_mode=mode).ainvoke(
        empty_state(), context=svc
    )
    assert final["image_list"] == []
    for field in ("content_error", "illustration_error", "diagram_error", "logo_error"):
        assert final.get(field) is None
    assert final["warnings"] == []


@pytest.mark.anyio
async def test_concurrency_slots_bound_parallel_collectors(monkeypatch):
    async def plan_ready(services, prompt):
        return sample_plan()

    async def limited(plan):
        limited.active += 1
        limited.peak = max(limited.peak, limited.active)
        try:
            await asyncio.sleep(0.05)
        finally:
            limited.active -= 1
        return []

    limited.active = 0
    limited.peak = 0
    monkeypatch.setattr(images, "plan_images", plan_ready)
    for name in (
        "collect_content_images",
        "collect_illustrations",
        "collect_diagrams",
        "collect_logos",
    ):
        monkeypatch.setattr(images, name, limited)

    svc = services(image_branch_timeout_seconds=5, image_max_concurrency=2)
    final = await graph.compile_image_workflow(image_mode="concurrent").ainvoke(
        empty_state(), context=svc
    )
    assert limited.peak == 2
    for field in ("content_error", "illustration_error", "diagram_error", "logo_error"):
        assert final.get(field) is None


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["subgraph", "concurrent"])
async def test_failed_and_timed_out_branches_do_not_pollute_others(monkeypatch, mode):
    plan = sample_plan()

    async def plan_ready(services, prompt):
        return plan

    async def slow(plan):
        await asyncio.sleep(5)
        return []

    async def boom(plan):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(images, "plan_images", plan_ready)
    monkeypatch.setattr(images, "collect_illustrations", slow)
    monkeypatch.setattr(images, "collect_logos", boom)
    svc = services(image_branch_timeout_seconds=0.1, image_max_concurrency=8)
    final = await graph.compile_image_workflow(image_mode=mode).ainvoke(
        empty_state(), context=svc
    )
    assert [image["category"] for image in final["image_list"]] == [
        "content",
        "architecture",
    ]
    assert final["illustrations"] == [] and final["logos"] == []
    assert final["content_error"] is None and final["diagram_error"] is None
    assert final["illustration_error"] == "插画收集超时，已跳过"
    assert final["logo_error"] == "Logo 收集失败，已跳过"
    assert final["warnings"] == [
        "插画收集超时，已跳过",
        "Logo 收集失败，已跳过",
    ]
    assert "secret detail" not in str(final)


@pytest.mark.anyio
async def test_aggregator_orders_dedupes_and_keeps_existing_warnings():
    content = {"category": "content", "description": "a", "url": "u1"}
    illustration = {"category": "illustration", "description": "b", "url": "u2"}
    diagram = {"category": "architecture", "description": "c", "url": "u3"}
    logo = {"category": "logo", "description": "d", "url": "u4"}
    state = {
        "warnings": ["已有告警"],
        "content_images": [content, content],
        "illustrations": [illustration],
        "diagrams": [diagram],
        "logos": [logo],
        "content_error": None,
        "illustration_error": "插画失败",
        "diagram_error": None,
        "logo_error": "Logo 失败",
    }
    result = await images.image_aggregator(state, services())
    assert result["image_list"] == [content, illustration, diagram, logo]
    assert result["warnings"] == ["已有告警", "插画失败", "Logo 失败"]


@pytest.mark.anyio
async def test_plan_failure_degrades_to_empty_plan_with_warning(monkeypatch):
    async def broken(services, prompt):
        raise HTTPException(502, "planner unavailable")

    monkeypatch.setattr(images, "plan_images", broken)
    result = await images.image_plan(empty_state(), services())
    assert result["image_plan"] is None
    assert result["warnings"][-1].startswith("图片素材规划失败")

    async def invalid(services, prompt):
        return images.ImagePlan.model_validate_json("not-json")

    monkeypatch.setattr(images, "plan_images", invalid)
    result = await images.image_plan(empty_state(), services())
    assert result["image_plan"] is None
    assert result["warnings"][-1].startswith("图片素材规划失败")
