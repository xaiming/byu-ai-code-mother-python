# 阶段 8 · Vue 工程构建

本文记录阶段 8 的实现。Vue 工程使用本地 Docker 执行 npm install 与 npm run build，校验并保存 dist，再用构建产物预览。HTML 与多文件模式不经过构建。

## 使用方式

本机需要可用的 Docker Engine/Desktop、能访问 npm 仓库的网络，以及本地镜像 `node:22-bookworm-slim`。镜像不会自动拉取，首次使用前执行：

```powershell
docker pull node:22-bookworm-slim
```

后端默认使用 `https://registry.npmjs.org`，可在根目录 `.env` 设置 `VUE_NPM_REGISTRY`（例如镜像站）。地址不能包含用户名、密码、查询参数或片段。`VUE_INSTALL_TIMEOUT=180` 和 `VUE_BUILD_TIMEOUT=90` 分别限制安装与构建的秒数。

登录后创建 Vue 应用，模型通过文件工具写完工程并通过质检，工作流自动进入“构建 Vue 工程”节点。也可以在[工作流实验室](LangGraph工作流.md)选择 Vue 示例试跑，结果只在当前页面保留，但同样会真实构建并提供构建产物预览。旧版本没有 dist 时继续使用浏览器沙箱预览；构建产物缺失或被篡改时明确显示错误，不静默降级。

真实构建测试需要 Docker 和 npm（会访问 `VUE_NPM_REGISTRY`），默认跳过：

```powershell
# backend 目录
$env:RUN_DOCKER_BUILD = "1"
uv run pytest tests/test_vue_build.py -q -k real_docker
Remove-Item Env:RUN_DOCKER_BUILD
```

## 构建流程

```mermaid
flowchart TD
  Q[质检通过] --> P[project_builder：取最新草稿]
  P --> I[npm install：仅依赖清单]
  I -->|依赖出错| E[记录失败结果]
  B[npm run build：离线、只读、非 root] --> V{dist 校验}
  I --> B
  V -->|无效| E
  V -->|有效| S[草稿目录保存 dist 摘要引用]
  S --> C[图完成，发布代码版本与 dist]
  C --> R[(版本目录 dist/ 与 dist_manifest)]
  R --> U[GET /code 返回 dist]
  U --> W[沙箱 iframe 预览]
  E --> F[工作流失败，不保存新版本]
```

1. **领取草稿**。`project_builder` 从当前任务的快照加载通过质检的源码，写入临时构建目录。源码和执行日志都视为不可信数据，模型生成的 `vite.config.js`、`package.json` 和组件会在容器中执行。
2. **npm install**。只把 `package.json` 里的 `dependencies`、`devDependencies` 合并成 `{private: true, dependencies}` 交给安装容器，不传入 scripts。命令固定为 npm install，并附加 `--ignore-scripts --no-audit --no-fund --prefer-offline --fetch-retries=1`。包名、版本格式（`^1.2.3`、`~1.2.3`、`1.2.3`、`latest` 等）和依赖上限（30 个）在入容器前校验。npm 缓存使用共享卷 `byu-python-vue-npm-cache`，每个任务的依赖卷 `byu-deps-<uuid>` 在容器结束后删除。
3. **npm run build**。第二个容器把原工程全部文件通过 stdin 传给 [vue_build.cjs](../backend/app/services/vue_build.cjs)。脚本将依赖卷以只读方式链接为 `node_modules`，再执行 `npm run build -- --base=./ --config preview.config.mjs`。临时 Vite 配置保留原配置与插件，并覆盖输出：`outDir=dist`、`cssCodeSplit=false`、`modulePreload=false`、`assetsInlineLimit=524288`、`sourcemap=false`、`inlineDynamicImports=true`。这些设置让产物适合单文档沙箱预览，同时保留模型写的 Vite 插件与别名。
4. **产物收集与校验**。容器只向 stdout 输出 dist 文件 JSON（最多 4 MiB）。通过 `validate_dist` 后才算构建成功：只允许 `.js`、`.css`、`.json`、`.svg`、`.html` 文本资产，最多 128 个文件，单路径最多 10 段、180 字符，拒绝 `..`、盘符、反斜杠、Windows 保留名与大小写重名；`index.html` 必须包含可执行入口，引用的脚本和样式必须存在且非空。超时、npm/Vite 错误和非法产物都转为可读错误。
5. **保存与发布**。构建成功后在草稿存储写入 dist JSON（`workflows/<runId>/<sha256>.json`），检查点只记 SHA-256 引用。图完成时 [worker.py](../backend/app/workflows/worker.py) 重新读取摘要并校验；[generation.py](../backend/app/services/generation.py) 要求 Vue 版本必须带 dist 才能保存。版本目录 `CODE_ROOT/<userId>/<appId>/versions/<id>/` 同时原子写入源码和 `dist/`，数据库 `code_generations.dist_manifest` 保存每个 dist 文件的 SHA-256。读取时逐文件核对摘要、符号链接和大小。源代码与 dist 独立校验：dist 损坏只显示“构建产物缺失或已被修改”，仍可查看源码或切换历史版本。
6. **预览**。`GET /api/apps/{id}/code` 返回新增的 `dist` 与 `buildError`。`Preview.vue` 在 Vue 版本有 dist 时调用 [builtSite](../frontend/src/preview/site.ts)：沿用阶段 4 的 CSP 前缀和存储隔离脚本，把 Vite 生成的 `./assets/<hash>.js`、`./assets/<hash>.css` 相对引用改写为 `data:` URL（去除 `crossorigin`），再由 `sandbox="allow-scripts"` 的 iframe `srcdoc` 执行。沙箱预置脚本还提供 history 兼容层：`history.pushState/replaceState` 只保存当前帧的内存状态，`history.state` 读取该状态，使 Vue Router 的 `createWebHashHistory()` 在不透明源 `srcdoc` 中也能完成初始导航和 router-link 跳转（地址栏不变，不支持浏览器前进后退）。没有 dist 的旧版本继续用阶段 4 的浏览器沙箱编译预览；`buildError` 优先显示错误。

## 容器隔离

| 约束 | 安装容器 | 构建容器 |
| --- | --- | --- |
| 网络 | 仅访问 npm 仓库（默认 bridge） | `--network=none` 完全离线 |
| 用户与文件系统 | 只读根文件系统，`/tmp` 128 MiB tmpfs | 只读根文件系统，`--user=node`，`/tmp` 128 MiB tmpfs |
| 权限 | `--cap-drop=ALL --security-opt=no-new-privileges` | 同左 |
| 资源 | 1 GiB 内存、2 CPU、128 个 PID、`--log-driver=none` | 同左 |
| 挂载 | 每个任务的依赖卷可写；共享 npm 缓存卷 | 依赖卷只读挂载到 `/deps` |

主机不执行生成项目的任何脚本，只运行 Docker CLI。构建前会移除安装容器使用的 scripts（`--ignore-scripts`），运行阶段不执行 npm lifecycle scripts（`npm_config_ignore_scripts=true`），仅执行固定的 `vite build`。项目文件通过 stdin 传入而不是挂载主机代码目录。镜像固定为 `node:22-bookworm-slim`，`--pull=never` 保证不会在运行中隐式换版本；需要升级时显式拉取并同步修改常量。容器使用唯一名称 `byu-build-<uuid>`，超时后执行 `docker rm -f` 并清理任务依赖卷。Docker 守护进程本身仍是受信任边界：能访问 Docker 的用户等同于主机管理员，生产环境应对 API 进程可用的 Docker 权限单独限制。

## 日志、错误和失败处理

构建在 `project_builder` 中发出事件，前端实时展示并可在任务详情回看：

| 事件/字段 | 含义 |
| --- | --- |
| `node_started`、`node_completed` | 节点进度；后者带 `build_status=built` |
| `build_log` | `{phase, text}`，阶段为 install、build 或 validate |
| `build_completed` | `{build_status, result}`；`result` 即下面保存到数据库的报告 |
| `workflow_runs.build_result` / 接口 `buildResult` | `{status, phase, durationMs, log, fileCount?, size?, message?}` |
| `workflow_error` | 失败节点与可读原因；构建失败通常是 422/503/504 |

日志在进入事件或数据库前去除 ANSI 转义和控制字符，把 `http(s)` 地址替换为 `[registry]`，去掉 `/tmp/project/` 前缀；单次读取保留末尾 6000 字符，报告保留末尾 12000 字符。日志只通过 Vue 文本插值显示，不当作 HTML 执行。构建报告保存在 `workflow_runs.build_result`，界面在应用对话的执行详情和工作流实验室的日志页展示。

| 情况 | 处理 |
| --- | --- |
| 本地缺少镜像 | 503，提示执行 `docker pull node:22-bookworm-slim` |
| Docker 未启动或无权限访问 API | 503，提示检查 Docker 与用户权限 |
| 依赖版本或包名不合法、ERESOLVE/E404 等 | 422，提示检查 package.json 的包名、版本与兼容性 |
| npm 仓库连接或下载失败 | 503，提示检查仓库连接和构建日志 |
| Vite 编译失败 | 422，从日志提取第一行可读错误（如 App.vue 语法或无法解析的导入） |
| 产物缺失、过大或入口不完整 | 422，提示检查入口和资源路径 |
| 安装或构建超时 | 504，分别提示依赖安装超时 / Vue 编译超时；`__cause__` 为 TimeoutError，工作流执行器按模型调用同样的瞬时故障处理自动重试一次，预算允许时从 `project_builder` 继续 |
| 构建节点发生 HTTP 错误 | 节点不标记完成，检查点仍停在 `project_builder`；503/504 在剩余预算内可由用户“从检查点重试”，422 不可重试，需修改需求或工程 |
| 其他异常 | 记录服务端日志，返回 500“Vue 构建服务内部错误”，不把堆栈或主机路径暴露给用户 |

构建失败不会保存新版本、新对话或成功任务：`Generator.save` 在保存前要求 Vue 工程带有 dist。失败任务保留 `build_result` 供排查，旧版本和旧预览仍然可用。任务的 `retryable` 仅在剩余时间、模型调用预算和错误类型（5xx/429）均满足时为真。

## 配置、存储与接口变化

- `.env.example` 新增 `VUE_NPM_REGISTRY`、`VUE_INSTALL_TIMEOUT`、`VUE_BUILD_TIMEOUT`。配置项在 [config.py](../backend/app/core/config.py)；`VUE_NPM_REGISTRY` 会校验为 HTTP(S) URL 并拒绝内嵌凭据。
- 迁移 0007 在 `code_generations` 增加可空 JSON `dist_manifest`，在 `workflow_runs` 增加可空 JSON `build_result`。旧数据自然回退到无构建产物状态。
- `ProjectView` 增加 `dist: Record<string,string> | null` 与 `buildError: string | null`；`RunView` 增加 `buildResult`。代码生成仍返回原有 `files`（源码），构建产物不混入源码编辑树。
- 独立工作流接口的 `workflow_completed` 增加 `dist`（无持久化时直接带 dist 文件）与 `build_result`；持久化任务把 dist 存到草稿目录，事件中不重复发送大对象。
- `GET /api/apps/{id}/code` 的 dist 读取和源码读取一样在版本锁外进行 SHA-256 校验，返回 `Cache-Control: no-store`。dist 文件只有文本类型，二进制图片/字体由 Vite 以内联 data URL 或构建失败处理。

## 验收与面试复盘

自动化覆盖：

- [test_vue_build.py](../backend/tests/test_vue_build.py)：路径边界、Windows 保留名、入口/资源完整性、inline 入口、安装清单不携带 scripts 或任意 URL、日志脱敏、错误分类、成功/失败/超时的假容器流程，以及需显式开启的真实 Docker npm install + vite build 测试（含故意语法错误）。
- [test_codegen.py](../backend/tests/test_codegen.py)：Vue 生成需带 dist，构建事件流，构建失败不产生版本，dist 被篡改只禁用预览，旧记录没有 dist 时兼容。
- [test_workflows.py](../backend/tests/test_workflows.py)：质量通过后才构建，构建结果进入状态，`store_dist` 结果成为 `build_result_dir`，未注入构建器时真实调用默认构建器。
- [test_runs.py](../backend/tests/test_runs.py)：真实 MySQL 事务、Redis 8 检查点和执行器下，Vue 任务发布带 dist 的版本，`buildResult` 存入任务，构建 422 的失败与不可重试语义。
- [preview.test.ts](../frontend/tests/preview.test.ts)、[workflow.test.ts](../frontend/tests/workflow.test.ts)、[code.test.ts](../frontend/tests/code.test.ts)：dist 相对资源改写为 data URL、CSP 在内容之前、缺少入口/资源报错、构建事件与日志展示。
- README 的常规验收命令默认离线（真实 Docker 测试单独跳过）。

面试时可以沿三个问题讲：

1. **为什么用 Docker，为什么不直接 npm？** 模型生成的 Vite 配置会执行任意 JavaScript；容器把执行限制在无网络、只读、非 root、限额的进程里，主机只调用 Docker CLI。npm install 需要网络但关闭生命周期脚本，构建阶段完全断网。
2. **如何保证“成功”不是假成功？** 构建容器只输出收集到的 dist；宿主先校验路径、数量、大小、入口与引用，再要求工作流必须带 dist 才允许保存 Vue 版本。构建失败会显式记录并保留旧版本。
3. **为什么预览不用构建后的静态服务器？** 现有预览是 `srcdoc` 沙箱里的不可信文档，没有可路由的同源服务。把哈希化的 CSS/JS 转成 data URL 保留同一 sandbox/CSP，避免额外开放静态目录和认证边界；代价是文档体积受 4 MiB dist 限制。
