import json
from functools import lru_cache
from pathlib import Path

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from app.schemas import CodeType, TurnView

PROMPTS = Path(__file__).with_name("prompts")
NAMES = {"html": "html", "multi_file": "multi-file", "vue_project": "vue-project"}


@lru_cache(maxsize=3)
def system_prompt(mode: CodeType) -> str:
    path = PROMPTS / f"codegen-{NAMES[mode]}-system-prompt.txt"
    original = path.read_text(encoding="utf-8-sig")
    if mode == "html":
        return original + "\n用户仅提问时，请在纯文字回复的最开头加上【仅回答】。"
    if mode != "vue_project":
        return original

    # Stage 4 uses a file stream. Keep the original tool instructions for stage 5.
    requirements, _, tools = original.partition("## 严格输出约束")
    quality = tools.partition("## 质量检验标准")[2].partition("## 修改已有工程")[0]
    return (
        requirements
        + """
## 质量检验标准
"""
        + quality
        + """
## 阶段 4 文件输出协议
先用一句话概述计划。不要调用工具。输出少于 30 个文件、少于 20000 tokens。
每个文件先单独写项目内相对路径，下一行用带语言名的 Markdown 围栏，
写出该文件全部内容再闭合围栏。不要在围栏内写文件名或省略任何代码。示例格式：
src/App.vue
```vue
<template><main>示例</main></template>
```
首次必须提供 index.html、package.json、vite.config.js、src/main.js、
src/App.vue、src/router/index.js 和所有被引用的本地文件。
其余文件放在 src/ 或 public/ 下，只使用 .vue .js .css .json .svg 文本文件。
vite.config.js 使用 ES 模块，使用 fileURLToPath 和 URL 时从 node:url 导入。
package.json 使用 type: module，脚本只提供 dev 和 build。
请保持精简，优先保证工程完整，不要输出安装步骤、说明、总结或工具调用。
修改时已在输入中提供现有文件。只输出新增或修改文件的完整内容，其他文件由服务端保留。
如有【可视化编辑目标】，只改用户要求的目标，无法定位时请用户重新选择。
用户只提问时以【仅回答】开头直接回答，不输出文件。
"""
    )


def code_messages(
    mode: CodeType,
    initial: str,
    instruction: str,
    files: dict[str, str],
    history: list[TurnView],
) -> list[BaseMessage]:
    request = {
        "应用初始需求": initial,
        "最近对话": [{"用户": turn.question, "助手": turn.answer} for turn in history],
        "当前文件": files,
        "本次要求": instruction,
    }
    return [
        SystemMessage(content=system_prompt(mode)),
        HumanMessage(content=json.dumps(request, ensure_ascii=False)),
    ]
