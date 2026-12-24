"""Контракт HTTP API чекпойнта 4."""

from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeFloat,
    NonNegativeInt,
    PositiveInt,
    SecretStr,
    StringConstraints,
    model_validator,
)

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Id = Annotated[PositiveInt, Field(strict=True)]
Verdict = Literal["correct", "incorrect", "uncertain"]


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Credentials(Schema):
    username: Text
    password: SecretStr = Field(min_length=1)


class User(Schema):
    user_id: Id
    username: Text


class Token(Schema):
    access_token: Text
    token_type: Literal["bearer"]


class ModelInfo(Schema):
    name: Text
    version: Text


class Info(Schema):
    description: Text
    diagnosis: ModelInfo
    retrieval: ModelInfo


class Health(Schema):
    database: bool
    catalog: bool
    diagnosis: bool
    retrieval: bool


class Task(Schema):
    task_id: Text
    title: Text
    condition: Text


class ForwardRequest(Schema):
    task_id: Text
    solution: Text = Field(description="Полный текст решения в свободной форме")
    previous_attempt_id: Id | None = None


class _Result(Schema):
    attempt_id: Id
    message: Text


class Hint(_Result):
    verdict: Literal["incorrect"]
    action: Literal["hint"]
    first_error_step: Id | None = Field(
        description="Номер ошибочного шага с единицы, если его можно определить по тексту"
    )
    suggested_skill_id: Text | None
    next_task_id: None


class Clarification(_Result):
    verdict: Literal["uncertain"]
    action: Literal["clarify"]
    first_error_step: None
    suggested_skill_id: None
    next_task_id: None


class _Correct(_Result):
    verdict: Literal["correct"]
    first_error_step: None
    suggested_skill_id: None


class Practice(_Correct):
    action: Literal["practice"]
    next_task_id: Text


class Complete(_Correct):
    action: Literal["complete"]
    next_task_id: None


ForwardResponse = Annotated[
    Hint | Clarification | Practice | Complete, Field(discriminator="action")
]


class HistoryQuery(Schema):
    task_id: Text | None = None
    verdict: Verdict | None = None
    date_from: AwareDatetime | None = None
    date_to: AwareDatetime | None = None
    limit: int = Field(default=20, ge=1, le=100)
    offset: NonNegativeInt = 0

    @model_validator(mode="after")
    def check_interval(self) -> Self:
        if self.date_from and self.date_to and self.date_from >= self.date_to:
            raise ValueError("date_from должен быть раньше date_to")
        return self


class Attempt(Schema):
    request: ForwardRequest
    result: ForwardResponse
    after_hint: bool
    created_at: AwareDatetime
    duration_ms: NonNegativeFloat

    @model_validator(mode="after")
    def check_result(self) -> Self:
        if self.after_hint and self.request.previous_attempt_id is None:
            raise ValueError("Для решения после подсказки нужна предыдущая попытка")
        if self.result.attempt_id == self.request.previous_attempt_id:
            raise ValueError("Попытка не может ссылаться на себя")
        if self.result.next_task_id == self.request.task_id:
            raise ValueError("Следующая задача должна отличаться от текущей")
        return self


class History(Schema):
    items: list[Attempt]
    total: NonNegativeInt


class Deleted(Schema):
    deleted: NonNegativeInt


class Stats(Schema):
    count: NonNegativeInt
    mean_ms: NonNegativeFloat | None
    p50_ms: NonNegativeFloat | None
    p90_ms: NonNegativeFloat | None
    p95_ms: NonNegativeFloat | None
    p99_ms: NonNegativeFloat | None

    @model_validator(mode="after")
    def check_times(self) -> Self:
        times = (self.mean_ms, self.p50_ms, self.p90_ms, self.p95_ms, self.p99_ms)
        if any((value is None) != (self.count == 0) for value in times):
            raise ValueError("Времена равны null только для пустой истории")
        return self


class ApiError(Schema):
    code: Literal[
        "task_mismatch",
        "unauthorized",
        "forbidden",
        "task_not_found",
        "attempt_not_found",
        "username_taken",
        "validation_error",
        "model_unavailable",
        "storage_unavailable",
        "auth_unavailable",
    ]
    message: Text
