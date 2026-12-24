# BYU AI Code Mother · Python

[需求文档](需求文档.md) · [阶段 0 源码映射](docs/源码映射.md) · [阶段 2 用户和应用管理](docs/用户和应用管理.md) · [阶段 3 AI 模型与对话](docs/AI模型与对话.md) · [阶段 4 AI 代码生成](docs/AI代码生成.md) · [阶段 5 文件工具调用](docs/文件工具调用.md) · [阶段 6 LangGraph 工作流](docs/LangGraph工作流.md) · [阶段 7 工作流业务整合](docs/工作流业务整合.md) · [阶段 8 Vue 工程构建](docs/Vue工程构建.md) · [阶段 9 LangGraph 子图与并行工作流](docs/LangGraph子图与并行工作流.md) · [阶段 10 前端整合](docs/前端整合.md)

当前完成阶段 10。登录后在首页输入需求，系统自动选择项目类型、创建应用并开始执行。应用对话支持只读问答、创建和修改，展示工作流进度、源码、历史版本和网站预览。可暂停、继续、取消任务或重试可恢复的失败。关闭页面后后台继续运行，从“我的应用”重新进入即可查看进度。执行前会先规划内容配图、插画、架构图与 Logo 四类图片任务，四个独立子图并行收集后统一聚合；Vue 工程在本地 Docker 中执行 npm install 与 npm run build，校验并保存 dist 后直接预览构建产物。代码页支持直接编辑现有文件并保存为新版本（Vue 工程会重新构建），任意历史版本都可以下载为 ZIP。

[工作流实验室](http://127.0.0.1:5173/#workflow)保留独立试跑功能，结果仅在当前页面可见；其中的 Vue 工程同样会经过真实构建。

## 本地启动

需要 Python 3.12+、uv、Node.js 20.19+（22 系列请用 22.12+）、npm、Docker Engine 或 Docker Desktop 和已运行的 Docker Compose v2。以下命令从仓库根目录执行，示例使用 PowerShell。

Vue 工程构建需要本地镜像 `node:22-bookworm-slim` 和可访问 npm 仓库的网络。镜像不会自动拉取，首次使用前执行 `docker pull node:22-bookworm-slim`。HTML 和多文件模式不使用 Docker。

默认配置仅用于本机开发。可按需复制根目录的 `.env.example` 为 `.env`，由 Compose 与后端共同读取。已有外部 MySQL / Redis 时，填写实际参数、确保目标数据库已创建并跳过 Compose 命令。请使用单独的开发数据库。

登录和注册默认勾选“保持登录”，同一浏览器在 7 天内可自动恢复登录。首次升级需重新登录一次才能启用。公用设备建议取消勾选，此时登录仅保留在当前标签页。退出会撤销当前账号的所有登录会话。

建议使用 `python -c "import secrets; print(secrets.token_urlsafe(48))"` 生成独立密钥，写入根目录 `.env` 中的 `JWT_SECRET`。未设置时后端会在启动时生成临时密钥，重启会使之前的令牌失效。多进程运行需配置相同的密钥。请勿提交 `.env` 或代码目录。`JWT_TTL_MINUTES` 控制访问令牌有效期，`REMEMBER_DAYS` 控制保持登录天数。生产环境使用 HTTPS 并设置 `COOKIE_SECURE=true`。

使用对话或生成代码时，在根目录 `.env` 增加 `DEEPSEEK_API_KEY` 并重启后端。仅在后端配置密钥。未配置时可继续使用应用管理和历史查询。模型、超时和记忆窗口见 [.env.example](.env.example)。从旧版升级也需执行以下依赖安装和迁移命令。请同时备份数据库和 `CODE_ROOT` 下的版本目录。

首页默认使用模型选型，再启动工作流。手动选择 HTML、多文件或 Vue 可跳过选型请求。生成时会把应用初始需求、最近对话和本次要求发给配置的模型服务。HTML 和多文件模式会附带最新源码。Vue 模式通过工具按需读取文件，需要模型支持流式工具调用。生成后质检可能向模型发送项目源码。意图识别、生成、质检和重试都可能产生模型费用。请勿放入密钥或敏感数据。

Vue 质检通过后会在 Docker 容器中安装依赖并执行 `vite build`：安装阶段只访问配置的 npm 仓库并禁用生命周期脚本，构建阶段断网、只读、非 root、限额。生成的 npm 脚本和 Vite 配置不会在主机上运行。构建成功才保存新版本并预览 dist；失败会显示原因且保留旧版本。npm 仓库与超时见 `.env.example` 的 `VUE_NPM_REGISTRY`、`VUE_INSTALL_TIMEOUT`、`VUE_BUILD_TIMEOUT`，实现见[阶段 8 文档](docs/Vue工程构建.md)。旧版本没有构建产物时仍使用浏览器沙箱预览。

生成前的图片阶段使用 `image_plan → 四个并行分支 → image_aggregator` 的 LangGraph 流程图：内容图片来自内置的 Unsplash 标签目录，插画、架构图和 Logo 以确定性 SVG data URL 提供，不需要额外服务密钥。单分支超时或异常只影响自己的结果并计入告警，不会覆盖其它分支。超时与并发上限见 `.env.example` 的 `IMAGE_BRANCH_TIMEOUT_SECONDS`、`IMAGE_MAX_CONCURRENCY`，实现与验收见[阶段 9 文档](docs/LangGraph子图与并行工作流.md)。

代码页可选择文件进入编辑器，保存修改会经过严格校验并创建不可变新版本：HTML 和多文件直接校验，Vue 工程会先重新构建成功再保存，旧版本仍可查看；编辑期间禁止切换文件和发送对话。工具栏“下载”通过带认证的接口获取当前版本 ZIP（Vue 版本含有效的 dist）。接口为 `PUT /api/apps/{id}/code/file` 与 `GET /api/apps/{id}/code/download?version={id}`，交互与验收见[阶段 10 文档](docs/前端整合.md)。

预览页还支持可视化编辑：点击“可视化编辑”后可在 iframe 预览中点选页面元素（标签、CSS 选择器、文本），填写修改要求并直接发送给 AI；模型会以 `【可视化编辑目标】` 定位源码中的对应组件或片段，只修改指定内容并照常生成新版本、构建和预览。操作细节与边界见[阶段 10 文档](docs/前端整合.md#可视化编辑)。

**终端一** 启动依赖、应用迁移并运行 FastAPI。

```powershell
docker compose up -d --wait
cd backend
uv sync --locked
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

**终端二** 安装前端锁定依赖并启动 Vite。

```powershell
cd frontend
npm ci
npm run dev
```

访问 [应用工作台](http://127.0.0.1:5173/)、[服务状态](http://127.0.0.1:5173/#status) 和 [API 文档](http://127.0.0.1:8000/api/docs)。Vite 代理 `/api` 到本机 8000 端口，其他地址可在启动 Vite 前设置 `$env:API_TARGET`。前后端分别用 Ctrl+C 停止，在根目录运行 `docker compose stop` 可停止依赖并保留数据。

登录后打开[应用管理](http://127.0.0.1:5173/#apps)，可以搜索、查看、重命名和删除自己的应用，也可以分页浏览精选应用。管理员可在“全部应用”里编辑名称、封面及优先级，设置精选并查看已删除记录。

所有新账号均为普通用户。要设立首位管理员，先注册并核实账号归属，再在 `backend` 目录运行 `uv run python -m app.promote 账号名`。重新登录后可见“用户管理”和“全部应用”。

## 请求流程与边界

```mermaid
flowchart LR
  UI[Vue 3 + TypeScript] -->|/api| Vite[Vite 代理]
  Vite --> App[FastAPI]
  App --> Live[进程存活]
  App --> Ready[并发就绪检查]
  Ready -->|SELECT 1| DB[(MySQL 8.4)]
  Ready -->|PING| Cache[(Redis 7.4)]
  Ready -->|PING| Store[(Redis 8)]
  App -->|JWT 和所有权| Chat[兼容对话接口]
  Chat -->|完整问答| DB
  Chat -->|记忆窗口和并发锁| Cache
  Chat -->|ChatOpenAI| DeepSeek
  App -->|应用对话| Runs[提交与控制任务]
  Runs --> DB
  DB -->|领取与续租| Worker[后台执行器]
  Worker --> Graph[LangGraph]
  Graph <-->|检查点| Store
  Worker -->|事件| Store
  Store -->|SSE| UI
  Graph --> Tools[文件工具]
  Graph --> DeepSeek
  Graph --> Images[图片规划 + 四路并行采集 + 聚合]
  Images -->|图片规划| DeepSeek
  Graph -->|Vue 质检通过| Builder[Vue 构建器 / Docker]
  Builder --> npm[Node 镜像 npm install + vite build]
  Tools --> Files[(CODE_ROOT)]
  Builder -->|校验并原子写入 dist| Files
  Worker -->|对话、版本、任务结果| DB
  Worker -->|草稿与正式快照| Files
  App -->|独立试跑| Lab[工作流实验室]
  Lab --> Builder
  Alembic --> DB
```

| 地址 | 用途 |
| --- | --- |
| `GET /api/health/` | 兼容 Java，返回纯文本 healthy。页面计时包含浏览器到接口的往返。 |
| `GET /api/health/ready` | 已启用的依赖均正常返回 200，超时或失败返回 503。data 中保留每项 ok 和后端测得的 latency_ms。 |
| `GET /api/openapi.json` | OpenAPI 接口定义。 |

- `backend/app/main.py` 在应用生命周期中创建连接池与会话工厂，退出时关闭。每个业务请求可通过 `get_session` 获取独立会话。依赖故障时仍可访问进程探针，避免把依赖中断误判为进程退出。
- `backend/app/core/` 集中管理配置、数据库、异常处理与统一 JSON 响应。成功码为 0，失败保留 HTTP 状态。探测默认超时 3 秒，日志输出到控制台。
- `backend/migrations/` 版本 0001 建立 Alembic 版本跟踪，0002 创建 users、apps 表，0003 创建 chat_history 表和会话查询索引，0004 创建 code_generations 表和应用版本索引，0005 增加应用封面、优先级及精选索引，0006 创建 workflow_runs 任务表及索引，0007 增加 dist 清单和构建结果字段。
- `frontend/src/api/health.ts` 同时请求两个探针。检查失败显示异常，未能取得有效结果的依赖显示未知。
- Compose 只在回环地址发布 MySQL 13306、会话 Redis 16379、工作流 Redis 8 端口 16380。使用外部服务时，`WORKFLOW_REDIS_URL` 需要支持 JSON 与 Search。MySQL 的初始化变量仅在空数据卷首次启动时生效。若调整端口，请同步检查后端配置。

## 验收

```powershell
# backend 目录，默认跳过实际依赖测试
uv run pytest -q
uv run ruff check .
uv run ruff format --check .

# 启动依赖后
$env:RUN_INTEGRATION = "1"
uv run pytest -q
uv run alembic check
Remove-Item Env:RUN_INTEGRATION

# 启动 Docker 并拉取 node:22-bookworm-slim 后，验证真实 npm install 和 vite build
$env:RUN_DOCKER_BUILD = "1"
uv run pytest tests/test_vue_build.py -q -k real_docker
Remove-Item Env:RUN_DOCKER_BUILD

# frontend 目录
npm test
npm run build
```

验收标准为迁移无差异、含集成测试的后端套件和前端测试通过、Vue 类型检查与生产构建通过、启用工作流时服务状态页显示 4 项可用，以及显式开启时真实 Docker 构建测试通过。默认测试使用隔离的 SQLite 和模拟 Redis，Vue 构建使用确定性假实现。开启集成测试后使用真实 MySQL 事务和 Redis，通过本机 Chat Completions 测试服务验证模型调用、SSE 和应用重启恢复。真实 Docker 测试会访问 npm 仓库。所有自动化测试不消耗 DeepSeek 额度。

## 阶段复盘

面试时可结合本项目解释三个设计选择。进程存活和依赖就绪用于不同的故障判断。连接池在应用内共享，会话按请求分配以隔离事务。并发探测分别处理超时，保留可用服务结果，使故障定位更直接。

实现参考 [FastAPI 生命周期](https://fastapi.tiangolo.com/advanced/events/)、[Pydantic Settings](https://docs.pydantic.dev/latest/concepts/pydantic_settings/)、[SQLAlchemy asyncio](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html)、[Alembic 异步迁移](https://alembic.sqlalchemy.org/en/latest/cookbook.html#using-asyncio-with-alembic)、[redis-py asyncio](https://redis.readthedocs.io/en/stable/examples/asyncio_examples.html)、[Vue 快速上手](https://cn.vuejs.org/guide/quick-start.html) 和 [Vite 代理](https://vite.dev/config/server-options.html#server-proxy)。
