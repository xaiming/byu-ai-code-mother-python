# Yu AI Code Mother Python

用 Python 重写已有的 Spring Boot 代码生成平台。当前完成阶段 01，先把一个可运行、可测试的 HTTP 接口走通。完整路线见[开发文档](Yu%20AI%20Code%20Mother%20Python.md)。

**第一次上手**先运行下面的命令，再跟着[第一课 · 从 Spring Boot 到 FastAPI](docs/01-first-request.md)读代码、跑测试，最后自己加一个接口。

## 启动后端

在项目根目录打开 PowerShell。需要 uv 和 Python 3.12，项目用 `backend/.python-version` 选择解释器。这个阶段无需数据库、Redis 或模型密钥。

```powershell
Set-Location .\backend
uv sync --locked
uv run --locked uvicorn byu_ai_code_mother.main:app --reload --port 8012
```

保留这个终端，打开 [Swagger UI](http://127.0.0.1:8012/docs)，展开 `GET /api/v1/health`，点击 **Try it out** 和 **Execute**。也可以在另一个 PowerShell 窗口执行下面的请求。

```powershell
Invoke-RestMethod http://127.0.0.1:8012/api/v1/health
```

预期 HTTP 状态码为 `200`，响应体如下。

```json
{"code": 0, "data": "healthy", "message": "ok"}
```

健康检查只表示 API 进程能响应请求。访问 `/` 会得到 404，接口定义在 [/openapi.json](http://127.0.0.1:8012/openapi.json)。

按 `Ctrl+C` 可以停止当前终端启动的服务。如果端口已经占用，先试上面的健康检查。要再开一个开发实例，把命令和访问地址里的端口都换成 `8013`。

## 本地配置

默认值可直接启动。需要改配置时，在 `backend` 目录执行一次下面的命令。

```powershell
if (-not (Test-Path -LiteralPath .env)) {
    Copy-Item -LiteralPath .env.example -Destination .env
}
```

| 变量 | 默认值 | 在哪里能看到效果 |
| --- | --- | --- |
| `APP_NAME` | `Yu AI Code Mother Python` | Swagger 标题和 OpenAPI 的 `info.title` |
| `APP_ENV` | `development` | 启动日志，可选 `development`、`test` 或 `production` |
| `APP_DEBUG` | `false` | 设为 `true` 时开启应用的 DEBUG 日志，HTTP 500 仍隐藏内部异常 |

配置优先级从高到低为进程环境变量、`backend/.env`、[Settings 默认值](backend/src/byu_ai_code_mother/core/config.py)。改动 `.env` 后重启服务。Git 只跟踪 `.env.example`。

## 运行检查

在 `backend` 目录执行。接口测试直接请求进程内的 FastAPI 应用，无需另外启动 Uvicorn。

```powershell
uv run --locked pytest -q
uv run --locked pytest --cov=byu_ai_code_mother --cov-report=term-missing
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
```

## 当前范围

- 已实现应用入口、配置、日志、统一响应、异常处理、健康检查和自动化测试。
- Java 版的 `/api/health/` 返回纯文本。Python 版采用 `/api/v1/health` 和统一 JSON 响应，旧前端接入时需调整地址与取值方式。
- 下一阶段先设计 `users` 表，再接入 MySQL、SQLAlchemy、Alembic 和 Redis。用户系统、Vue 前端及 AI 生成流程留在后续阶段。
