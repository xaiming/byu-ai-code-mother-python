# Yu AI Code Mother Python

## 基于 LangChain + LangGraph 的 AI 代码生成平台完整开发文档

**文档版本：** V1.0

**项目类型：** AI Agent 应用开发平台

**开发语言：** Python

**开发模式：** 前后端分离、模块化单体架构

**原项目：** <https://github.com/liyupi/yu-ai-code-mother>

**Python 版目标仓库：** byu-ai-code-mother-python

**开发目标：** 从零构建一个具备 AI 需求理解、代码生成、文件操作、代码修改、质量检测、自动修复、项目构建和预览能力的 AI 应用生成平台。

------

# 第一章：项目概述

## 1.1 项目背景

本项目参考 Java 版本的 Yu AI Code Mother，将原有 Java + Spring Boot + LangChain4j + LangGraph4j 后端重新设计为 Python 技术体系。

项目不是简单的 AI 聊天机器人，而是一个能够根据用户自然语言需求，自动生成完整前端项目的 AI Agent 平台。

用户可以通过自然语言描述需求，例如：

- 帮我生成一个电商网站。
- 帮我生成一个后台管理系统。
- 修改首页导航栏颜色。
- 增加一个用户登录页面。
- 修改商品列表的布局。
- 检查项目代码是否存在问题。
- 修复项目构建失败的问题。

系统通过 LangGraph 编排工作流，通过 LangChain 调用模型和工具，完成代码生成与修改。

## 1.2 核心业务流程

用户进入平台后：

1. 注册并登录。
2. 创建一个 AI 应用。
3. 输入自然语言需求。
4. 系统分析需求并选择代码生成类型。
5. AI 生成代码。
6. AI 通过文件工具写入项目文件。
7. 系统执行代码质量检查。
8. 检查失败时自动修复。
9. Vue 项目执行 npm install 和 npm run build。
10. 前端实时展示生成进度。
11. 用户可以继续对话修改代码。
12. 用户可以预览、下载和部署项目。

## 1.3 功能范围

### P0：必须实现的核心功能

- 用户注册、登录、JWT 鉴权。
- 应用创建、修改、删除、分页查询。
- HTML 单文件生成。
- HTML/CSS/JS 多文件生成。
- Vue3 完整项目生成。
- LangChain Tool Calling。
- 文件写入、读取、修改、删除。
- LangGraph 工作流。
- SSE 流式输出。
- 多轮对话记忆。
- MySQL 数据持久化。
- 代码质量检查。
- 自动修复。
- 项目 ZIP 下载。

### P1：进阶功能

- 图片需求分析。
- 图片素材规划。
- 多分支并发图片收集。
- LangGraph 子图。
- Redis Checkpointer。
- Vue 项目自动构建。
- 项目在线预览。
- 应用截图。
- COS 文件存储。
- 项目部署。
- AI 生成过程可视化。

### P2：工程化扩展

- Docker 隔离构建。
- Agent 执行任务队列。
- 并发控制。
- 限流。
- LangSmith 追踪。
- Prometheus 监控。
- Agent 运行日志。
- 失败任务恢复。
- 人工审核与中断恢复。

------

# 第二章：技术选型

## 2.1 后端技术栈

| 技术                   | 作用                |
| ---------------------- | ------------------- |
| Python 3.12            | 主要开发语言        |
| FastAPI                | Web 后端框架        |
| Pydantic v2            | 参数校验、数据结构  |
| SQLAlchemy 2.0         | ORM                 |
| Alembic                | 数据库迁移          |
| MySQL 8                | 业务数据库          |
| Redis                  | 缓存、锁、任务协调  |
| LangChain              | 模型调用、工具封装  |
| LangGraph              | Agent 工作流编排    |
| LangGraph Checkpointer | 工作流状态持久化    |
| LangChain OpenAI       | OpenAI 兼容模型接入 |
| SSE                    | 实时流式通信        |
| HTTPX                  | 异步 HTTP 请求      |
| PyJWT                  | JWT 认证            |
| pytest                 | 自动化测试          |
| Docker                 | 隔离运行与部署      |

## 2.2 AI 技术栈

| 技术              | 使用场景                 |
| ----------------- | ------------------------ |
| ChatModel         | 大模型对话               |
| Structured Output | 结构化输出               |
| Tool Calling      | AI 调用文件操作工具      |
| Agent             | 自动执行多步任务         |
| StateGraph        | 工作流编排               |
| Conditional Edges | 条件路由                 |
| Subgraph          | 子图封装                 |
| Send              | 动态并发任务             |
| Checkpointer      | 短期对话状态持久化       |
| Store             | 跨线程长期记忆           |
| Streaming         | Token 和节点状态流式输出 |
| Middleware        | Agent 行为控制           |

## 2.3 前端技术栈

第一阶段保留原项目 Vue3 前端，不重新开发前端。

| 技术            | 作用              |
| --------------- | ----------------- |
| Vue3            | 前端框架          |
| TypeScript      | 类型系统          |
| Element Plus    | UI 组件           |
| Pinia           | 状态管理          |
| Axios           | HTTP 请求         |
| Vue Router      | 路由              |
| Fetch Streaming | POST 请求流式接收 |

前端需要适配 Python 后端的 API 地址、数据结构及 SSE 事件格式。

## 2.4 模型配置

项目使用 DeepSeek 作为主要模型，设计统一的模型工厂，避免业务代码直接依赖某一个模型供应商。

建议分配：

| 模型用途 | 任务                   |
| -------- | ---------------------- |
| 主模型   | 代码生成、代码修改     |
| 路由模型 | 判断生成类型           |
| 质检模型 | 检查代码问题           |
| 推理模型 | 复杂需求分析、修复任务 |

模型名称必须配置化，不允许硬编码在业务逻辑中。

------

# 第三章：系统架构设计

## 3.1 总体架构

```
                  Vue3 Frontend
                        |
                        |
                 FastAPI Backend
                        |
          +-------------+-------------+
          |             |             |
        API层         Service层     Auth层
          |             |             |
          +-------------+-------------+
                        |
                 LangGraph Engine
                        |
       +----------------+----------------+
       |                |                |
   Router Agent     Code Agent       Image Agent
       |                |                |
       |            Tool Calling         |
       |                |                |
       +----------------+----------------+
                        |
                  Workflow Engine
                        |
       +----------------+----------------+
       |                |                |
    MySQL             Redis             COS
       |                |                |
  业务数据          缓存/锁/记忆       文件存储
                        |
                  Build Sandbox
                        |
                    Vue Project
                        |
                 Preview / Download
```

## 3.2 分层职责

### API 层

负责：

- 接收 HTTP 请求。
- 参数校验。
- 登录态获取。
- 调用 Service。
- 返回统一响应。
- SSE 流式响应。

API 层不能直接写 SQL，也不能直接调用大模型。

### Service 层

负责：

- 应用业务逻辑。
- 用户权限校验。
- 应用生命周期管理。
- 聊天历史持久化。
- 代码生成任务管理。
- 调用 LangGraph。

### AI 层

负责：

- 模型初始化。
- Prompt 管理。
- Agent 创建。
- Tool 注册。
- LangGraph 工作流。
- 记忆管理。
- 流式输出。

### Infrastructure 层

负责：

- MySQL。
- Redis。
- 文件存储。
- COS。
- Docker。
- 外部 API。

------

# 第四章：项目目录结构

最终采用以下目录结构。

```
byu-ai-code-mother-python/
│
├── backend/
│   ├── pyproject.toml
│   ├── uv.lock
│   ├── alembic.ini
│   ├── .env.example
│   │
│   ├── src/
│   │   └── byu_ai_code_mother/
│   │       │
│   │       ├── main.py
│   │       │
│   │       ├── api/
│   │       │   ├── deps.py
│   │       │   └── v1/
│   │       │       ├── auth.py
│   │       │       ├── user.py
│   │       │       ├── app.py
│   │       │       ├── chat.py
│   │       │       ├── chat_history.py
│   │       │       └── admin.py
│   │       │
│   │       ├── core/
│   │       │   ├── config.py
│   │       │   ├── security.py
│   │       │   ├── exceptions.py
│   │       │   ├── response.py
│   │       │   └── logging.py
│   │       │
│   │       ├── models/
│   │       │   ├── user.py
│   │       │   ├── app.py
│   │       │   ├── chat_history.py
│   │       │   ├── generation_task.py
│   │       │   ├── app_file.py
│   │       │   └── app_asset.py
│   │       │
│   │       ├── schemas/
│   │       │   ├── auth.py
│   │       │   ├── user.py
│   │       │   ├── app.py
│   │       │   ├── chat.py
│   │       │   └── common.py
│   │       │
│   │       ├── repositories/
│   │       │   ├── user_repository.py
│   │       │   ├── app_repository.py
│   │       │   └── chat_repository.py
│   │       │
│   │       ├── services/
│   │       │   ├── auth_service.py
│   │       │   ├── user_service.py
│   │       │   ├── app_service.py
│   │       │   ├── chat_service.py
│   │       │   ├── generation_service.py
│   │       │   ├── build_service.py
│   │       │   └── download_service.py
│   │       │
│   │       ├── ai/
│   │       │   ├── llm/
│   │       │   │   ├── factory.py
│   │       │   │   └── model_registry.py
│   │       │   │
│   │       │   ├── prompts/
│   │       │   │   ├── router.py
│   │       │   │   ├── html.py
│   │       │   │   ├── multi_file.py
│   │       │   │   ├── vue.py
│   │       │   │   ├── repair.py
│   │       │   │   └── quality.py
│   │       │   │
│   │       │   ├── graph/
│   │       │   │   ├── state.py
│   │       │   │   ├── builder.py
│   │       │   │   ├── routing.py
│   │       │   │   ├── callbacks.py
│   │       │   │   ├── nodes/
│   │       │   │   │   ├── validate_node.py
│   │       │   │   │   ├── image_plan_node.py
│   │       │   │   │   ├── prompt_node.py
│   │       │   │   │   ├── router_node.py
│   │       │   │   │   ├── html_node.py
│   │       │   │   │   ├── multi_file_node.py
│   │       │   │   │   ├── vue_agent_node.py
│   │       │   │   │   ├── quality_node.py
│   │       │   │   │   ├── repair_node.py
│   │       │   │   │   └── build_node.py
│   │       │   │   │
│   │       │   │   └── subgraphs/
│   │       │   │       ├── image_graph.py
│   │       │   │       └── vue_agent_graph.py
│   │       │   │
│   │       │   ├── tools/
│   │       │   │   ├── file_write.py
│   │       │   │   ├── file_read.py
│   │       │   │   ├── file_modify.py
│   │       │   │   ├── file_delete.py
│   │       │   │   ├── file_list.py
│   │       │   │   └── tool_registry.py
│   │       │   │
│   │       │   └── memory/
│   │       │       ├── checkpointer.py
│   │       │       └── store.py
│   │       │
│   │       ├── infrastructure/
│   │       │   ├── database.py
│   │       │   ├── redis.py
│   │       │   ├── storage.py
│   │       │   └── sandbox.py
│   │       │
│   │       ├── workers/
│   │       │   └── generation_worker.py
│   │       │
│   │       └── utils/
│   │           ├── file_utils.py
│   │           └── zip_utils.py
│   │
│   ├── alembic/
│   └── tests/
│       ├── unit/
│       ├── integration/
│       ├── api/
│       └── agent/
│
├── frontend/
│
├── storage/
│   └── generated/
│
├── deploy/
│   ├── Dockerfile
│   └── docker-compose.yml
│
├── docs/
│   ├── architecture.md
│   ├── database.md
│   ├── api.md
│   └── agent-workflow.md
│
├── .gitignore
└── README.md
```

说明：

- `api`：只处理请求。
- `services`：业务逻辑。
- `repositories`：数据库访问。
- `ai`：AI 能力。
- `graph`：LangGraph 工作流。
- `tools`：Agent 工具。
- `infrastructure`：外部基础设施。
- `workers`：后台任务。
- `tests`：自动化测试。

不允许把所有业务写在一个 Python 文件中。

------

# 第五章：数据库设计

数据库使用 MySQL 8，所有表采用 snake_case 命名。

## 5.1 用户表 users

| 字段          | 类型         | 说明           |
| ------------- | ------------ | -------------- |
| id            | BIGINT       | 主键           |
| user_account  | VARCHAR(128) | 用户账号，唯一 |
| password_hash | VARCHAR(255) | 密码哈希       |
| user_name     | VARCHAR(128) | 用户昵称       |
| user_avatar   | VARCHAR(512) | 头像           |
| user_role     | VARCHAR(32)  | user/admin     |
| created_at    | DATETIME     | 创建时间       |
| updated_at    | DATETIME     | 更新时间       |
| is_deleted    | BOOLEAN      | 逻辑删除       |

约束：

- user_account 唯一。
- 密码必须使用安全哈希算法。
- 禁止明文保存密码。
- 用户 ID 不允许由前端指定。

## 5.2 应用表 apps

| 字段          | 类型         | 说明         |
| ------------- | ------------ | ------------ |
| id            | BIGINT       | 主键         |
| app_name      | VARCHAR(256) | 应用名称     |
| cover         | VARCHAR(512) | 封面         |
| init_prompt   | TEXT         | 初始需求     |
| code_gen_type | VARCHAR(64)  | 生成类型     |
| owner_id      | BIGINT       | 创建人       |
| deploy_key    | VARCHAR(64)  | 部署标识     |
| deployed_at   | DATETIME     | 部署时间     |
| status        | VARCHAR(32)  | 应用状态     |
| workspace_key | VARCHAR(256) | 工作空间标识 |
| created_at    | DATETIME     | 创建时间     |
| updated_at    | DATETIME     | 更新时间     |
| is_deleted    | BOOLEAN      | 逻辑删除     |

生成类型：

- HTML
- MULTI_FILE
- VUE_PROJECT

## 5.3 聊天历史表 chat_history

| 字段          | 类型        | 说明                |
| ------------- | ----------- | ------------------- |
| id            | BIGINT      | 主键                |
| app_id        | BIGINT      | 应用 ID             |
| user_id       | BIGINT      | 用户 ID             |
| generation_id | VARCHAR(64) | 生成任务 ID         |
| message       | MEDIUMTEXT  | 消息内容            |
| message_type  | VARCHAR(32) | user/assistant/tool |
| token_usage   | JSON        | Token 使用情况      |
| created_at    | DATETIME    | 创建时间            |

索引：

- idx_app_id
- idx_user_id
- idx_app_create_time

## 5.4 生成任务表 generation_tasks

用于管理每次 AI 代码生成任务。

| 字段          | 类型         | 说明              |
| ------------- | ------------ | ----------------- |
| id            | VARCHAR(64)  | 任务 ID           |
| app_id        | BIGINT       | 应用 ID           |
| user_id       | BIGINT       | 用户 ID           |
| thread_id     | VARCHAR(128) | LangGraph 线程 ID |
| status        | VARCHAR(32)  | 任务状态          |
| current_step  | VARCHAR(64)  | 当前节点          |
| retry_count   | INT          | 重试次数          |
| error_message | TEXT         | 错误信息          |
| started_at    | DATETIME     | 开始时间          |
| finished_at   | DATETIME     | 结束时间          |
| created_at    | DATETIME     | 创建时间          |

任务状态：

- PENDING
- RUNNING
- SUCCESS
- FAILED
- CANCELLED

## 5.5 项目文件表 app_files

保存项目文件元数据。

| 字段         | 类型         | 说明     |
| ------------ | ------------ | -------- |
| id           | BIGINT       | 主键     |
| app_id       | BIGINT       | 应用 ID  |
| file_path    | VARCHAR(512) | 相对路径 |
| file_name    | VARCHAR(256) | 文件名   |
| file_type    | VARCHAR(64)  | 文件类型 |
| content_hash | VARCHAR(128) | 文件哈希 |
| file_size    | BIGINT       | 文件大小 |
| version      | INT          | 文件版本 |
| created_at   | DATETIME     | 创建时间 |

实际代码文件保存在独立工作空间，数据库保存元数据和文件索引。

## 5.6 图片素材表 app_assets

用于记录 AI 收集的图片。

字段：

- id
- app_id
- category
- image_url
- description
- source
- status
- created_at

图片分类：

- CONTENT
- ILLUSTRATION
- DIAGRAM
- LOGO

## 5.7 部署表 deployments

用于保存部署记录。

字段：

- id
- app_id
- deploy_key
- deploy_url
- status
- deployed_at
- created_at

## 5.8 数据库设计原则

1. 应用数据必须绑定创建用户。
2. 每次查询都必须考虑用户权限。
3. 删除使用逻辑删除。
4. 对话历史支持游标分页。
5. 生成任务需要有独立状态。
6. 数据库事务只负责数据库操作，不允许在数据库事务中长时间等待模型生成。
7. 对生成请求使用唯一 request_id 实现幂等。

------

# 第六章：API 接口设计

统一接口前缀：

`/api/v1`

## 6.1 用户模块

| 方法 | 路径           | 说明         |
| ---- | -------------- | ------------ |
| POST | /auth/register | 用户注册     |
| POST | /auth/login    | 用户登录     |
| GET  | /auth/me       | 获取当前用户 |
| POST | /auth/logout   | 用户退出     |

登录成功返回 JWT。

后端通过 FastAPI Depends 获取当前用户。

## 6.2 应用模块

| 方法   | 路径                        | 说明             |
| ------ | --------------------------- | ---------------- |
| POST   | /apps                       | 创建应用         |
| GET    | /apps                       | 分页查询我的应用 |
| GET    | /apps/{app_id}              | 获取应用详情     |
| PATCH  | /apps/{app_id}              | 更新应用         |
| DELETE | /apps/{app_id}              | 删除应用         |
| GET    | /apps/{app_id}/files        | 获取项目文件列表 |
| GET    | /apps/{app_id}/files/{path} | 获取文件内容     |
| GET    | /apps/{app_id}/download     | 下载 ZIP         |

## 6.3 AI 对话模块

| 方法 | 路径                                | 说明              |
| ---- | ----------------------------------- | ----------------- |
| POST | /apps/{app_id}/chat/stream          | AI 对话与代码生成 |
| GET  | /apps/{app_id}/chat-history         | 获取聊天历史      |
| GET  | /generations/{generation_id}        | 查询生成任务      |
| POST | /generations/{generation_id}/cancel | 取消生成任务      |

流式接口使用 POST + SSE。

这样可以传递复杂 JSON 请求，并且可以在请求头中携带 JWT。

## 6.4 项目构建模块

| 方法 | 路径                        | 说明         |
| ---- | --------------------------- | ------------ |
| POST | /apps/{app_id}/build        | 构建项目     |
| GET  | /apps/{app_id}/build/status | 获取构建状态 |
| GET  | /apps/{app_id}/preview      | 项目预览     |
| POST | /apps/{app_id}/deploy       | 部署应用     |

## 6.5 聊天请求示例

```
{
  "message": "帮我生成一个电商网站，包含商品列表、购物车和登录页面",
  "conversation_id": "conversation_001",
  "client_request_id": "request_001"
}
```

后端需要：

1. 验证用户身份。
2. 查询应用。
3. 检查应用归属。
4. 检查生成任务是否重复。
5. 保存用户消息。
6. 创建生成任务。
7. 调用 LangGraph。
8. 流式输出结果。
9. 保存最终 AI 消息。

------

# 第七章：LangChain 模型层设计

## 7.1 模型工厂

统一封装模型初始化。

文件：

`ai/llm/factory.py`

要求：

- 支持 OpenAI 兼容接口。
- 支持 DeepSeek。
- 支持 Ollama。
- 支持不同模型配置。
- 支持流式调用。
- 支持超时。
- 支持重试。
- API Key 从环境变量读取。

业务代码不允许到处初始化 ChatOpenAI。

## 7.2 模型配置

环境变量：

```
LLM_PROVIDER=openai_compatible
LLM_API_KEY=your_api_key
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-chat
LLM_REASONING_MODEL=your_reasoning_model
LLM_TEMPERATURE=0.2
LLM_TIMEOUT=120
```

具体模型名称以供应商实际可用模型为准。

## 7.3 结构化输出

模型路由、图片规划、质量检查都应该使用结构化输出。

例如代码生成类型：

```
from typing import Literal
from pydantic import BaseModel, Field


class CodeGenDecision(BaseModel):

    generation_type: Literal[
        "html",
        "multi_file",
        "vue_project"
    ]

    reason: str = Field(
        description="选择该生成类型的原因"
    )
```

使用模型的结构化输出能力获得结果。

如果供应商不支持严格结构化输出，需要增加 JSON 解析和 Pydantic 校验的兼容方案。

## 7.4 Prompt 管理

每一种任务使用独立 Prompt。

不允许将所有 Prompt 写在一个 Python 文件中。

需要维护：

- 路由 Prompt。
- HTML 生成 Prompt。
- 多文件生成 Prompt。
- Vue 项目生成 Prompt。
- 文件修改 Prompt。
- 代码质量检查 Prompt。
- 代码修复 Prompt。
- 图片规划 Prompt。

Prompt 需要版本管理，后续可以通过测试集评估不同版本的效果。

------

# 第八章：LangGraph 工作流设计

这是整个项目最核心的模块。

## 8.1 工作流目标

将 AI 代码生成过程拆分为多个职责明确的节点。

每个节点只负责一件事情。

工作流负责节点之间的执行顺序、状态传递、分支路由、并发和循环。

## 8.2 核心 State 设计

文件：

`ai/graph/state.py`

使用 TypedDict 定义工作流状态。

建议字段：

| 字段            | 类型         | 作用        |
| --------------- | ------------ | ----------- |
| messages        | Message 列表 | 对话消息    |
| user_id         | int          | 用户 ID     |
| app_id          | int          | 应用 ID     |
| generation_id   | str          | 生成任务 ID |
| original_prompt | str          | 原始需求    |
| enhanced_prompt | str          | 增强 Prompt |
| generation_type | str          | 生成类型    |
| image_plan      | dict         | 图片规划    |
| content_images  | list         | 内容图片    |
| illustrations   | list         | 插画        |
| diagrams        | list         | 架构图      |
| logos           | list         | Logo        |
| file_manifest   | list         | 文件清单    |
| quality_result  | dict         | 质检结果    |
| retry_count     | int          | 重试次数    |
| build_result    | dict         | 构建结果    |
| current_step    | str          | 当前节点    |
| status          | str          | 执行状态    |
| error_message   | str          | 错误信息    |

注意：

- messages 使用 LangGraph 消息 reducer。
- 多个并发节点不能无规则地同时覆盖同一个 State 字段。
- 并发结果应写入独立字段，再统一聚合。
- 大型源代码文件尽量保存在工作空间，State 中保存文件路径、版本和清单，避免 Checkpoint 过大。

## 8.3 主工作流

```
flowchart TD
    A([START]) --> B[validate_request]
    B --> C[image_plan]
    C --> D1[content_image_collector]
    C --> D2[illustration_collector]
    C --> D3[diagram_collector]
    C --> D4[logo_collector]
    D1 --> E[image_aggregator]
    D2 --> E
    D3 --> E
    D4 --> E
    E --> F[prompt_enhancer]
    F --> G[router]
    G --> H{generation_type}
    H -->|HTML| I[html_generator]
    H -->|MULTI_FILE| J[multi_file_generator]
    H -->|VUE_PROJECT| K[vue_agent]
    I --> L[quality_check]
    J --> L
    K --> L
    L --> M{质量是否通过}
    M -->|通过| N{是否 Vue}
    M -->|不通过且可重试| O[repair_node]
    M -->|重试次数耗尽| P[failed]
    O --> L
    N -->|是| Q[project_builder]
    N -->|否| R[persist_result]
    Q --> R
    R --> S([END])
    P --> S
```

第一阶段可以暂时跳过图片收集，先完成主干代码生成流程。图片功能在后续阶段接入，不影响架构设计。

## 8.4 节点职责

### 节点一：validate_request

负责：

- 验证用户输入。
- 检查应用权限。
- 初始化 State。
- 读取已有文件清单。
- 获取应用生成类型。
- 检查是否有正在运行的生成任务。

### 节点二：image_plan

负责分析用户的需求。

判断是否需要：

- 商品图片。
- 人物插画。
- 网站 Logo。
- 架构图。

输出结构化图片计划。

### 节点三：并发图片收集

四个独立节点：

- content_image_collector
- illustration_collector
- diagram_collector
- logo_collector

每个节点负责一种素材。

可以通过 LangGraph 并行分支执行。

### 节点四：image_aggregator

负责：

- 汇总图片。
- 去重。
- 过滤无效图片。
- 生成统一图片清单。
- 更新 State。

### 节点五：prompt_enhancer

将原始需求和图片素材整合。

例如：

用户需求：

"生成一个运动鞋电商网站。"

增强后：

- 使用现代化电商设计。
- 包含导航栏。
- 包含商品列表。
- 包含商品详情。
- 包含购物车。
- 使用提供的商品图片。
- 保持页面响应式。
- 统一设计风格。

### 节点六：router

根据需求选择：

- HTML
- MULTI_FILE
- VUE_PROJECT

要求：

1. 使用结构化输出。
2. 对无效类型进行校验。
3. 模型调用失败时使用可配置的默认类型或返回明确错误。
4. 路由结果持久化到应用记录。

### 节点七：代码生成

根据类型进入不同节点。

HTML：

生成完整单文件 HTML。

MULTI_FILE：

生成：

- index.html
- style.css
- script.js

VUE_PROJECT：

调用 Vue Agent，通过工具逐个创建文件。

### 节点八：quality_check

执行多层质量检查：

第一层：文件检查。

- 是否存在入口文件。
- 文件是否为空。
- 文件数量是否异常。
- 是否存在重复文件。

第二层：静态检查。

- 文件格式。
- HTML 基础结构。
- JSON 格式。
- Vue 文件基本结构。
- 必要的项目配置。

第三层：构建检查。

Vue 项目执行 npm install 或 npm ci，以及 npm run build。

第四层：AI 代码检查。

检查：

- 需求是否完成。
- 是否有明显逻辑错误。
- 是否有遗漏页面。
- 是否有明显安全问题。

### 节点九：repair_node

如果质检失败：

1. 获取错误列表。
2. 读取相关文件。
3. 构建修复 Prompt。
4. 让 Agent 调用修改工具。
5. 重新执行质量检查。

最多重试两次。

禁止无限循环。

质检异常不能默认判定为通过。

### 节点十：project_builder

只负责 Vue 项目的构建。

执行：

```
npm ci
npm run build
```

验证：

```
dist/
```

必须在独立构建环境中运行，不能直接信任模型生成的脚本。

## 8.5 条件路由

至少实现以下条件：

- HTML 路由。
- 多文件路由。
- Vue 路由。
- 质量检查通过路由。
- 质量检查失败路由。
- 最大重试次数判断。
- Vue 构建路由。

## 8.6 子图设计

后续将以下流程独立为子图：

**ImageSubGraph**

负责图片规划、并发收集和图片聚合。

**VueAgentSubGraph**

负责 Vue 项目文件生成、修改和工具调用。

主图只负责协调子图，不直接承担所有内部操作。

## 8.7 工作流可视化

必须能够输出 Mermaid 图。

开发阶段检查：

- 节点是否注册。
- 边是否正确。
- 条件路由是否正确。
- 是否存在死循环。
- 是否存在无法到达的节点。

------

# 第九章：Agent 工具系统

这是项目区别于普通 AI 代码生成应用的重要部分。

## 9.1 工具设计

使用 LangChain @tool 定义工具。

工具清单：

| 工具            | 功能           |
| --------------- | -------------- |
| write_file      | 创建或写入文件 |
| read_file       | 读取文件       |
| modify_file     | 修改文件       |
| delete_file     | 删除文件       |
| list_files      | 查看目录       |
| inspect_project | 分析项目结构   |

## 9.2 write_file

输入：

- relative_file_path
- content

行为：

1. 获取当前 app_id。
2. 获取应用工作空间。
3. 验证相对路径。
4. 检查文件类型。
5. 创建父目录。
6. 写入文件。
7. 计算文件哈希。
8. 更新文件清单。
9. 返回执行结果。

## 9.3 read_file

输入：

- relative_file_path

行为：

1. 验证文件路径。
2. 检查文件是否存在。
3. 检查文件是否属于当前应用。
4. 限制读取文件大小。
5. 返回文件内容。

## 9.4 modify_file

输入：

- relative_file_path
- old_content
- new_content

行为：

1. 读取文件。
2. 查找旧内容。
3. 校验替换目标。
4. 执行替换。
5. 写入新文件。
6. 记录版本变化。

不能因为找不到旧内容就直接覆盖整个文件。

## 9.5 delete_file

输入：

- relative_file_path

行为：

1. 验证路径。
2. 检查文件存在。
3. 检查是否属于当前工作空间。
4. 检查是否属于受保护文件。
5. 执行删除。
6. 更新文件清单。

## 9.6 文件安全要求

所有工具必须遵循：

- 禁止任意绝对路径访问。
- 禁止 ../ 路径穿越。
- 解析真实路径后再次验证工作空间归属。
- 检查符号链接。
- 限制文件大小。
- 限制可操作的文件扩展名。
- 禁止读取 .env、私钥和系统敏感文件。
- 每个 app 使用独立工作空间。
- 所有文件操作记录日志。

工作空间示例：

```
storage/generated/
    user_001/
        app_1001/
            index.html
            style.css
            script.js

    user_002/
        app_1002/
            package.json
            index.html
            src/
```

任何工具都不允许操作其他用户的目录。

## 9.7 Tool Calling 流程

```
用户发送需求
      |
      v
   Vue Agent
      |
      v
   ChatModel
      |
      v
 判断是否调用工具
      |
   +--+------+
   |         |
  是         否
   |         |
   v         v
 ToolNode   返回结果
   |
   v
 执行文件操作
   |
   v
 返回 ToolMessage
   |
   v
 Agent 继续思考
   |
   v
 完成任务
```

工具调用必须有上限，防止 Agent 无限循环。

------

# 第十章：记忆与持久化

## 10.1 两种记忆必须区分

第一种：LangGraph Checkpointer。

负责保存同一线程的工作流状态。

第二种：Store。

负责跨线程长期记忆。

不要把二者混为一谈。

## 10.2 Thread ID 设计

建议：

```
user:{user_id}:app:{app_id}:conversation:{conversation_id}
```

不能只使用 app_id 作为所有会话的唯一标识。

同一应用可以存在不同会话。

同时必须在每次执行前校验用户是否拥有该应用，不能仅凭 thread_id 判断权限。

## 10.3 记忆存储

开发阶段：

- InMemorySaver：用于单元测试。
- SQLite Checkpointer：用于本地持久化测试。

生产阶段：

- Redis Checkpointer。
- Redis Store。

业务聊天记录仍以 MySQL 为主要数据来源。

## 10.4 记忆恢复测试

测试步骤：

1. 用户发送消息。
2. 保存工作流状态。
3. 关闭后端。
4. 重启后端。
5. 使用相同 thread_id。
6. 继续发送消息。
7. 检查历史上下文是否恢复。

必须验证不同用户、不同应用和不同会话之间的记忆隔离。

------

# 第十一章：SSE 流式通信

## 11.1 目标

用户发送需求后，不等待整个生成流程完成，而是实时接收：

- AI 输出内容。
- 当前执行节点。
- 工具调用信息。
- 文件生成信息。
- 质量检查结果。
- 构建状态。
- 最终结果。

## 11.2 后端事件设计

统一事件类型：

| 事件           | 作用         |
| -------------- | ------------ |
| run_started    | 任务开始     |
| progress       | 进度更新     |
| node_started   | 节点开始     |
| node_finished  | 节点结束     |
| token          | 模型文本     |
| tool_started   | 工具开始     |
| tool_finished  | 工具结束     |
| file_written   | 文件写入     |
| quality_result | 质量检查结果 |
| build_result   | 构建结果     |
| error          | 发生错误     |
| done           | 任务完成     |

## 11.3 SSE 格式

```
event: run_started
data: {"generation_id":"task_001"}

event: progress
data: {"step":"code_generator"}

event: token
data: {"delta":"正在生成项目代码"}

event: tool_started
data: {"tool":"write_file"}

event: file_written
data: {"path":"src/App.vue"}

event: quality_result
data: {"passed":true}

event: done
data: {"status":"success"}
```

## 11.4 实现要求

后端使用：

- LangGraph 异步流式接口。
- FastAPI StreamingResponse 或 sse-starlette。
- 异步生成器。

需要整合：

- messages：模型 Token。
- updates：节点状态更新。
- custom：业务进度和工具事件。

前端使用 Fetch Streaming 解析 POST SSE。

必须处理：

- 客户端断开。
- 网络中断。
- 超时。
- 错误事件。
- 重复事件。
- 任务取消。
- 流结束事件。

------

# 第十二章：代码构建与预览

## 12.1 HTML 项目

直接通过安全的静态文件预览服务展示 HTML。

## 12.2 多文件项目

检查三个文件是否齐全：

- index.html
- style.css
- script.js

通过静态预览服务展示。

## 12.3 Vue 项目

执行：

```
npm ci
npm run build
```

生成：

```
dist/
```

## 12.4 构建安全

必须使用 Docker 或其他隔离环境执行构建。

要求：

- 限制 CPU。
- 限制内存。
- 限制运行时间。
- 限制磁盘空间。
- 限制网络访问。
- 不挂载宿主机敏感目录。
- 不以 root 权限运行。
- 不允许 AI 任意执行 Shell 命令。

禁止直接把 AI 输出的命令交给宿主机执行。

## 12.5 项目下载

将工作空间压缩为 ZIP。

下载前必须检查：

- 是否属于当前用户。
- 项目是否存在。
- 是否包含敏感文件。
- 是否存在异常符号链接。

------

# 第十三章：异常处理与可靠性设计

## 13.1 模型调用异常

需要处理：

- API Key 错误。
- 网络连接失败。
- 模型超时。
- 限流。
- Token 超限。
- 返回格式错误。

## 13.2 Agent 异常

需要处理：

- 工具调用失败。
- 文件操作失败。
- 工具参数错误。
- 工具重复调用。
- Agent 超过执行上限。
- Graph Recursion Limit。

## 13.3 工作流异常

需要处理：

- 节点执行失败。
- Checkpointer 保存失败。
- 并发节点部分失败。
- 任务中断。
- 质量检查失败。
- 自动修复失败。

## 13.4 重试策略

区分：

**临时错误**

例如网络超时，可以进行有限次重试。

**业务错误**

例如路径越权、参数错误，禁止重试。

**质量错误**

将错误反馈给 Agent，执行定向修复。

每次重试都必须记录原因和次数。

------

# 第十四章：测试体系

项目必须建立完整测试体系，不能只看页面是否能运行。

## 14.1 单元测试

测试：

- Pydantic 参数校验。
- JWT。
- 用户权限。
- 文件工具。
- Prompt。
- 路由模型。
- State 更新。
- 条件边。
- 代码质量检查。

## 14.2 集成测试

测试：

- FastAPI + MySQL。
- FastAPI + Redis。
- LangChain + 模型。
- LangGraph + Checkpointer。
- Agent + ToolNode。
- 生成任务 + SSE。

## 14.3 Agent 测试

必须设计以下场景：

| 测试场景       | 预期结果       |
| -------------- | -------------- |
| 简单静态页面   | HTML           |
| 三文件网站     | MULTI_FILE     |
| 复杂后台系统   | VUE_PROJECT    |
| 修改已有文件   | 正确修改       |
| 删除普通文件   | 正确删除       |
| 读取不存在文件 | 返回错误       |
| 路径穿越       | 拒绝执行       |
| 质检失败       | 进入修复节点   |
| 修复两次仍失败 | 任务失败       |
| 构建失败       | 返回构建日志   |
| 模型超时       | 有明确异常状态 |
| 重启服务       | 恢复持久化会话 |

## 14.4 性能测试

使用：

- Postman：接口功能测试。
- JMeter：并发压力测试。
- pytest：自动化测试。
- Playwright：前端端到端测试。

关注：

- API 响应时间。
- 模型首 Token 时间。
- 总生成时间。
- 并发生成任务数量。
- Redis 命中率。
- 数据库查询效率。
- SSE 断连率。
- 构建成功率。

------

# 第十五章：开发阶段与任务安排

严格按照以下顺序开发。

## 阶段 01：项目初始化

任务：

1. 创建 GitHub 仓库。
2. 创建 Python 项目。
3. 配置 uv。
4. 配置 pyproject.toml。
5. 配置 FastAPI。
6. 配置 Pydantic Settings。
7. 配置日志。
8. 创建统一异常处理。
9. 编写健康检查接口。

验收：

- 项目可以启动。
- Swagger 可以访问。
- 环境变量正常读取。
- pytest 可以运行。
- GitHub 首次提交成功。

## 阶段 02：数据库与基础架构

任务：

1. MySQL 连接。
2. SQLAlchemy 2.0。
3. AsyncSession。
4. Alembic。
5. Redis 连接。
6. Repository 层。
7. 基础模型。

验收：

- 数据库连接成功。
- 能创建表。
- 能新增、查询、更新、删除数据。
- Alembic 迁移成功。

## 阶段 03：用户系统

任务：

1. 用户注册。
2. 用户登录。
3. 密码哈希。
4. JWT。
5. 当前用户依赖。
6. 权限验证。
7. 用户信息接口。

验收：

- 未登录无法访问受保护接口。
- JWT 过期后无法访问。
- 用户只能访问自己的应用。
- 用户密码不明文存储。

## 阶段 04：应用业务模块

任务：

1. 应用创建。
2. 应用查询。
3. 应用分页。
4. 应用更新。
5. 应用删除。
6. 应用详情。
7. 创建应用时的生成类型选择。

验收：

- 完成应用 CRUD。
- 应用与用户关联。
- 越权访问被拒绝。

## 阶段 05：LangChain 模型接入

任务：

1. 创建模型工厂。
2. 配置 DeepSeek。
3. 普通模型调用。
4. 流式模型调用。
5. Structured Output。
6. Prompt 管理。
7. 异常处理。

验收：

- 能调用模型。
- 能获得结构化输出。
- 能切换模型。
- API Key 不泄漏。

## 阶段 06：LangGraph 基础工作流

任务：

1. 定义 State。
2. 创建 StateGraph。
3. 创建 Node。
4. 创建 Edge。
5. 创建 Conditional Edge。
6. 实现生成类型路由。
7. 实现 HTML 生成。
8. 实现多文件生成。

验收：

- 工作流完整执行。
- 路由正确。
- State 正常传递。
- 能生成 HTML 文件。
- 能生成三个独立文件。

## 阶段 07：Agent 工具系统

任务：

1. 定义 @tool。
2. 实现文件写入。
3. 实现文件读取。
4. 实现文件修改。
5. 实现文件删除。
6. 实现目录查询。
7. 注册工具。
8. 创建 Vue Agent。
9. 完成工具调用循环。

验收：

- AI 能主动调用工具。
- 工具执行结果能够返回模型。
- 能生成 Vue 项目文件。
- 能根据用户指令修改文件。
- 路径安全测试通过。

## 阶段 08：记忆系统

任务：

1. Checkpointer。
2. thread_id。
3. Redis 持久化。
4. 多轮对话。
5. 不同应用记忆隔离。
6. 服务重启恢复。

验收：

- 同一线程能够延续历史对话。
- 不同线程记忆隔离。
- 重启后仍能恢复。

## 阶段 09：代码质量检查与自动修复

任务：

1. 文件扫描。
2. 代码静态检查。
3. LLM 代码质检。
4. 构建检查。
5. 失败路由。
6. 修复 Agent。
7. 最大重试限制。

验收：

- 能识别错误。
- 能反馈错误给 Agent。
- 能自动修改文件。
- 能重新检查。
- 超过重试上限能够正确终止。

## 阶段 10：SSE 流式输出

任务：

1. LangGraph 异步执行。
2. Token 流式输出。
3. 节点进度事件。
4. 工具调用事件。
5. 文件生成事件。
6. 构建状态事件。
7. 前端接入。
8. 断连处理。

验收：

- 页面能够实时显示生成内容。
- 能展示 Agent 工具调用。
- 能展示生成步骤。
- 任务结束正确发送 done。

## 阶段 11：图片素材系统

任务：

1. 图片规划。
2. 图片搜索服务。
3. 图片分类。
4. 并发收集。
5. 图片去重。
6. 图片聚合。
7. Prompt 整合。

验收：

- 不同图片收集节点能够并发执行。
- 聚合节点能够整合结果。
- 生成的页面能够使用素材。

## 阶段 12：项目构建与下载

任务：

1. Docker 构建环境。
2. Vue 项目构建。
3. 构建日志。
4. 构建状态。
5. ZIP 下载。
6. 静态预览。

验收：

- Vue 项目可以成功构建。
- 构建失败可以定位。
- ZIP 能够正常下载。
- 用户只能访问自己的项目。

## 阶段 13：部署与工程化

任务：

1. Docker Compose。
2. 后端部署。
3. MySQL 部署。
4. Redis 部署。
5. COS 集成。
6. Nginx。
7. 日志。
8. 监控。
9. 限流。
10. 安全检查。

验收：

- 系统能够在 Linux 部署。
- Docker 重启后数据正常。
- API 正常。
- SSE 正常。
- 代码生成正常。

------

# 第十六章：Git 开发规范

建议采用：

```
main
  |
  +-- develop
         |
         +-- feature/project-init
         +-- feature/user-auth
         +-- feature/app-crud
         +-- feature/langchain
         +-- feature/langgraph
         +-- feature/agent-tools
         +-- feature/sse
         +-- feature/build
```

提交信息示例：

```
feat: initialize FastAPI project
feat: implement JWT authentication
feat: add application CRUD
feat: integrate DeepSeek model
feat: implement LangGraph workflow
feat: add file operation tools
feat: implement SSE streaming
fix: prevent workspace path traversal
test: add agent workflow tests
```

每个阶段必须：

1. 完成代码。
2. 通过测试。
3. 更新 README。
4. Git 提交。
5. 记录遗留问题。

------

# 第十七章：环境配置

## 17.1 本地开发环境

推荐：

- Windows 11。
- Python 3.12。
- uv。
- PyCharm 或 VS Code。
- MySQL 8。
- Redis。
- Docker Desktop。
- Node.js LTS。
- Git。
- Postman。

## 17.2 环境变量

`.env.example`

```
APP_NAME=Yu AI Code Mother Python
APP_ENV=development
APP_DEBUG=true
APP_SECRET_KEY=replace_me

DATABASE_URL=mysql+asyncmy://root:password@localhost:3306/yu_ai_code_mother

REDIS_URL=redis://localhost:6379/0

LLM_API_KEY=
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-chat
LLM_TEMPERATURE=0.2

CODE_OUTPUT_ROOT=./storage/generated

JWT_SECRET_KEY=replace_me
JWT_EXPIRE_MINUTES=120

MAX_AGENT_ITERATIONS=20
MAX_REPAIR_ATTEMPTS=2
MAX_GENERATION_SECONDS=600

LANGSMITH_TRACING=false
LANGSMITH_API_KEY=
```

真实 `.env` 必须加入 `.gitignore`。

## 17.3 依赖安装建议

使用 uv 管理依赖，不直接使用系统 Python 安装。

基础依赖：

```
uv add fastapi "uvicorn[standard]"
uv add pydantic pydantic-settings
uv add sqlalchemy asyncmy alembic
uv add redis
uv add langchain langgraph langchain-openai
uv add httpx
uv add sse-starlette
uv add pyjwt "pwdlib[argon2]"
uv add python-multipart
```

后续按阶段添加：

```
uv add langgraph-checkpoint-redis
uv add cos-python-sdk-v5
uv add langsmith
uv add playwright
```

测试依赖：

```
uv add --dev pytest pytest-asyncio pytest-cov
uv add --dev ruff mypy
```

安装后执行：

```
uv lock
uv sync
```

具体兼容版本以安装时的官方包依赖解析为准，保留 uv.lock，确保环境可复现。

------

# 第十八章：最终项目验收标准

项目最终必须达到以下标准。

## 18.1 业务验收

- ​

  用户注册登录。

- ​

  JWT 鉴权。

- ​

  应用 CRUD。

- ​

  应用权限隔离。

- ​

  AI 对话。

- ​

  HTML 生成。

- ​

  多文件生成。

- ​

  Vue 项目生成。

- ​

  多轮对话。

- ​

  文件工具调用。

- ​

  文件修改。

- ​

  文件删除。

- ​

  自动质检。

- ​

  自动修复。

- ​

  SSE 流式输出。

- ​

  项目预览。

- ​

  项目下载。

## 18.2 Agent 验收

- ​

  StateGraph。

- ​

  Conditional Edges。

- ​

  Structured Output。

- ​

  Tool Calling。

- ​

  ToolNode。

- ​

  Agent 循环。

- ​

  Subgraph。

- ​

  并发节点。

- ​

  Send。

- ​

  Checkpointer。

- ​

  Store。

- ​

  Streaming。

- ​

  Retry。

- ​

  Interrupt。

## 18.3 工程化验收

- ​

  SQLAlchemy 异步操作。

- ​

  Alembic 迁移。

- ​

  Redis。

- ​

  Docker。

- ​

  pytest。

- ​

  日志。

- ​

  异常处理。

- ​

  API 文档。

- ​

  限流。

- ​

  文件安全。

- ​

  构建隔离。

- ​

  Linux 部署。

## 18.4 简历项目成果

最终能够形成以下项目描述：

**Yu AI Code Mother Python｜AI 驱动的代码生成平台**

技术栈：Python、FastAPI、LangChain、LangGraph、MySQL、Redis、SQLAlchemy、Vue3、Docker。

项目介绍：

基于 LangChain 和 LangGraph 构建的 AI 代码生成平台，支持自然语言需求理解、智能生成类型路由、HTML/多文件/Vue 项目生成、Agent 工具调用、文件操作、代码质量检查及自动修复。

核心工作：

1. 基于 LangGraph StateGraph 设计多节点代码生成工作流，使用条件路由、并发节点及子图实现复杂任务编排。
2. 基于 LangChain Tool Calling 构建文件操作 Agent，实现项目文件的创建、读取、修改和删除。
3. 基于 LangGraph Checkpointer 与 Redis 实现会话状态持久化，支持多轮对话和工作流恢复。
4. 基于 FastAPI StreamingResponse 实现 SSE 流式通信，实时传输模型输出、节点进度及工具调用状态。
5. 构建代码质量检查和自动修复流程，通过错误反馈、有限重试和项目构建验证提高生成结果的可靠性。
6. 使用 Docker 隔离生成项目的构建执行环境，限制资源和文件访问，降低代码执行风险。

注意：以上是最终目标描述，只有真正完成并验证的功能才能写入简历，性能数据必须通过实际测试获得。

------

# 第十九章：开发过程中的重要约束

以下规则在整个项目开发过程中必须遵守。

1. 不允许将整个项目交给 AI 一次性生成。
2. 不允许跳过数据库设计直接写业务。
3. 不允许把 LangGraph 工作流写在 API Controller 中。
4. 不允许在业务代码中到处初始化模型。
5. 不允许将用户输入直接拼接为任意系统命令。
6. 不允许 Agent 任意访问宿主机文件。
7. 不允许无限制调用工具。
8. 不允许无限重试。
9. 不允许把用户聊天历史和 LangGraph Checkpointer 混为一谈。
10. 不允许只做演示而不编写测试。
11. 不允许将密钥提交到 GitHub。
12. 不允许在没有完成前一个阶段验收的情况下进入下一个阶段。
13. 不允许为了使用某个框架而引入不必要的复杂架构。
14. 不允许将模型返回的结果未经校验就当作可信代码。
15. 所有生成任务必须具有独立任务 ID、状态和日志。

------

# 第二十章：官方技术资料

开发时优先查阅官方文档，不依赖过时教程。

| 技术                  | 官方资料                                                     |
| --------------------- | ------------------------------------------------------------ |
| Python                | <https://docs.python.org/3/>                                 |
| FastAPI               | <https://fastapi.tiangolo.com/>                              |
| Pydantic              | <https://docs.pydantic.dev/>                                 |
| SQLAlchemy            | <https://docs.sqlalchemy.org/>                               |
| Alembic               | <https://alembic.sqlalchemy.org/>                            |
| LangChain             | <https://docs.langchain.com/oss/python/langchain/overview>   |
| LangChain Tools       | <https://docs.langchain.com/oss/python/langchain/tools>      |
| LangGraph             | <https://docs.langchain.com/oss/python/langgraph/overview>   |
| LangGraph Graph API   | <https://docs.langchain.com/oss/python/langgraph/use-graph-api> |
| LangGraph Persistence | <https://docs.langchain.com/oss/python/langgraph/persistence> |
| LangGraph Streaming   | <https://docs.langchain.com/oss/python/langgraph/streaming>  |
| Redis                 | <https://redis.io/docs/latest/>                              |
| Docker                | <https://docs.docker.com/>                                   |
| pytest                | <https://docs.pytest.org/>                                   |

------

# 项目最终交付目标

最终交付的不仅是一套 Python 代码，而是一套完整的 AI Agent 应用工程。

需要具备：

1. 可以运行的 Python 后端。
2. 可以正常交互的 Vue3 前端。
3. 完整的 MySQL 数据库。
4. 完整的 LangChain 模型与工具层。
5. 完整的 LangGraph 工作流。
6. 可持久化的 Agent 记忆。
7. 可运行的文件操作工具。
8. 可流式展示的生成过程。
9. 可自动检查和修复的代码生成能力。
10. 完整测试及 Docker 部署能力。

**最终目标：从用户输入一句自然语言，到系统自动生成一个可以运行、可以修改、可以构建和预览的完整前端项目，形成完整闭环。**