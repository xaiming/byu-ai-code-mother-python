from pydantic import BaseModel


class BaseResponse[T](BaseModel):
    """与 Java 版 BaseResponse<T> 保持相同的 JSON 字段。"""

    code: int = 0
    data: T
    message: str = "ok"
