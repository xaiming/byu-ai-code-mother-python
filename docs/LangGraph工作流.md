# 阶段 6 · LangGraph 核心工作流

> 阶段 9 已把图片阶段扩展为图片规划、四个并行子图（内容图片、插画、架构图、Logo）和图片聚合，并新增 `workflow-image-plan.txt` 与 `workflows/images.py`。下文中单节点“图片收集”的描述保留为阶段 6 的历史实现；当前图片流程见 [LangGraph 子图与并行工作流](LangGraph子图与并行工作流.md)。

## 使用方式

按 [README](../README.md#本地启动) 安装锁定依赖、配置模型并启动项目。登录后打开 [工作流](http://127.0.0.1:5173/#workflow)，选择一个示例或填写需求。选择自动选型或指定生成类型，点击“运行工作流”。

- 左侧依次展示全部节点的进度。右侧可以查看执行记录、提示词、源码、历次质检结果和通过质检后的预览。点击“停止运行”会取消当前 SSE 请求。
- 该入口用于独立生成。结果在当前页面中保留，重新运行、离开或刷新都会清空。首页创建应用和已有应用对话仍走阶段 5 的保存流程。
- 需求、生成内容、相关工具结果和用于审查的源码会发送到配置的模型服务。一次运行可能触发多次计费。请勿输入敏感内容。预览使用外部图片时浏览器会请求对应资源。

## 从基础图到主工作流

在 `backend` 运行 `uv run python -m app.workflows.basic`。示例只在内存中运行，无需模型密钥。[basic.py](../backend/app/workflows/basic.py) 定义状态和 A、B 两个节点，使用 `START → A → B → END` 连接。编译后，`invoke` 得到包含 A、B 的最终列表，`stream` 依次显示两个节点的状态更新。

主图参考 Java [CodeGenWorkflow](https://github.com/liyupi/yu-ai-code-mother/blob/6ac850e16d4bb7d63c57d5fbe1961b3f076e415e/src/main/java/com/yupi/yuaicodemother/langgraph4j/CodeGenWorkflow.java)。[graph.py](../backend/app/workflows/graph.py) 用 [LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) 定义异步节点、普通边和质检后的条件边；阶段 9 之后再加入图片子图分支。

```mermaid
flowchart TD
  A([START]) --> I[图片收集]
  I --> P[提示词增强]
  P --> R[类型路由]
  R --> G[生成草稿]
  G --> Q[静态校验与 AI 质检]
  Q -->|未通过且还有修复机会| G
  Q -->|未通过且次数耗尽| F[返回失败原因]
  Q -->|通过且为 Vue| B[构建节点]
  Q -->|通过且为 HTML 或多文件| E([END])
  B --> E
  F --> E
```

### 状态与职责

[WorkflowState](../backend/app/workflows/state.py) 的每个节点只返回本次更新的字段。图在进程中编译一次。每个请求单独创建状态与服务上下文。

| 字段 | 用途 |
| --- | --- |
| `user_id`、`app_id`、`thread_id`、`run_id`、`base_version` | 服务端从登录态读取用户，每次分配独立运行 ID 和线程 ID。应用 ID 与基础版本留空 |
| `original_prompt`、`enhanced_prompt`、`enhance`、`image_list` | 保留原始要求、补充建议、增强开关和素材 |
| `generation_type`、`draft_files`、`generated_code_dir` | 生成类型和内存中的文件快照。阶段 6 不落盘，目录留空 |
| `quality_result`、`retry_count` | 记录最近一次审查与已安排的修复次数 |
| `build_status`、`build_result`、`build_result_dir`、`dist_files` | 区分跳过与构建成功；保存构建报告、草稿 dist 引用或内存中的 dist 文件。只有真实构建成功才有预览产物 |
| `status`、`current_step`、`error_message`、`warnings` | 运行结果、最近节点、失败原因及降级提示 |

### 各节点如何协作

1. **图片收集**。阶段 6 由模型从内置的 13 个主题中选择最多 5 个并匹配 Unsplash 图片地址；阶段 9 已替换为规划 + 四个并行分支 + 聚合，详见 [LangGraph 子图与并行工作流](LangGraph子图与并行工作流.md)。服务端始终不访问模型生成的任意 URL。
2. **提示词增强**。保留用户原文，按配置追加模型建议和可用素材。增强失败时保留原始要求。关闭增强只关闭补充建议，素材仍可使用。
3. **类型路由**。优先使用已指定的类型。自动模式复用阶段 4 的路由提示词和本地关键词回退。质检重试保持首次选定的类型。
4. **生成代码**。[Draft](../backend/app/ai/draft.py) 提取自阶段 5 的生成服务。HTML 和多文件模式解析完整代码块，Vue 模式调用 [LangChain 文件工具](文件工具调用.md)。修复时将错误与建议补充到本轮指令，基于上一份完整草稿修改。流式解析失败时保留上一次完整草稿。
5. **代码质检**。先检查文件路径、结构和引用，再用独立的审查提示词核对原始需求与源码。审查结果包括 `is_valid`、`errors` 和 `suggestions`。只有阻断问题触发修复。模型返回格式损坏、结论矛盾或服务出错时报告失败。静态校验和模型检查不能保证实际运行行为。
6. **构建节点**。HTML 和多文件直接结束，构建状态为 `skipped`。Vue 进入构建节点，默认通过本地 Docker 执行 npm install 和 vite build，校验 dist 后报告 `built` 并进入状态；持久化任务把 dist 存为草稿摘要引用，独立试跑在状态里保留 `dist_files`。构建失败明确上报并使工作流失败，不保存新版本。测试可通过 `Services.builder` 注入构建器，默认调用 [vue_builder.py](../backend/app/services/vue_builder.py)，细节见 [Vue 工程构建](Vue工程构建.md)。

## 接口与失败处理

[API](../backend/app/api/workflows.py) 提供 `POST /api/workflow/execute` 和 `POST /api/workflow/execute-sse`。前者等待最终结果，后者返回 SSE。两者都需要 Authorization 请求头，禁止客户端指定身份、工作目录和线程。请求示例为

```json
{
  "originalPrompt": "创建一个支持搜索和收藏的书架",
  "codeGenType": "vue_project",
  "enhance": true
}
```

`codeGenType` 可选 `auto`、`html`、`multi_file`、`vue_project`，默认自动。请求中的 `enhance` 和服务端配置均启用时才会使用模型增强提示词。

[运行器](../backend/app/workflows/runner.py) 使用 [LangGraph 流式执行](https://docs.langchain.com/oss/python/langgraph/streaming) 的 `astream`。节点经 `get_stream_writer` 发送自定义事件，完整状态只用于服务端判断结果。前端在 [workflow.ts](../frontend/src/api/workflow.ts) 处理事件。

| 事件 | 含义 |
| --- | --- |
| `workflow_started` | 本次运行 ID 和最大修复次数 |
| `node_started`、`node_completed` | 节点、修复轮次及节点输出摘要 |
| `token` | 提示词增强和模型文字片段 |
| `tool_start`、`tool_end` | 文件工具进度与纠错信息 |
| `file_start`、`file_delta`、`file_end`、`file_delete` | 变更中的文件内容，只用于查看草稿 |
| `quality_check`、`retry` | 检查来源、阻断问题、建议及修复次数 |
| `build_log` | 构建阶段（install/build/validate）和日志片段 |
| `build_completed` | 构建节点结束，`build_status` 为 built 或 failed；`result` 是构建报告 |
| `workflow_completed` | 最终文件、生成类型、质检和构建状态、独立试跑的 dist、构建报告、调用次数 |
| `workflow_error` | 失败节点、原因、状态码和调用次数 |

默认配置见 [.env.example](../.env.example)。`WORKFLOW_MAX_RETRIES=3` 表示首次生成后至多再修复三次。`WORKFLOW_TIMEOUT_SECONDS=600` 和 `WORKFLOW_MAX_MODEL_CALLS=48` 限制整个请求，包括素材分析、增强、路由、代码生成、工具循环和审查。每轮生成仍受原有超时与文件限制。达到任意上限都可能提前结束。

## 验收与面试要点

运行 [README 的验收命令](../README.md#验收)。[工作流测试](../backend/tests/test_workflows.py) 覆盖基础图、三模式路由、跨轮修复、构建分支、失败上限、断流取消、并发隔离、鉴权和真实 ChatOpenAI 客户端与本机模拟服务的交互。[前端测试](../frontend/tests/workflow.test.ts) 检查事件处理、质检记录、草稿替换和中断。自动化测试无需调用线上 DeepSeek。

- **两层重试有什么区别？** LangChain 在单次生成中处理参数和文件操作错误。LangGraph 根据完整草稿的审查结果决定是否再次进入生成节点。
- **为什么重试只回到生成节点？** 首次的素材、增强提示和项目类型都可以复用，保持修复目标一致，避免重复生成不相关内容。
- **如何隔离执行？** 编译图可共享，状态、调用预算与文件草稿按请求创建。阶段 7 再将状态绑定真实应用、数据库与 Redis 检查点。
- **与 Java 原版有何差异？** 复用六节点及条件路由。Python 增加了有上限的纠错、静态校验、请求级预算，并在阶段 8 用隔离的 Docker 容器实现真实 npm 构建与 dist 校验，在阶段 9 用独立子图和并行分支实现四类素材采集与聚合。
