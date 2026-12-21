from fastapi import APIRouter

from byu_ai_code_mother.core.response import BaseResponse

router = APIRouter(tags=["系统"])


@router.get("/health", summary="检查服务是否存活")
async def health() -> BaseResponse[str]:
    return BaseResponse(data="healthy")
