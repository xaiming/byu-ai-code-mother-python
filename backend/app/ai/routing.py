import re

from fastapi import HTTPException
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.ai.codegen import PROMPTS
from app.ai.models import generate
from app.schemas import CodeType


def fallback_mode(prompt: str) -> CodeType:
    if re.search(
        r"Vue|管理系统|数据管理|复杂交互|仪表盘|购物车|后台|登录注册|看板|dashboard",
        prompt,
        re.I,
    ):
        return "vue_project"
    if re.search(r"多页|多个页面|多文件|分离|分别.*页|multi.page", prompt, re.I):
        return "multi_file"
    return "html"


async def route_mode(model: ChatOpenAI | None, prompt: str) -> CodeType:
    if model is not None:
        rules = (PROMPTS / "codegen-routing-system-prompt.txt").read_text(
            encoding="utf-8-sig"
        )
        context = [
            SystemMessage(
                content=rules
                + "\n只输出 HTML、MULTI_FILE 或 VUE_PROJECT 中的一个标识。"
            ),
            HumanMessage(content=prompt),
        ]
        try:
            reply = "".join(
                [part async for part in generate(model, context, False, 12)]
            )
            mode = reply.strip(' \t\r\n"').lower()
            if mode in ("html", "multi_file", "vue_project"):
                return mode
        except HTTPException:
            pass
    return fallback_mode(prompt)
