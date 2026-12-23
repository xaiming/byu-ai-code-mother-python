from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)
from pydantic.alias_generators import to_camel

type Role = Literal["user", "admin"]
type CodeType = Literal["html", "multi_file", "vue_project"]
type Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)
]


class Input(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, extra="forbid")


class Credentials(Input):
    user_account: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=4,
            max_length=64,
            pattern=r"^[a-zA-Z0-9_]+$",
            to_lower=True,
        ),
    ]
    user_password: SecretStr = Field(min_length=8, max_length=128)

    @field_validator("user_password")
    @classmethod
    def not_blank(cls, password: SecretStr) -> SecretStr:
        if not password.get_secret_value().strip():
            raise ValueError("密码不能为空")
        return password


class Registration(Credentials):
    check_password: SecretStr = Field(max_length=128)

    @model_validator(mode="after")
    def matching_passwords(self):
        if self.check_password != self.user_password:
            raise ValueError("两次密码不一致")
        return self


class Profile(Input):
    user_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)
    ]


class AccessUpdate(Input):
    user_role: Role
    is_active: bool = Field(strict=True)


class AppCreate(Input):
    init_prompt: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)
    ]
    app_name: Name | None = None
    code_gen_type: CodeType | Literal["auto"] = "html"


class AppRename(Input):
    app_name: Name


class View(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, from_attributes=True, populate_by_name=True
    )


class UserView(View):
    id: int
    user_account: str
    user_name: str
    user_role: Role
    is_active: bool


class LoginView(View):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserView


class AppView(View):
    id: int
    user_id: int
    app_name: str
    init_prompt: str
    code_gen_type: CodeType
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def mark_utc(cls, value: datetime) -> datetime:
        return value.replace(tzinfo=UTC)


class Page[T](View):
    items: list[T]
    total: int


class ChatInput(Input):
    message: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)
    ]


class TurnView(View):
    id: int
    question: str
    answer: str
    model: str
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def mark_utc(cls, value: datetime) -> datetime:
        return value.replace(tzinfo=UTC)


class HistoryView(View):
    items: list[TurnView]
    next_before: int | None
    model: str
    configured: bool


class GenerateInput(Input):
    message: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)
        ]
        | None
    ) = None
    base_version: int | None = Field(default=None, gt=0)


class VersionView(View):
    id: int
    code_gen_type: CodeType
    instruction: str
    model: str
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def mark_utc(cls, value: datetime) -> datetime:
        return value.replace(tzinfo=UTC)


class ProjectView(View):
    version: VersionView | None
    files: dict[str, str]
    configured: bool
