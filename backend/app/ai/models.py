import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import aclosing, asynccontextmanager

from fastapi import HTTPException
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from openai import APITimeoutError, AuthenticationError, RateLimitError

from app.ai.code_parser import InvalidProject
from app.core.config import Settings
from app.schemas import TurnView

logger = logging.getLogger(__name__)


def build_model(settings: Settings, *, codegen: bool = False) -> ChatOpenAI | None:
    if not settings.chat_configured:
        return None
    return ChatOpenAI(
        model=settings.deepseek_model,
        api_key=settings.deepseek_api_key,
        base_url=str(settings.deepseek_base_url),
        timeout=settings.codegen_timeout_seconds
        if codegen
        else settings.chat_timeout_seconds,
        max_retries=0,
        use_responses_api=False,
        stream_usage=False,
        extra_body={
            "thinking": {"type": "disabled"},
            "max_tokens": settings.codegen_max_tokens
            if codegen
            else settings.chat_max_tokens,
        },
    )


def messages(prompt: str, turns: list[TurnView], question: str) -> list[BaseMessage]:
    result: list[BaseMessage] = [
        SystemMessage(
            content=(
                "你是应用开发助手，帮助用户梳理需求、设计方案并解答问题。"
                "当前仅支持对话，不能操作文件或部署应用。以下是用户的应用背景。"
            )
        ),
        HumanMessage(content=f"应用初始需求：{prompt}"),
    ]
    for turn in turns:
        result.extend(
            [HumanMessage(content=turn.question), AIMessage(content=turn.answer)]
        )
    result.append(HumanMessage(content=question))
    return result


@asynccontextmanager
async def model_request(timeout: int):
    try:
        async with asyncio.timeout(timeout):
            yield
    except (HTTPException, InvalidProject):
        raise
    except (TimeoutError, APITimeoutError) as exc:
        raise HTTPException(504, "模型响应超时，请重试") from exc
    except AuthenticationError as exc:
        raise HTTPException(502, "模型服务鉴权失败，请检查后端密钥") from exc
    except RateLimitError as exc:
        raise HTTPException(429, "模型请求过于频繁，请稍后再试") from exc
    except Exception as exc:
        logger.warning("Model request failed (%s)", type(exc).__name__)
        raise HTTPException(
            502, "模型调用失败，请检查服务地址、模型和账户额度"
        ) from exc


async def generate(
    model: ChatOpenAI, context: list[BaseMessage], stream: bool, timeout: int
) -> AsyncIterator[str]:
    """Only a normal completion may be added to the conversation."""
    async with model_request(timeout):
        if stream:
            finish = None
            async with aclosing(model.astream(context)) as chunks:
                async for chunk in chunks:
                    finish = chunk.response_metadata.get("finish_reason") or finish
                    if chunk.text:
                        yield chunk.text
        else:
            reply = await model.ainvoke(context)
            finish = reply.response_metadata.get("finish_reason")
            if reply.text:
                yield reply.text
        if finish != "stop":
            raise HTTPException(502, "模型回复未完整结束，请缩短问题后重试")
