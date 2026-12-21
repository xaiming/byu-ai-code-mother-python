# 第一课 · 从 Spring Boot 到 FastAPI

这节课要做成两件事。先沿着一次健康检查，找到 Python 版的应用入口、Controller 和返回对象。再亲手加一个带参数的接口，用测试证明它能处理有效和无效请求。

## 1. 先跑一个能看到结果的测试

在项目根目录打开 PowerShell。

```powershell
Set-Location .\backend
uv sync --locked
uv run --locked pytest tests/api/test_health.py::test_health -q
```

看到 `1 passed`，说明应用能被导入，路由能匹配，返回值也符合约定。这个测试不占端口，后台有没有运行服务都能做。

| 你熟悉的 Java 概念 | 在这个项目里看哪里 |
| --- | --- |
| `pom.xml` | [pyproject.toml](../backend/pyproject.toml) 声明依赖范围，`uv.lock` 固定本次解析的版本 |
| 项目 JDK 和依赖 | `.python-version` 选择 Python 3.12，`uv sync` 把依赖装进项目的 `.venv` |
| Spring Boot 启动类 | [main.py](../backend/src/byu_ai_code_mother/main.py) 创建应用并注册路由 |
| `application.yml` 和 `@ConfigurationProperties` | [config.py](../backend/src/byu_ai_code_mother/core/config.py) 读取配置、转换类型并校验 |
| `@RestController` 和 `@GetMapping` | [health.py](../backend/src/byu_ai_code_mother/api/v1/health.py) 里的 `APIRouter` 和 `@router.get` |
| `BaseResponse<String>` | [response.py](../backend/src/byu_ai_code_mother/core/response.py) 里的 `BaseResponse[str]` |
| `@RestControllerAdvice` | [exceptions.py](../backend/src/byu_ai_code_mother/core/exceptions.py) 中注册的异常处理函数 |
| JUnit 和 MockMvc | [test_health.py](../backend/tests/api/test_health.py) 的 pytest 断言和 [conftest.py](../backend/tests/api/conftest.py) 提供的 HTTPX 客户端 |

## 2. 追踪一次请求

先看启动命令里的 `byu_ai_code_mother.main:app`。冒号左边是 Python 模块路径，右边是模块里名为 `app` 的对象。Uvicorn 负责监听端口，FastAPI 负责把请求交给对应的函数。

**启动时**，Python 导入 `main.py`，执行 `app = create_app()`。在 `create_app()` 里找到这一行。

```python
app.include_router(health.router, prefix="/api/v1")
```

**收到请求时**，FastAPI 根据请求方法和路径查找路由。打开 `api/v1/health.py`。

```python
@router.get("/health", summary="检查服务是否存活")
async def health() -> BaseResponse[str]:
    return BaseResponse(data="healthy")
```

- `@router.get` 是装饰器。导入模块时它把下面的函数登记为 GET 请求的处理函数。加上入口注册的前缀，完整路径就是 `/api/v1/health`。
- `async def` 定义异步函数。这里直接返回数据，以后用异步数据库客户端时才需要在调用处写 `await`。
- `-> BaseResponse[str]` 标注返回类型。FastAPI 用它校验响应并生成 OpenAPI 定义。`str` 对应 Java 的 `String`。
- 函数只传了 `data`。另外两个字段来自 [BaseResponse](../backend/src/byu_ai_code_mother/core/response.py) 的默认值。HTTP 状态码 `200` 和 JSON 业务码 `0` 是两回事。

**动手验证**。在 [test_health.py](../backend/tests/api/test_health.py) 里临时把期望值 `"healthy"` 改成 `"UP"`，重新运行第 1 步的单个测试。读一下 pytest 显示的差异，找到实际值和期望值，然后把断言改回 `"healthy"` 再跑一次。这样就能看清测试保护了哪个接口约定。

## 3. 自己加一个有参数的接口

练习目标是 `GET /api/v1/greet?name=小鱼`。成功时 `data` 应该是 `"你好，小鱼"`。缺少 `name` 或传空字符串时，HTTP 状态码应为 `422`，业务码为 `40000`。以下代码只用于练习，初始项目没有注册这个接口。

**第一步，先写测试。** 新建 `backend/tests/api/test_greeting.py`。

```python
from httpx import AsyncClient


async def test_greet(client: AsyncClient) -> None:
    response = await client.get("/api/v1/greet", params={"name": "小鱼"})
    assert response.status_code == 200
    assert response.json()["data"] == "你好，小鱼"


async def test_greet_requires_name(client: AsyncClient) -> None:
    for path in ("/api/v1/greet", "/api/v1/greet?name="):
        response = await client.get(path)
        assert response.status_code == 422
        assert response.json()["code"] == 40000
```

在 `backend` 目录执行 `uv run --locked pytest tests/api/test_greeting.py -q`。第一次应该看到 404，因为新路由还没注册。参数 `client` 的值由 pytest 根据同目录 `conftest.py` 里的同名 fixture 提供。

**第二步，尝试自己实现。** 参考 `health.py` 新建 `api/v1/greeting.py`，在 `main.py` 注册路由。先试试只写 `name: str`。这时缺少参数和传入空字符串有什么区别？重新跑测试，看哪个断言失败。

<details>
<summary>完成尝试后，展开参考写法</summary>

在 `backend/src/byu_ai_code_mother/api/v1/greeting.py` 中写入以下内容。

```python
from typing import Annotated

from fastapi import APIRouter, Query

from byu_ai_code_mother.core.response import BaseResponse

router = APIRouter()


@router.get("/greet")
async def greet(name: Annotated[str, Query(min_length=1)]) -> BaseResponse[str]:
    return BaseResponse(data=f"你好，{name}")
```

在 `main.py` 的导入区将 `from byu_ai_code_mother.api.v1 import health` 改为以下写法。

```python
from byu_ai_code_mother.api.v1 import greeting, health
```

在 `create_app()` 内，紧跟健康检查的注册语句加一行，保留相同的缩进。

```python
    app.include_router(greeting.router, prefix="/api/v1")
```

没有默认值使 `name` 成为必填参数。空字符串依然是字符串，所以还要用 `Query(min_length=1)` 限制长度。校验失败时，FastAPI 在进入 `greet()` 之前就会调用全局参数异常处理函数。

</details>

**第三步，再运行全部测试。** 执行 `uv run --locked pytest -q`。原有 9 个测试加上练习的 2 个测试，预期 `11 passed`。要在浏览器验证，可以另开一个终端，在 `backend` 目录运行下面的命令。

```powershell
uv run --locked uvicorn byu_ai_code_mother.main:app --reload --port 8013
```

打开 [练习实例的 Swagger](http://127.0.0.1:8013/docs)，输入自己的名字试一次。用 `Ctrl+C` 停止这个实例。

## 4. 进入数据库之前

试着不看答案说清下面三件事。

1. 为什么在 `health.py` 里只写了 `/health`，请求却需要带上 `/api/v1`？
2. 为什么函数没写 `message="ok"`，客户端还是能收到它？
3. 如果请求缺少 `name`，为什么在 `greet()` 里面加断点也停不下来？

下一课从 [users 表设计](../Yu%20AI%20Code%20Mother%20Python.md#51-用户表-users) 入手。先区分数据库模型和接口返回模型，再设计第一条迁移。重点是让密码哈希留在数据库层，用户接口只返回允许展示的字段。
