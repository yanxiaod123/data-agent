"""Strict input schemas. Ownership and connector secrets never come from end users."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Role = Literal["admin", "analyst", "member", "auditor"]
Action = Literal["discover", "query", "read", "export", "view_sql"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ProjectCreate(Input):
    name: str = Field(min_length=1, max_length=120)


class MemberPut(Input):
    role: Role
    status: Literal["active", "revoked"] = "active"


class Limits(Input):
    run_seconds: int = Field(default=300, ge=1, le=86400)
    query_seconds: int = Field(default=30, ge=1, le=3600)
    max_rows: int = Field(default=10000, ge=1, le=1000000)
    max_result_bytes: int = Field(default=10485760, ge=1024, le=1073741824)


class EnvironmentConfig(Input):
    limits: Limits = Field(default_factory=Limits)
    storage_ref: str = Field(default="private-default", min_length=1, max_length=120)
    model_policy_ref: str = Field(
        default="no-external-model", min_length=1, max_length=120
    )


class EnvironmentPut(Input):
    expected_revision: int = Field(ge=1)
    status: Literal["active", "paused", "archived"]
    config: EnvironmentConfig
    reason: str = Field(min_length=1, max_length=255)


class ResourceCreate(Input):
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["dataset", "knowledge"]
    source_version: str = Field(min_length=1, max_length=120)
    connector_ref: str = Field(
        min_length=1, max_length=255, pattern=r"^[a-zA-Z0-9_./-]+$"
    )
    secret_ref: str | None = Field(
        default=None, max_length=255, pattern=r"^secrets/[a-zA-Z0-9_./-]+$"
    )


class ResourcePut(ResourceCreate):
    expected_source_version: str = Field(min_length=1, max_length=120)


class ResourceStatus(Input):
    status: Literal["active", "disabled"]


class RowFilter(Input):
    field: str = Field(
        min_length=1, max_length=120, pattern=r"^[a-zA-Z_][a-zA-Z0-9_.]*$"
    )
    op: Literal["in"] = "in"
    values: list[str] = Field(min_length=1, max_length=100)

    @field_validator("values")
    @classmethod
    def canonical_values(cls, values):
        if any(not value or len(value) > 255 for value in values):
            raise ValueError("Invalid filter value")
        return sorted(set(values))


class Constraints(Input):
    rows: list[RowFilter] = Field(default_factory=list, max_length=30)
    columns: list[str] | None = Field(default=None, max_length=200)
    masked_columns: list[str] = Field(default_factory=list, max_length=200)

    @field_validator("columns", "masked_columns")
    @classmethod
    def canonical_columns(cls, values):
        if values is None:
            return values
        if any(not value or len(value) > 120 for value in values):
            raise ValueError("Invalid column")
        return sorted(set(values))


class GrantPut(Input):
    subject_kind: Literal["user", "role"]
    subject_id: str
    action: Action
    effect: Literal["allow", "deny"]
    constraints: Constraints = Field(default_factory=Constraints)
    expires_at: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def valid_subject(self):
        if self.subject_kind == "user":
            self.subject_id = str(UUID(self.subject_id))
        elif self.subject_id not in {"admin", "analyst", "member", "auditor"}:
            raise ValueError("Unknown role")
        return self


class ScopeRequest(Input):
    source_ids: list[UUID] = Field(min_length=1, max_length=50)


class AuthorizationRequest(Input):
    resource_id: UUID
    action: Action


class AgentPublish(Input):
    name: str = Field(default="模拟分析助手", min_length=1, max_length=120)
    version: str = Field(default="v1", min_length=1, max_length=40)


class AgentToggle(Input):
    enabled: bool


class ConversationCreate(ScopeRequest):
    agent_version_id: UUID


class RunCreate(Input):
    message: str = Field(min_length=1, max_length=20000)


class PasswordLogin(Input):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    username: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=1, max_length=128)


class PasswordChange(Input):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)
