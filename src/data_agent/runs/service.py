"""M2 transactions. Caller commits before exposing results or events."""

import hashlib
from dataclasses import asdict

from sqlalchemy import delete, func, select, update

from data_agent.errors import DomainError
from data_agent.identity.auth import Principal
from data_agent.identity.policy import Policy, audit, project_member, require_admin
from data_agent.models import (
    AgentVersion,
    Conversation,
    Environment,
    EnvironmentRevision,
    Message,
    ProjectAgent,
    Reservation,
    Run,
    RunAttempt,
    RunEvent,
    Tenant,
    User,
    identifier,
    now,
)

from .state import ACTIVE, TERMINAL, transition


def agent_available(db, principal, project_id, version_id):
    version = db.scalar(
        select(AgentVersion)
        .join(ProjectAgent, ProjectAgent.agent_version_id == AgentVersion.id)
        .where(
            AgentVersion.id == version_id,
            AgentVersion.tenant_id == principal.tenant_id,
            ProjectAgent.project_id == project_id,
            ProjectAgent.enabled.is_(True),
            AgentVersion.enabled.is_(True),
        )
    )
    if version is None or version.build_ref != "mock-v1":
        raise DomainError(409, "VERSION_DISABLED")
    return version


def publish_agent(db, p, project_id, body):
    require_admin(db, p, project_id)
    version = db.scalar(
        select(AgentVersion).where(
            AgentVersion.tenant_id == p.tenant_id,
            AgentVersion.name == body.name,
            AgentVersion.version == body.version,
        )
    )
    if version is None:
        version = AgentVersion(
            tenant_id=p.tenant_id, name=body.name, version=body.version
        )
        db.add(version)
        db.flush()
    link = db.scalar(
        select(ProjectAgent).where(
            ProjectAgent.project_id == project_id,
            ProjectAgent.agent_version_id == version.id,
        )
    )
    if link is None:
        db.add(
            ProjectAgent(
                tenant_id=p.tenant_id,
                project_id=project_id,
                agent_version_id=version.id,
            )
        )
    audit(db, p, "agent.publish", version.id, True, "ALLOWED", project_id)
    return {
        "id": version.id,
        "name": version.name,
        "version": version.version,
        "build_ref": version.build_ref,
    }


def create_conversation(db, p, project_id, body):
    project_member(db, p, project_id)
    agent_available(db, p, project_id, str(body.agent_version_id))
    scope = Policy(db).resolve_scope(
        p, project_id, [str(item) for item in body.source_ids]
    )
    row = Conversation(
        tenant_id=p.tenant_id,
        project_id=project_id,
        environment_id=scope.environment_id,
        owner_id=p.user_id,
        agent_version_id=str(body.agent_version_id),
        source_ids=sorted({str(item) for item in body.source_ids}),
        scope_fingerprint=scope.fingerprint,
    )
    db.add(row)
    db.flush()
    audit(db, p, "conversation.create", row.id, True, "ALLOWED", project_id)
    return {
        "id": row.id,
        "agent_version_id": row.agent_version_id,
        "source_ids": row.source_ids,
        "scope": asdict(scope),
    }


def conversation(db, p, conversation_id, *, scope=True):
    row = db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.tenant_id == p.tenant_id,
            Conversation.owner_id == p.user_id,
            Conversation.status == "active",
        )
    )
    if row is None:
        raise DomainError(404, "NOT_FOUND")
    project_member(db, p, row.project_id)
    db.refresh(row)
    if row.status != "active":
        raise DomainError(404, "NOT_FOUND")
    if scope:
        try:
            current = Policy(db).resolve_scope(p, row.project_id, row.source_ids)
        except DomainError:
            raise DomainError(403, "SCOPE_CHANGED") from None
        if current.fingerprint != row.scope_fingerprint:
            raise DomainError(403, "SCOPE_CHANGED")
    return row


def get_run(db, p, run_id, *, scope=True):
    row = db.scalar(
        select(Run).where(
            Run.id == run_id, Run.tenant_id == p.tenant_id, Run.actor_id == p.user_id
        )
    )
    if row is None:
        raise DomainError(404, "NOT_FOUND")
    conversation(db, p, row.conversation_id, scope=scope)
    # Project lock serializes state changes in Postgres. Refresh after waiting.
    db.refresh(row)
    return row


def view_run(run):
    return {
        "run_id": run.id,
        "conversation_id": run.conversation_id,
        "status": run.status,
        "error_code": run.error_code,
        "result": run.result if run.status == "succeeded" else None,
        "events_url": f"/v1/runs/{run.id}/events",
        "last_event_id": run.event_seq,
        "retryable": run.error_code in {"LEASE_EXHAUSTED", "EXECUTION_FAILED"},
    }


def emit(db, run, kind, **payload):
    allowed = (
        {"status", "error_code", "reason"}
        if kind.startswith("run.") and kind[4:] in ACTIVE | TERMINAL
        else ({"step", "label"} if kind == "step.started" else None)
    )
    if (
        allowed is None
        or set(payload) - allowed
        or any(
            value is not None and (not isinstance(value, str) or len(value) > 256)
            for value in payload.values()
        )
    ):
        raise DomainError(422, "INVALID_EVENT")
    run.event_seq += 1
    db.add(
        RunEvent(
            run_id=run.id,
            seq=run.event_seq,
            kind=kind,
            payload={"run_id": run.id, **payload},
        )
    )


def reserve(db, run):
    # User lock protects a user's quota across projects. Project lock is already held.
    db.scalar(select(User).where(User.id == run.actor_id).with_for_update())
    for kind, target, cap in [
        ("user", run.actor_id, 2),
        ("project", run.project_id, 8),
    ]:
        count = db.scalar(
            select(func.count())
            .select_from(Reservation)
            .where(
                Reservation.scope_kind == kind,
                Reservation.scope_id == target,
                Reservation.state == "held",
            )
        )
        if count >= cap:
            raise DomainError(429, "BUDGET_EXCEEDED")
    for kind, target in [("user", run.actor_id), ("project", run.project_id)]:
        db.add(Reservation(run_id=run.id, scope_kind=kind, scope_id=target))


def submit(db, p, conversation_id, message, key):
    c = conversation(db, p, conversation_id)
    digest = hashlib.sha256(message.encode()).hexdigest()
    prior = db.scalar(
        select(Run).where(
            Run.conversation_id == c.id,
            Run.actor_id == p.user_id,
            Run.request_key == key,
        )
    )
    if prior:
        if prior.input_digest != digest:
            raise DomainError(409, "KEY_REUSED")
        return view_run(prior)
    agent_available(db, p, c.project_id, c.agent_version_id)
    if db.scalar(
        select(Run.id).where(Run.conversation_id == c.id, Run.status.in_(ACTIVE))
    ):
        raise DomainError(409, "RUN_ACTIVE")
    env = db.get(Environment, c.environment_id)
    revision = db.scalar(
        select(EnvironmentRevision).where(
            EnvironmentRevision.environment_id == env.id,
            EnvironmentRevision.revision == env.current_revision,
        )
    )
    scope = Policy(db).resolve_scope(p, c.project_id, c.source_ids)
    run = Run(
        id=identifier(),
        tenant_id=p.tenant_id,
        project_id=c.project_id,
        environment_id=c.environment_id,
        actor_id=p.user_id,
        conversation_id=c.id,
        agent_version_id=c.agent_version_id,
        turn=1
        + db.scalar(
            select(func.count()).select_from(Run).where(Run.conversation_id == c.id)
        ),
        request_key=key,
        input_digest=digest,
        input_text=message,
        source_versions=list(scope.sources),
        scope_fingerprint=scope.fingerprint,
        env_revision=env.current_revision,
        deadline=now() + revision.config["limits"]["run_seconds"],
        event_seq=0,
    )
    db.add(run)
    db.flush()
    reserve(db, run)
    emit(db, run, "run.queued", status="queued")
    c.updated_at = now()
    audit(db, p, "run.submit", run.id, True, "ALLOWED", c.project_id)
    return view_run(run)


def finish_attempt(db, run, status):
    attempt = db.scalar(
        select(RunAttempt).where(
            RunAttempt.run_id == run.id, RunAttempt.epoch == run.epoch
        )
    )
    if attempt and attempt.finished_at is None:
        attempt.status, attempt.finished_at = status, now()


def finish(db, run, status, error=None):
    transition(run, status)
    run.error_code = error
    run.lease_until = None
    finish_attempt(db, run, status)
    db.execute(
        update(Reservation).where(Reservation.run_id == run.id).values(state="released")
    )
    emit(db, run, "run." + status, status=status, error_code=error)
    p = Principal(run.tenant_id, run.actor_id, "member")
    audit(db, p, "run." + status, run.id, True, error or "ALLOWED", run.project_id)


def cancel(db, p, run_id):
    run = get_run(db, p, run_id, scope=False)
    if run.status in TERMINAL or run.status == "cancelling":
        return {"run_id": run.id, "status": run.status}
    if run.status in {"queued", "waiting_approval"}:
        finish(db, run, "cancelled")
    else:
        transition(run, "cancelling")
        # The old epoch loses permission immediately. Worker/sweeper acknowledges.
        finish_attempt(db, run, "cancelling")
        run.epoch += 1
        emit(db, run, "run.cancelling", status="cancelling")
    audit(db, p, "run.cancel", run.id, True, "ALLOWED", run.project_id)
    return {"run_id": run.id, "status": run.status}


def execution_access(db, run):
    user, tenant = db.get(User, run.actor_id), db.get(Tenant, run.tenant_id)
    if user.status != "active" or tenant.status != "active":
        raise DomainError(403, "ACCESS_REVOKED")
    p = Principal(run.tenant_id, run.actor_id, user.tenant_role)
    conversation(db, p, run.conversation_id)
    agent_available(db, p, run.project_id, run.agent_version_id)
    return p


def lock_internal(db, run_id, *, skip_locked=False):
    initial = db.get(Run, run_id)
    if initial is None:
        raise DomainError(404, "NOT_FOUND")
    # Same project-first lock order as API mutations, even after membership revocation.
    from data_agent.models import Project

    project = db.scalar(
        select(Project)
        .where(Project.id == initial.project_id)
        .with_for_update(skip_locked=skip_locked)
    )
    if project is None:
        return None
    db.refresh(initial)
    return initial


def guard(db, run):
    if run.deadline <= now():
        finish(db, run, "expired", "DEADLINE_EXCEEDED")
        return False
    try:
        execution_access(db, run)
    except DomainError as exc:
        finish(
            db,
            run,
            "failed",
            "VERSION_DISABLED" if exc.code == "VERSION_DISABLED" else "ACCESS_REVOKED",
        )
        return False
    return True


def claim(db, worker_id, lease_seconds=30):
    # Queue is persisted in runs. Conditional refresh under the project lock makes
    # competing workers safe without relying on in-process locks.
    candidates = db.scalars(
        select(Run.id)
        .where(Run.status == "queued")
        .order_by(Run.created_at, Run.id)
        .limit(100)
    ).all()
    for run_id in candidates:
        run = lock_internal(db, run_id, skip_locked=True)
        if run is None or run.status != "queued" or not guard(db, run):
            continue
        transition(run, "running")
        run.epoch += 1
        run.worker_id, run.lease_until = (
            worker_id,
            min(now() + lease_seconds, run.deadline),
        )
        db.add(RunAttempt(run_id=run.id, epoch=run.epoch, worker_id=worker_id))
        emit(db, run, "run.running", status="running")
        return {"run_id": run.id, "epoch": run.epoch}
    return None


def owned(db, run_id, epoch):
    run = lock_internal(db, run_id)
    if run.status != "running" or run.epoch != epoch or run.lease_until <= now():
        raise DomainError(409, "LEASE_LOST")
    return run


def renew(db, run_id, epoch, lease_seconds=30):
    run = owned(db, run_id, epoch)
    if not guard(db, run):
        return False
    run.lease_until = min(now() + lease_seconds, run.deadline)
    return True


def complete(db, run_id, epoch, result):
    run = owned(db, run_id, epoch)
    if not guard(db, run):
        return False
    run.result = result
    db.add_all(
        [
            Message(run_id=run.id, role="user", content=run.input_text),
            Message(run_id=run.id, role="assistant", content=result["text"]),
        ]
    )
    db.get(Conversation, run.conversation_id).updated_at = now()
    finish(db, run, "succeeded")
    return True


def sweep(db):
    count = 0
    for run_id in db.scalars(
        select(Run.id).where(Run.status.in_(ACTIVE)).order_by(Run.id)
    ).all():
        run = lock_internal(db, run_id, skip_locked=True)
        if run is None or run.status not in ACTIVE:
            continue
        if run.status == "cancelling":
            finish(db, run, "cancelled")
        elif not guard(db, run):
            pass
        elif run.status == "running" and run.lease_until <= now():
            finish_attempt(db, run, "lease_expired")
            if (
                db.scalar(
                    select(func.count())
                    .select_from(RunAttempt)
                    .where(RunAttempt.run_id == run.id)
                )
                >= 3
            ):
                finish(db, run, "failed", "LEASE_EXHAUSTED")
            else:
                transition(run, "queued")
                run.epoch += 1  # fence the old process before requeue
                run.lease_until, run.worker_id = None, None
                emit(db, run, "run.queued", status="queued", reason="lease_expired")
        else:
            continue
        count += 1
    purge_deleted(db)
    return count


def purge_deleted(db):
    for c in db.scalars(
        select(Conversation).where(Conversation.status == "deleted")
    ).all():
        runs = db.scalars(select(Run).where(Run.conversation_id == c.id)).all()
        if any(run.status in ACTIVE for run in runs):
            continue
        for run in runs:
            run.input_text, run.result = "", None
            run.event_floor = run.event_seq
            db.execute(delete(Message).where(Message.run_id == run.id))
            db.execute(delete(RunEvent).where(RunEvent.run_id == run.id))
        c.source_ids = []


def events(db, p, run_id, after, limit=100):
    run = get_run(db, p, run_id)
    if after < run.event_floor or run.created_at < now() - 86400:
        raise DomainError(410, "EVENT_CURSOR_EXPIRED")
    if after > run.event_seq:
        raise DomainError(422, "INVALID_EVENT_CURSOR")
    rows = db.scalars(
        select(RunEvent)
        .where(RunEvent.run_id == run.id, RunEvent.seq > after)
        .order_by(RunEvent.seq)
        .limit(limit)
    ).all()
    return [
        {"id": row.seq, "event": row.kind, "data": row.payload} for row in rows
    ], run.status in TERMINAL
