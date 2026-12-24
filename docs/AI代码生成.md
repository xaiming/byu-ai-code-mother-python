# 阶段 4 · AI 代码生成

本文记录阶段 4 的实现。自[阶段 5](文件工具调用.md) 起，Vue 工程通过 LangChain 工具按需读取和修改文件，支持删除、校验和纠错。HTML 和多文件模式沿用下文协议。

## 在工作台生成第一个版本

1. 按 [README](../README.md) 完成迁移并配置模型。在首页的大输入框描述网站，按 Enter 发送，Shift + Enter 换行。
2. 默认自动选型，创建应用后进入对话并自动发送初始需求一次。手动选择项目类型可以省去选型调用。首次发送只由当次创建触发，刷新页面、重开应用或打开旧的代码页链接均不会自动请求模型。
3. 生成过程中可查看当前文件。保存完成后自动切换到“预览”。在原对话中提问或提出修改，提问只保存问答，生成结果将问答与版本同时写入数据库。历史版本只读，选择“返回最新版本继续对话”可继续修改。
4. 从应用卡片恢复同一条对话。生成模型接收初始需求、最近对话、最新版本源码和本次要求。原有阶段 3 接口继续兼容已有客户端，工作台统一使用代码流和聊天历史接口。

首页自动选型和发送消息均可能消耗模型额度。代码生成默认超时 `CODEGEN_TIMEOUT_SECONDS=300` 秒，输出上限 `CODEGEN_MAX_TOKENS=16000`。服务不自动重试。存储根目录 `CODE_ROOT` 默认为仓库内的 `data/code`，应由服务独占。

## 浏览器预览

预览只加载当前选择的已保存版本。`Preview.vue` 使用仅允许脚本的 sandbox iframe，限制表单提交、网络连接和外部脚本。HTTPS 图片、字体和样式可以加载。预览内的本地存储仅在这次预览有效，重新加载预览或切换版本会重置。查看源码后切回预览会保留原交互状态。

HTML 直接使用入口页面，多文件把样式和脚本嵌入入口引用。Vue 预览按需加载本地 Vue、Vue Router 和单文件组件编译器，在沙箱内解析组件、样式、JSON、SVG 和常见本地导入，路由使用内存历史。阶段 4 的预览不执行项目的 npm 脚本和 Vite 配置，自定义插件、任意第三方包和依赖外部接口的功能可能无法预览。

阶段 8 起，Vue 工程通过质检后会在 Docker 中执行 npm install 和 vite build；成功保存的版本带 `dist`，编辑器优先使用该构建产物预览，失败则显示原因并保留旧版本。没有构建产物的旧版本继续使用本节的无构建浏览器预览。实现与安全边界见 [Vue 工程构建](Vue工程构建.md)。

## 架构和调用流程

```mermaid
flowchart TD
  Home[Workspace.vue] -->|需求及可选类型| Route[自动选型与创建应用]
  Route --> UI
  UI[Project.vue] -->|POST + JWT| API[api/code.py]
  API -->|检查所有权| Gen[services/generation.py]
  Gen -->|应用互斥锁| Redis[(Redis)]
  Gen -->|读取最新版本| Storage[services/code_files.py]
  Gen -->|选择提示词和组装上下文| Prompt[ai/codegen.py]
  Prompt --> Model[ChatOpenAI]
  Model -->|流式文本| Parser[ai/code_parser.py]
  Parser -->|按文件推送 SSE| UI
  Parser -->|完整性校验| Save[复查权限及版本]
  Save -->|数据库事务| DB[(MySQL)]
  Save -->|暂存并重命名| Storage
  Storage --> FS[(应用版本目录)]
  DB -->|提交后通知版本号| UI
  UI -->|已保存的网站| Preview[浏览器沙箱预览]
```

| Java 职责 | Python 入口 | 阶段 4 的处理 |
| --- | --- | --- |
| AiCodeGeneratorFacade、StreamHandlerExecutor | `api/code.py`、`services/generation.py` | 从所属应用取生成类型，调用模型，推送文件事件 |
| CodeParserExecutor | `ai/code_parser.py` | 逐块解析，校验文件名、入口、引用和项目结构 |
| CodeFileSaverExecutor | `services/code_files.py` | 按用户、应用、版本分目录，保存完整快照 |
| Vue 文件工具与 ExitTool | `ai/codegen.py` | 保留工具版原文，本阶段使用文本文件协议。阶段 5 再接工具调用循环 |

[四份提示词原文](../backend/app/ai/prompts/) 保留在后端。创建接口 `POST /api/apps` 传 `codeGenType: "auto"` 时按照路由提示词请求模型选型。选型超时、未配置或结果无效时按本地关键词回退。显式类型直接创建。HTML 运行时追加纯回答标记约定，多文件使用原文。Vue 运行时沿用原文技术栈、结构、开发约束和质量标准，将文件工具调用要求替换为相对路径和完整代码块。模型没有本机文件操作权限。

| 模式 | 文件协议 | 修改后的保存规则 |
| --- | --- | --- |
| `html` | 一个 HTML 代码块，可附说明 | 完整替换 `index.html` |
| `multi_file` | 依次输出 `index.html`、`style.css`、`script.js` 及各自完整代码块 | 三个文件和两个入口引用均通过检查才保存 |
| `vue_project` | 每个相对路径独占一行，下方为完整代码块 | 合并变更后保存完整快照，保留未提及的文件。本阶段不支持删除单个文件 |

Vue 核心文件为 `index.html`、`package.json`、`vite.config.js`、`src/main.js`、`src/App.vue` 和 `src/router/index.js`。其他文件放在 `src/` 或 `public/` 下。校验涵盖入口、依赖名称、脚本、哈希路由及常见字面量本地导入。动态表达式、第三方依赖可用性和运行行为仍需构建与浏览器测试确认。

## 接口

以下路径以 `/api/apps/{app_id}/code` 为根，均要求登录和应用所有权。响应中的版本号是数据库记录 ID，可能不连续。

| 请求 | 参数和结果 |
| --- | --- |
| `GET` 根路径 | 默认返回最新版，可加 `?version=17`。`data` 包含 `version`、以相对路径为键的 `files`、模型配置状态 `configured`。未生成时版本为 null，文件为空 |
| `GET /versions` | `page` 从 1 开始，`size` 默认 20，最大 50。返回按 ID 倒序的 `items` 和 `total` |
| `POST /generate` | JSON 请求体如 `{"message":"把标题改为晴日书架","baseVersion":17}`。省略 message 时使用初始需求。首次生成传 `baseVersion: null`，省略该字段时基于请求开始时的最新版 |

前端用带 Authorization 请求头的 fetch 读取 SSE。`start` 给出类型和基础版本。每个文件按 `file_start → file_delta → file_end` 输出，三个事件都带 `path`，增量另有 `text`。以“【仅回答】”开头的文字通过 `answer_delta` 推送。`done` 携带已提交的 `version`，纯回答则返回 `version: null` 和 `answer`。工作台从 `GET /api/apps/{app_id}/chat/history` 恢复消息。流内失败使用 `error` 事件。中途断开时页面放弃草稿，若服务器已完成校验并进入保存阶段，可刷新查询最终状态。

## 持久化和失败处理

- Python 版增加了版本清单、摘要校验和基础版本检查。生成与聊天共用同一用户和应用下的 Redis 锁。模型生成期间释放数据库会话，保存时重新锁定应用行，检查用户状态、令牌版本和最新版本。
- 模型必须正常结束。空文件、未闭合代码块、重复路径、目录越界、Windows 保留名以及超过 29 个文件或 512 KiB 的项目均会被拒绝。流中的内容只作为草稿展示。
- `code_generations` 记录所有者、应用、模式、生成要求、模型、时间和每个文件的 SHA-256 摘要。文件以 UTF-8 写入同卷临时目录，再重命名为 `CODE_ROOT/{user_id}/{app_id}/versions/{version_id}`，最后提交数据库。读取时只访问已提交的清单，检查符号链接、目录联接和摘要。文件缺失或被改写时返回 409，可在历史列表查看其他完整版本。阶段 8 在同一版本目录下增加 `dist/` 和 `dist_manifest`，用于分别校验构建产物；见 [Vue 工程构建](Vue工程构建.md)。
- 数据库和文件系统无法共享一个事务。写盘失败会回滚记录。目录重命名后若进程崩溃或数据库提交失败，可能留下没有记录的目录，接口不会展示它。维护时应对照数据库核实，备份和恢复需覆盖两处。

## 验收与复盘

按 [README 测试命令](../README.md#验收) 执行。后端 [test_codegen.py](../backend/tests/test_codegen.py) 包括逐字符切分、文件内容比对、Vue 局部修改、并发、跨用户访问、断流、写盘失败和文件篡改。前端 [code.test.ts](../frontend/tests/code.test.ts) 验证事件顺序、基础版本传递、纯回答及文件树。常规测试使用本地模拟模型。

本阶段另用新建的“晴日书架”需求实测，每种模式调用一次 DeepSeek。单文件、多文件、Vue 分别得到 1、3、8 个文件。按 7 字符分块回放后逐文件核对流式拼接、磁盘内容和读取结果。单独构建 Vue 样例并在浏览器中验证三种样例的收藏和取消收藏。工作台另以隔离数据库回放这些回复，检查刷新、历史版本和移动端。

面试时可以沿三个问题讲解原理。

1. **为什么要缓存可能的结束围栏？** 网络分块可能切开换行、路径和 Markdown 标记。解析器暂存尚不能判定的片段，已确定属于源码的文本立即输出。
2. **为什么有 Redis 锁还要核对版本？** 锁减少并发请求，版本号能识别旧页面提交和长请求期间发生的变化。最后一次检查在应用行锁内完成。
3. **如何避免多文件只更新一半？** 所有文件先在内存中完成校验，暂存目录就绪后一次重命名，读者始终按已提交版本访问。

实现参考 [DeepSeek 对话补全](https://api-docs.deepseek.com/zh-cn/api/create-chat-completion/)、[Python 路径处理](https://docs.python.org/3/library/pathlib.html)、[临时目录](https://docs.python.org/3/library/tempfile.html) 和 [SQLAlchemy 异步会话](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html)。
