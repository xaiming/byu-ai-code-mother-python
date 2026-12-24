# 阶段 9 · LangGraph 子图与并行工作流

本文记录阶段 9 的实现。原 Java 项目的 `CodeGenSubgraphWorkflow` 与 `CodeGenConcurrentWorkflow` 在本项目中对应 [workflows/images.py](../backend/app/workflows/images.py) 和 [workflows/graph.py](../backend/app/workflows/graph.py)：图片规划后，四个独立子图（或四个普通采集节点）并行执行，再统一交给 `ImageAggregator`，随后才进入提示词增强、选型、代码生成与质检。

## 工作流总览

```mermaid
flowchart TD
  S([START]) --> I[意图识别]
  I -->|CREATE / IMAGES| P[image_plan 图片规划]
  I -->|普通 MODIFY| G[code_generator]
  I -->|CHAT| C[chat]
  P --> A[content_image_subgraph]
  P --> B[illustration_subgraph]
  P --> D[diagram_subgraph]
  P --> L[logo_subgraph]
  A --> G2[image_aggregator]
  B --> G2
  D --> G2
  L --> G2
  G2 --> E[prompt_enhancer]
  E --> R[router]
  R --> G
  G --> Q{code_quality_check}
  Q -->|未通过| G
  Q -->|通过且为 Vue| PB[project_builder]
  Q -->|通过且为 HTML 或多文件| END
  PB --> END
```

`image_plan` 发出 `image_plan` 字段；四个分支各自读取它，只写自己的结果字段与错误字段：

| 分支节点 | 写入字段 | 错误字段 |
| --- | --- | --- |
| `content_image_subgraph` | `content_images` | `content_error` |
| `illustration_subgraph` | `illustrations` | `illustration_error` |
| `diagram_subgraph` | `diagrams` | `diagram_error` |
| `logo_subgraph` | `logos` | `logo_error` |

`image_aggregator` 读取并合并四个成功字段为 `image_list`，把错误字段汇总为 `warnings`。之后沿用阶段 6–8 的节点与状态。主应用工作流（`compile_workflow`）默认使用子图版本；`compile_concurrent_workflow()` 使用四个普通采集节点，拓扑结构相同，见下文“两种并行实现”。

## 图片规划

[workflow-image-plan.txt](../backend/app/ai/prompts/workflow-image-plan.txt) 要求模型只返回 JSON 对象，包含四种任务：

```json
{
  "content_image_tasks": [{"query": "咖啡"}],
  "illustration_tasks": [{"query": "咖啡与书"}],
  "diagram_tasks": [{"description": "点单流程", "labels": ["点单", "制作", "取餐"]}],
  "logo_tasks": [{"name": "晴日咖啡", "description": "暖色极简咖啡店标志"}]
}
```

`ImagePlan` 用 Pydantic `extra="forbid"` 和严格类型校验并限制数量：内容图 3 个、插画 2 个、架构图 1 个、Logo 1 个；架构图 `labels` 必须为 2–5 项，Logo `name` 最多 8 字。`image_plan` 节点把验证后的计划写入 `state["image_plan"]`，这是四个分支唯一共享的输入数据。

- 规划调用走 `services.charge()`，整个图片阶段只增加一次模型调用预算，分支采集不再调用模型。
- 规划调用失败、返回非法 JSON 或结构不合法时，降级为 `image_plan=None` 并追加“图片素材规划失败，继续使用原始需求”告警；后续分支收到空计划，产出空列表，不阻断代码生成。
- 规划时把内置的 13 个图片标签作为“素材目录”传给模型，避免模型编造不可用的图片地址。

## 四类采集器

四类采集都是纯函数，输入是验证过的 `ImagePlan`，输出是 `list[ImageResource]`（`category`、`description`、`url`）。不访问模型生成的任意 URL，服务端也不会请求这些素材地址。

| 类别 | 实现 | 产出 |
| --- | --- | --- |
| 内容图片 `content` | `collect_content_images` | 把规划 query 匹配到内置 Unsplash 图片目录（含别名匹配、去重）；没有匹配则为空 |
| 插画 `illustration` | `collect_illustrations` | 按 query 生成确定性配色、可访问的抽象 SVG 插画，data URL 内嵌 |
| 架构图 `architecture` | `collect_diagrams` | 把 description 与 labels 渲染成带箭头的步骤流程图 SVG，data URL 内嵌 |
| Logo `logo` | `collect_logos` | 从品牌名取 1–2 个字作为字母标，生成渐变方形 SVG 标志，data URL 内嵌 |

Java 原版通过 Pexels、Undraw、Mermaid CLI 与 DashScope 文生图获取后三类图片。Python 版没有引入这些需要密钥或外部上传的服务，而是生成本地 SVG data URL：`preview` 的 CSP 允许 `data:` 图片，生成过程无网络副作用、可离线测试、同一输入结果确定。所有模型返回的文字在写入 SVG 前都经过 HTML 转义。需要真实插画/文生图时，只替换对应 `collect_*` 实现即可，子图与聚合协议不变。

## 子图状态与并行执行

### 独立子图

`build_content_image_subgraph()`、`build_illustration_subgraph()`、`build_diagram_subgraph()`、`build_logo_subgraph()` 各自用 `StateGraph(ImageBranchState, context_schema=Services)` 编译，内部只有一个采集节点，`START → 采集 → END`。`ImageBranchState` 的输入只有 `image_plan`；每个子图只声明并写入自己的结果/错误字段。测试直接 `ainvoke({"image_plan": plan})` 调用子图，验证输入计划能到达子图节点、返回值只包含自己的切片。

父图的四个分支节点是 `images.content_image_subgraph` 等函数。它们通过 `compiled.ainvoke({"image_plan": ...}, context=services)` 调用对应子图，因此：

- 子图拥有独立状态和独立执行生命周期，失败时可单独降级；
- `Services` 通过 LangGraph 的 runtime context 传入子图，共享调用预算与并发信号量；
- 父图的 `instrument` 包装器负责发出节点事件，默认把分支标记为 `track_step=False`：**并行分支不能同时写共享的 `current_step`**，否则 LangGraph 的无 reducer 通道会报 `InvalidUpdateError: Can receive only one value per step`。`current_step` 由 `image_plan`、`image_aggregator` 等串行节点和节点事件维护。

### 并行 fan-out / fan-in

`image_plan` 同时连向四个分支；四个分支各自连向 `image_aggregator`。LangGraph 在同一个 superstep 中为四条边调度四个异步任务，聚合器等待四个分支都结束后才运行（fan-in）。没有给并行分支使用自定义线程池，也没有手写 `asyncio.gather`；并行由 StateGraph 的边表达，默认在事件循环中异步执行。

`IMAGE_BRANCH_TIMEOUT_SECONDS`（默认 20 秒）是单个分支调用子图的超时；`IMAGE_MAX_CONCURRENCY`（默认 4，范围 1–8）通过每次运行独立的 `Services.image_slots = asyncio.Semaphore(...)` 限制四个分支同时运行的数量。Pydantic 的任务数量上限与聚合最多保留 8 张图片是静态资源限制，工作流总模型调用预算仍由 `WORKFLOW_MAX_MODEL_CALLS` 控制。

### 两种并行实现

| 入口 | 对应 Java | 分支节点 |
| --- | --- | --- |
| `compile_workflow(..., image_mode="subgraph")`（默认） / `compile_image_workflow(image_mode="subgraph")` | CodeGenSubgraphWorkflow | `content_image_subgraph` 等，调用独立编译的子图 |
| `compile_concurrent_workflow()` / `compile_image_workflow(image_mode="concurrent")` | CodeGenConcurrentWorkflow | `content_image_collector` 等四个普通节点，直接调用采集器 |

两种模式共用 `image_plan`、`image_aggregator`、失败隔离包装 `_guarded` 以及后续所有节点；测试对两种模式分别用栅栏证明四分支真实并行，用并发计数证明信号量上限。主应用与工作流实验室默认走子图模式。

## 失败隔离与聚合

每个分支在父图包装函数中通过 `_guarded` 执行：

```python
try:
    async with services.image_slots:
        async with asyncio.timeout(settings.image_branch_timeout_seconds):
            images = await run()
except TimeoutError:
    return {output: [], error: f"{label}收集超时，已跳过"}
except Exception as exc:
    logger.warning(...)  # 只记录异常类型，不把细节写入状态或 SSE
    return {output: [], error: f"{label}收集失败，已跳过"}
```

- **单个分支失败不污染状态**：失败分支只写自己的空结果和错误字段，不写全局 `warnings`，也不抛异常到父图；其余分支的结果、`warnings`、`current_step` 均不受影响。异常类与堆栈只进服务端日志，SSE 状态里只有通用中文提示。`CancelledError` 不在 `Exception` 内，任务取消仍会正常向上传播。
- **超时隔离**：`asyncio.timeout` 取消卡住的分支，只产生该分支的超时错误；超时分支不会留下半成品结果。每个分支只在持有信号量后开始计时，等待槽位的分支不会因为别人占用而误超时。
- **结果聚合**：`image_aggregator` 按内容 → 插画 → 架构图 → Logo 的固定顺序拼接，按 URL 去重（保留第一次出现），超过 8 张截断；随后把四个错误字段按同一顺序并入 `warnings`（保留已有告警）。它不重新调用任何采集器，也不修改分支字段，属于纯函数，重放幂等。
- **降级不失败**：规划失败或分支失败时 `image_list` 可能为空/不完整，后续 `prompt_enhancer` 仍只把已有素材追加到提示词；工作流不会因素材缺失而整体失败。真正的代码生成/质检失败仍按阶段 6–8 的规则处理。

## 与当前代码和界面的衔接

- `WorkflowState` 新增 `image_plan`、四个结果字段和四个错误字段；`initial_state` 初始化全为空。旧检查点缺少这些键时，分支/聚合使用 `.get` 读取；但阶段 9 更换了图片节点，升级时仍建议不要恢复升级前暂停在 `image_collector` 的旧任务，重新提交即可。
- `state.py` 中的 `Services` 构造时创建本次运行专属的 `image_slots`；`Settings` 新增两个配置。`instrument` 在 `node_completed` 中附带 `image_plan`、四个结果数组或 `image_list`，前端根据长度显示进度。
- 前端 `steps` 顺序与名称更新为规划、四个分支、聚合、提示词增强、选型、生成、质检、构建；[WorkflowProgress.vue](../frontend/src/components/WorkflowProgress.vue) 会显示全部节点，[WorkflowLab.vue](../frontend/src/WorkflowLab.vue) 的素材区改为读取 `image_aggregator` 的 `image_list`，[Project.vue](../frontend/src/Project.vue) 的完成日志展示每类分支的图片数量与错误告警。
- 旧 `workflow-images.txt` 的单节点“13 个标签选最多 5 个”逻辑与 `review.collect` 已由本阶段替代并删除；图片标签目录迁到 `workflows/images.py`。`prompt_enhancer` 与 `workflow_completed.image_list` 协议保持不变。

## 配置

```dotenv
IMAGE_BRANCH_TIMEOUT_SECONDS=20
IMAGE_MAX_CONCURRENCY=4
```

| 设置 | 默认 | 作用 |
| --- | --- | --- |
| `IMAGE_BRANCH_TIMEOUT_SECONDS` | 20 | 单个图片子图/采集分支的超时时间（秒，0.1–120） |
| `IMAGE_MAX_CONCURRENCY` | 4 | 四个图片分支最多同时执行的个数（1–8）；每个 `Services` 实例独立信号量，不跨用户共享 |
| `WORKFLOW_MAX_MODEL_CALLS` | 48 | 图片规划、提示词增强、生成、质检共用；四个采集分支不额外调用模型 |
| Pydantic 上限 | — | 内容图 3、插画 2、架构图 1、Logo 1；聚合后最多 8 张图片 |

## 验收与面试复盘

自动化覆盖（[test_images.py](../backend/tests/test_images.py) 与现有 workflow/run 测试）：

- 计划 JSON 的默认值、数量上限、非法字段与 HTML 转义。
- 四类采集的产出（内容图别名匹配与去重、SVG data URL 可解码、description/labels 的文本转义）。
- 四个子图各自独立调用、读取同一 `image_plan` 且只返回自己的结果字段。
- 两种子图/采集模式分别用 `asyncio.Barrier(4)` 证明四个分支能同时在执行；用计数器证明 `IMAGE_MAX_CONCURRENCY=2` 时峰值并发为 2。
- 一个分支超时、另一个分支抛异常时，其余分支的 `content_images`/`diagrams`、`image_list`、错误字段和 `warnings` 均保持正确；异常细节不出现在状态里。
- `image_aggregator` 的顺序、URL 去重、已有告警保留和错误告警合并；规划失败降级。
- 三模式端到端工作流、子图时间线事件、质检重试、真实 MySQL 事务与 Redis 8 检查点回归。

本阶段结束后：默认 `uv run pytest -q` 为 151 passed、19 skipped；`RUN_INTEGRATION=1 uv run pytest -q` 为 169 passed、1 skipped；`npm test` 为 38 passed，`npm run build` 通过。

面试时可以沿四个问题解释：

1. **图里哪里发生了并行？** `image_plan` 的四条出边指向四个分支、四条入边汇入 `image_aggregator`，LangGraph 在同一个 superstep 调度四个异步任务，聚合器等待全部完成；没有手写 `gather` 或线程池。
2. **子图和普通并行节点什么关系？** 子图是独立编译的小 StateGraph，有自己的状态与调用边界；父图把子图调用包成节点以复用事件、超时和失败隔离。普通采集节点模式对应 Java 的 `CodeGenConcurrentWorkflow`，用于对照。
3. **为什么失败不会污染其它分支？** 每个分支只写自己的通道（LastValue 通道不允许并行写同一个键），失败只返回自身空列表和错误字符串；全局 `warnings` 只由串行聚合器累加，异常细节不进入状态。
4. **超时和资源限制在哪里？** 每分支 `asyncio.timeout` + 共享 `Semaphore` + Pydantic 任务数上限 + 聚合数量上限 + 工作流级模型调用预算；信号量在 `Services` 每次运行创建，不会被其它用户或重试共享。
