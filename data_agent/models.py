"""M1 and M2 metadata. Composite foreign keys enforce tenant/project ownership."""

import time
import uuid

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def identifier() -> str:
    return str(uuid.uuid4())


def now() -> int:
    return int(time.time())


class Base(DeclarativeBase):
    pass


class Record:
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    created_at: Mapped[int] = mapped_column(BigInteger, default=now)


class Tenant(Record, Base):
    __tablename__ = "tenants"
    name: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16), default="active")
    __table_args__ = (CheckConstraint("status IN ('active','disabled')"),)


class User(Record, Base):
    __tablename__ = "users"
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"))
    external_subject: Mapped[str] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(120))
    tenant_role: Mapped[str] = mapped_column(String(16), default="member")
    status: Mapped[str] = mapped_column(String(16), default="active")
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "external_subject"),
        CheckConstraint("tenant_role IN ('admin','member')"),
        CheckConstraint("status IN ('active','disabled')"),
    )


class AuthSession(Record, Base):
    __tablename__ = "auth_sessions"
    tenant_id: Mapped[str] = mapped_column(String(36))
    user_id: Mapped[str] = mapped_column(String(36))
    token_digest: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[int] = mapped_column(BigInteger)
    revoked: Mapped[bool] = mapped_column(default=False)
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "user_id"], ["users.tenant_id", "users.id"]),
    )


class Project(Record, Base):
    __tablename__ = "projects"
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"))
    name: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16), default="active")
    access_revision: Mapped[int] = mapped_column(Integer, default=1)
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        CheckConstraint("status IN ('active','archived')"),
        CheckConstraint("access_revision > 0"),
    )


class Membership(Record, Base):
    __tablename__ = "memberships"
    tenant_id: Mapped[str] = mapped_column(String(36))
    project_id: Mapped[str] = mapped_column(String(36))
    user_id: Mapped[str] = mapped_column(String(36))
    role: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="active")
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id"], ["projects.tenant_id", "projects.id"]
        ),
        ForeignKeyConstraint(["tenant_id", "user_id"], ["users.tenant_id", "users.id"]),
        UniqueConstraint("project_id", "user_id"),
        CheckConstraint("role IN ('admin','analyst','member','auditor')"),
        CheckConstraint("status IN ('active','revoked')"),
        Index("memberships_user_status", "user_id", "status", "project_id"),
    )


class Environment(Record, Base):
    __tablename__ = "environments"
    tenant_id: Mapped[str] = mapped_column(String(36))
    project_id: Mapped[str] = mapped_column(String(36), unique=True)
    status: Mapped[str] = mapped_column(String(16), default="active")
    current_revision: Mapped[int] = mapped_column(Integer, default=1)
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id"], ["projects.tenant_id", "projects.id"]
        ),
        UniqueConstraint("tenant_id", "project_id", "id"),
        CheckConstraint("status IN ('active','paused','archived')"),
        CheckConstraint("current_revision > 0"),
    )


class EnvironmentRevision(Record, Base):
    __tablename__ = "environment_revisions"
    tenant_id: Mapped[str] = mapped_column(String(36))
    project_id: Mapped[str] = mapped_column(String(36))
    environment_id: Mapped[str] = mapped_column(String(36))
    revision: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="active")
    config: Mapped[dict] = mapped_column(JSON)
    actor_id: Mapped[str] = mapped_column(String(36))
    reason: Mapped[str] = mapped_column(String(255))
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "environment_id"],
            ["environments.tenant_id", "environments.project_id", "environments.id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "actor_id"], ["users.tenant_id", "users.id"]
        ),
        UniqueConstraint("environment_id", "revision"),
        CheckConstraint("status IN ('active','paused','archived')"),
        CheckConstraint("revision > 0"),
    )


class Resource(Record, Base):
    __tablename__ = "resources"
    tenant_id: Mapped[str] = mapped_column(String(36))
    project_id: Mapped[str] = mapped_column(String(36))
    environment_id: Mapped[str] = mapped_column(String(36))
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="registered")
    source_version: Mapped[str] = mapped_column(String(120))
    connector_ref: Mapped[str] = mapped_column(String(255))
    secret_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "environment_id"],
            ["environments.tenant_id", "environments.project_id", "environments.id"],
        ),
        UniqueConstraint("tenant_id", "project_id", "id"),
        UniqueConstraint("environment_id", "name"),
        CheckConstraint("kind IN ('dataset','knowledge')"),
        CheckConstraint("status IN ('registered','active','disabled')"),
        Index("resources_environment_status", "environment_id", "status", "id"),
    )


class Grant(Record, Base):
    __tablename__ = "grants"
    tenant_id: Mapped[str] = mapped_column(String(36))
    project_id: Mapped[str] = mapped_column(String(36))
    resource_id: Mapped[str] = mapped_column(String(36))
    subject_kind: Mapped[str] = mapped_column(String(8))
    subject_id: Mapped[str] = mapped_column(String(36))
    # Populated for user subjects so the database can enforce project membership.
    subject_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    action: Mapped[str] = mapped_column(String(32))
    effect: Mapped[str] = mapped_column(String(8))
    constraints: Mapped[dict] = mapped_column(JSON)
    expires_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "resource_id"],
            ["resources.tenant_id", "resources.project_id", "resources.id"],
        ),
        ForeignKeyConstraint(
            ["project_id", "subject_user_id"],
            ["memberships.project_id", "memberships.user_id"],
        ),
        UniqueConstraint("resource_id", "subject_kind", "subject_id", "action"),
        CheckConstraint("subject_kind IN ('user','role')"),
        CheckConstraint("effect IN ('allow','deny')"),
        CheckConstraint("action IN ('discover','query','read','export','view_sql')"),
        CheckConstraint(
            "(subject_kind = 'user' AND subject_user_id IS NOT NULL AND subject_user_id = subject_id) OR (subject_kind = 'role' AND subject_user_id IS NULL AND subject_id IN ('admin','analyst','member','auditor'))"
        ),
        Index("grants_resource_action", "resource_id", "action"),
    )


class AuditEvent(Record, Base):
    __tablename__ = "audit_events"
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"))
    project_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    actor_id: Mapped[str] = mapped_column(String(36))
    action: Mapped[str] = mapped_column(String(64))
    target_id: Mapped[str] = mapped_column(String(120))
    allowed: Mapped[bool] = mapped_column()
    reason: Mapped[str] = mapped_column(String(64))
    revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    __table_args__ = (
        Index("audit_project_created", "tenant_id", "project_id", "created_at", "id"),
    )


class AgentVersion(Record, Base):
    __tablename__ = "agent_versions"
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"))
    name: Mapped[str] = mapped_column(String(120))
    version: Mapped[str] = mapped_column(String(40))
    build_ref: Mapped[str] = mapped_column(String(40), default="mock-v1")
    state_schema_version: Mapped[int] = mapped_column(default=1)
    enabled: Mapped[bool] = mapped_column(default=True)
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "name", "version"),
    )


class ProjectAgent(Record, Base):
    __tablename__ = "project_agents"
    tenant_id: Mapped[str] = mapped_column(String(36))
    project_id: Mapped[str] = mapped_column(String(36))
    agent_version_id: Mapped[str] = mapped_column(String(36))
    enabled: Mapped[bool] = mapped_column(default=True)
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id"], ["projects.tenant_id", "projects.id"]
        ),
        ForeignKeyConstraint(
            ["tenant_id", "agent_version_id"],
            ["agent_versions.tenant_id", "agent_versions.id"],
        ),
        UniqueConstraint("project_id", "agent_version_id"),
    )


class Conversation(Record, Base):
    __tablename__ = "conversations"
    tenant_id: Mapped[str] = mapped_column(String(36))
    project_id: Mapped[str] = mapped_column(String(36))
    environment_id: Mapped[str] = mapped_column(String(36))
    owner_id: Mapped[str] = mapped_column(String(36))
    agent_version_id: Mapped[str] = mapped_column(String(36))
    source_ids: Mapped[list] = mapped_column(JSON)
    scope_fingerprint: Mapped[str] = mapped_column(String(64))
    thread_id: Mapped[str] = mapped_column(String(36), unique=True, default=identifier)
    status: Mapped[str] = mapped_column(String(16), default="active")
    updated_at: Mapped[int] = mapped_column(BigInteger, default=now)
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "environment_id"],
            ["environments.tenant_id", "environments.project_id", "environments.id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "owner_id"], ["users.tenant_id", "users.id"]
        ),
        ForeignKeyConstraint(
            ["project_id", "agent_version_id"],
            ["project_agents.project_id", "project_agents.agent_version_id"],
        ),
        UniqueConstraint("tenant_id", "project_id", "environment_id", "owner_id", "id"),
        UniqueConstraint("id", "agent_version_id"),
        CheckConstraint("status IN ('active','deleted')"),
        Index("conversations_owner", "tenant_id", "owner_id", "project_id", "id"),
    )


class Run(Record, Base):
    __tablename__ = "runs"
    tenant_id: Mapped[str] = mapped_column(String(36))
    project_id: Mapped[str] = mapped_column(String(36))
    environment_id: Mapped[str] = mapped_column(String(36))
    actor_id: Mapped[str] = mapped_column(String(36))
    conversation_id: Mapped[str] = mapped_column(String(36))
    agent_version_id: Mapped[str] = mapped_column(ForeignKey("agent_versions.id"))
    turn: Mapped[int] = mapped_column(Integer)
    request_key: Mapped[str] = mapped_column(String(128))
    input_digest: Mapped[str] = mapped_column(String(64))
    input_text: Mapped[str] = mapped_column(String(20000))
    source_versions: Mapped[list] = mapped_column(JSON)
    scope_fingerprint: Mapped[str] = mapped_column(String(64))
    env_revision: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(24), default="queued")
    epoch: Mapped[int] = mapped_column(default=0)
    lease_until: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    worker_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    deadline: Mapped[int] = mapped_column(BigInteger)
    event_seq: Mapped[int] = mapped_column(default=0)
    event_floor: Mapped[int] = mapped_column(default=0)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    __table_args__ = (
        ForeignKeyConstraint(
            [
                "tenant_id",
                "project_id",
                "environment_id",
                "actor_id",
                "conversation_id",
            ],
            [
                "conversations.tenant_id",
                "conversations.project_id",
                "conversations.environment_id",
                "conversations.owner_id",
                "conversations.id",
            ],
        ),
        ForeignKeyConstraint(
            ["conversation_id", "agent_version_id"],
            ["conversations.id", "conversations.agent_version_id"],
        ),
        UniqueConstraint("conversation_id", "turn"),
        UniqueConstraint("tenant_id", "conversation_id", "actor_id", "request_key"),
        CheckConstraint(
            "status IN ('queued','running','waiting_approval','cancelling','succeeded','failed','cancelled','expired')"
        ),
        CheckConstraint("epoch >= 0 AND event_seq >= 0 AND event_floor >= 0"),
        Index("runs_queue", "status", "created_at", "id"),
        Index("runs_leases", "status", "lease_until"),
        Index(
            "runs_one_active",
            "conversation_id",
            unique=True,
            sqlite_where=text(
                "status IN ('queued','running','waiting_approval','cancelling')"
            ),
            postgresql_where=text(
                "status IN ('queued','running','waiting_approval','cancelling')"
            ),
        ),
    )


class RunAttempt(Record, Base):
    __tablename__ = "run_attempts"
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    epoch: Mapped[int] = mapped_column(Integer)
    worker_id: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(24), default="running")
    finished_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    __table_args__ = (
        UniqueConstraint("run_id", "epoch"),
        CheckConstraint("epoch > 0"),
    )


class RunEvent(Record, Base):
    __tablename__ = "run_events"
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    seq: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSON)
    __table_args__ = (
        UniqueConstraint("run_id", "seq"),
        CheckConstraint("seq > 0"),
    )


class Message(Record, Base):
    __tablename__ = "messages"
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(String(20000))
    __table_args__ = (
        UniqueConstraint("run_id", "role"),
        CheckConstraint("role IN ('user','assistant')"),
    )


class Reservation(Record, Base):
    __tablename__ = "reservations"
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    scope_kind: Mapped[str] = mapped_column(String(16))
    scope_id: Mapped[str] = mapped_column(String(36))
    state: Mapped[str] = mapped_column(String(16), default="held")
    __table_args__ = (
        UniqueConstraint("run_id", "scope_kind"),
        CheckConstraint("state IN ('held','released')"),
        Index("reservations_held", "scope_kind", "scope_id", "state"),
    )


class LocalAccount(Record, Base):
    __tablename__ = "local_accounts"
    tenant_id: Mapped[str] = mapped_column(String(36))
    user_id: Mapped[str] = mapped_column(String(36), unique=True)
    username: Mapped[str] = mapped_column(String(120), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    password_changed_at: Mapped[int] = mapped_column(BigInteger, default=now)
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "user_id"], ["users.tenant_id", "users.id"]),
        CheckConstraint("failed_attempts >= 0"),
    )
