# 阶段 3 · AI 模型与对话

## 使用

在项目根目录的 `.env` 文件中添加 `DEEPSEEK_API_KEY`，保留已有 JWT 等配置。按 [README](../README.md) 执行 `uv sync --locked` 和 `uv run alembic upgrade head`，重启后端。打开[工作台](http://127.0.0.1:5173/)，登录并创建应用，点击“进入对话”。Enter 发送，Shift + Enter 换行。关闭“流式回复”可切换为一次性返回。

每次发送都会将该应用的初始需求、最近几轮对话和当前问题提交给配置的模型服务。请勿在提示词中填写口令或密钥。聊天内容以文本形式显示，模型不能读写项目文件。

| 后端配置 | 默认值 | 作用 |
| --- | --- | --- |
| DEEPSEEK_API_KEY | 未设置 | 缺失时新对话返回 503，仍可查看历史。不会自动取用 OPENAI_API_KEY |
| DEEPSEEK_BASE_URL | https://api.deepseek.com | Chat Completions 服务根地址，不含 /chat/completions |
| DEEPSEEK_MODEL | deepseek-flash | 使用非思考模式，只处理最终回复文本 |
| CHAT_TIMEOUT_SECONDS | 120 | 单次模型调用总超时 |
| CHAT_MAX_TOKENS | 4096 | 每次回复的输出上限 |
| CHAT_MEMORY_TURNS | 10 | 默认最多 10 组完整问答，与个人 Java 项目 20 条历史消息的窗口一致 |
| CHAT_MEMORY_TTL | 604800 | Redis 记忆有效秒数，每次成功对话后续期 |

## 接口

需携带 `Authorization: Bearer <accessToken>`。app_id 是当前账号拥有的真实应用 ID。请求体只接收 message，不允许自报身份、角色、模型地址或历史消息。

| 接口 | 行为 |
| --- | --- |
| POST /api/apps/{app_id}/chat | 普通对话。成功时 data 是完整问答，含 id、question、answer、model、createdAt |
| POST /api/apps/{app_id}/chat/stream | SSE 流式对话。两种 POST 都接收 `{"message":"请梳理主要功能"}`，去除首尾空白后限 1–8000 个字符 |
| GET /api/apps/{app_id}/chat/history | 按时间正序返回最近一页完整问答、当前模型和密钥配置状态。size 默认 20，最多 50。用上一页的 nextBefore 作为 before 查询更早记录 |

Vue 使用带认证头的 fetch 读取 POST 响应，令牌和对话内容不会附在 URL 上。流式响应的每个 data 字段都是 JSON。

| 事件 | 含义 |
| --- | --- |
| start | 当前模型名称。此时连接已建立 |
| token | text 是增量文本，前端按顺序拼接，可能包含换行 |
| done | 完整问答已提交。客户端以此内容确认本轮完成 |
| error | 返回 code 与 message，终止本次流。仅收到部分 token 不能视为完成 |

认证、所有权、参数或密钥检查失败时直接返回 HTTP 错误。流已开始后的错误通过 SSE error 事件报告。未登录返回 401，非所有者或已删除应用返回 404，同应用并发冲突为 409，无法取得 Redis 锁为 503。流式传输每 15 秒有一次心跳，前端忽略注释帧。停止接收时浏览器取消请求，服务端关闭上游流。若停止时提交已完成，以刷新后的历史为准。

## 架构与一致性

```mermaid
sequenceDiagram
    participant V as Vue
    participant F as FastAPI
    participant R as Redis
    participant D as MySQL
    participant M as ChatOpenAI / DeepSeek
    V->>F: JWT + app_id + message
    F->>D: 校验账号与应用归属
    F->>R: 尝试获取当前会话锁
    F->>D: 查询最后一轮 ID
    F->>R: 读取最近完整问答
    opt 缓存缺失、损坏或落后
        F->>D: 加载最近 N 轮
    end
    F->>M: 应用需求、历史、本轮问题
    M-->>F: 普通回复或增量片段
    opt 流式模式
        F-->>V: token 事件
    end
    F->>D: 再次校验权限与版本，写入完整问答
    F->>R: 更新窗口并释放锁
    F-->>V: 普通响应或 done
```

- **Java 迁移**。沿用按应用分隔的滑动窗口和 MySQL 回填逻辑。Python 通过 `app/ai/models.py` 封装 ChatOpenAI 的 ainvoke 与 astream，`app/ai/memory.py` 管理缓存和锁，`app/services/chat.py` 编排保存逻辑，`app/api/chat.py` 负责 HTTP 与 SSE。
- **持久化**。MySQL chat_history 每行保存一组完整问答，使用 app_id、user_id、id 联合索引分页。Redis 键为 `byu:chat:v1:{userId}:{appId}`，Compose 启用了 AOF 和命名卷。缓存内容落后时从 MySQL 重建上下文，下次成功提交后写回。软删除应用后历史随之不可访问，MySQL 记录仍保留，Redis 窗口按 TTL 过期。
- **并发与失败**。同一会话用独立的 Redis 锁串行处理，锁有超时和持有者校验。等待模型响应期间不占用数据库连接。提交前锁定应用行，再校验账号、令牌版本和最近一轮 ID，防止失效请求追加旧上下文。模型异常、超时、未正常结束或空回复不写入历史。缓存写入失败不撤销已提交的 MySQL 数据。

## 验收和复盘

1. 在应用 A 使用普通模式发送一个偏好，再切换流式模式追问，确认回复逐段出现。刷新页面、重启后端，再次进入应用 A 检查历史和上下文。
2. 使用相同账号创建应用 B，确认 B 的首轮上下文不带 A 的记录。用第二个账号请求 A 的三个接口均应得到 404。
3. 流式输出中点击停止。确认未完整结束的回答没有进入下一轮。模拟模型服务失败、缓存缺失与锁冲突的自动化用例见 [test_chat.py](../backend/tests/test_chat.py)。
4. 开启 RUN_INTEGRATION 后，测试通过本机兼容服务验证真实 SDK 请求格式和多轮上下文，在两个 FastAPI 生命周期间复用真实 Redis 与 MySQL。该测试不验证外部账号额度、网络和模型可用性。实际 DeepSeek 验收需配置有效密钥。

面试时可以从三个问题说明设计。为什么分开保存历史与记忆？历史需要完整查询，模型上下文需要有界。为什么只保存完整问答？中断的回复会污染后续上下文。为什么有 Redis 锁还要检查最近的 ID？锁可能过期，数据库提交仍需要拒绝过时结果。

参考 [DeepSeek 首次调用](https://api-docs.deepseek.com/zh-cn/)、[Chat Completions 参数](https://api-docs.deepseek.com/zh-cn/api/create-chat-completion/)、[LangChain ChatOpenAI](https://docs.langchain.com/oss/python/integrations/chat/openai) 和 [SSE-Starlette](https://github.com/sysid/sse-starlette)。
