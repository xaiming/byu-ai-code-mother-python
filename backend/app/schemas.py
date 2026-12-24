from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import (
    AnyHttpUrl,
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


class LoginInput(Credentials):
    remember_me: bool = Field(default=False, strict=True)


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
    auto_start: bool = False
    init_prompt: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)
    ]
    app_name: Name | None = None
    code_gen_type: CodeType | Literal["auto"] = "html"


class AppRename(Input):
    app_name: Name


class AdminAppUpdate(Input):
    app_name: Name | None = None
    cover: AnyHttpUrl | None = None
    priority: int | None = Field(default=None, ge=0, le=2147483647, strict=True)

    @model_validator(mode="after")
    def valid_patch(self):
        fields = self.model_fields_set
        if not fields or any(getattr(self, key) is None for key in fields - {"cover"}):
            raise ValueError("至少提供一项有效修改")
        if self.cover and (
            len(str(self.cover)) > 2048 or self.cover.username or self.cover.password
        ):
            raise ValueError("封面地址无效")
        return self


class AppFilter(Input):
    q: str = Field(default="", max_length=128)
    code_gen_type: CodeType | None = None
    page: int = Field(default=1, ge=1, le=1000000)
    size: int = Field(default=12, ge=1, le=50)
    sort: Literal["id", "updatedAt", "appName", "priority"] = "id"
    order: Literal["asc", "desc"] = "desc"


class AdminAppFilter(AppFilter):
    id: int | None = Field(default=None, gt=0, le=2**63 - 1)
    user_id: int | None = Field(default=None, gt=0, le=2**63 - 1)
    priority: int | None = Field(default=None, ge=0, le=2147483647)
    deleted: bool = False
    init_prompt: str = Field(default="", max_length=256)
    cover: str = Field(default="", max_length=256)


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


class AppSummary(View):
    id: int
    app_name: str
    cover: str | None
    priority: int
    code_gen_type: CodeType
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def mark_utc(cls, value: datetime) -> datetime:
        return value.replace(tzinfo=UTC)


class AppView(AppSummary):
    task_status: str | None = None
    task_step: str | None = None
    user_id: int
    init_prompt: str


class AdminAppView(AppView):
    deleted_at: datetime | None

    @field_validator("deleted_at")
    @classmethod
    def deleted_utc(cls, value: datetime | None) -> datetime | None:
        return value.replace(tzinfo=UTC) if value else None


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


class FileEdit(Input):
    base_version: int = Field(gt=0)
    path: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)
    ]
    content: Annotated[str, Field(max_length=600_000)]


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
    dist: dict[str, str] | None = None
    build_error: str | None = None
    version: VersionView | None
    files: dict[str, str]
    configured: bool


class RunCreate(GenerateInput):
    request_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class RunView(View):
    run_id: str
    app_id: int
    user_message: str
    generation_type: CodeType
    intent: str | None
    base_version_id: int | None
    result_version_id: int | None
    result_turn_id: int | None
    status: str
    current_step: str
    retry_count: int
    model_calls: int
    error_message: str | None
    retryable: bool
    build_result: dict | None
    quality_result: dict | None
    created_at: datetime
    finished_at: datetime | None

    @field_validator("created_at", "finished_at")
    @classmethod
    def mark_utc(cls, value: datetime | None):
        return value.replace(tzinfo=UTC) if value else None
