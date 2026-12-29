import asyncio
import json
import time
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from data_agent.db import begin_serialized
from data_agent.environments.service import changed
from data_agent.errors import DomainError
from data_agent.identity.auth import authenticate, request_token
from data_agent.identity.policy import audit, project_member, require_admin
from data_agent.models import (
    AgentVersion,
    Conversation,
    Message,
    ProjectAgent,
    Run,
)
from data_agent.schemas import AgentPublish, AgentToggle, ConversationCreate, RunCreate

from . import service as s
from .state import ACTIVE


def mount(app, db_session, principal, bearer):
    router = APIRouter(prefix="/v1")

    @router.get("/projects/{project_id}/agents")
    def agent_list(
        project_id: UUID,
        after: UUID | None = None,
        limit: int = Query(50, ge=1, le=100),
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        require_admin(db, p, str(project_id))
        stmt = (
            select(AgentVersion, ProjectAgent)
            .join(ProjectAgent, ProjectAgent.agent_version_id == AgentVersion.id)
            .where(
                ProjectAgent.project_id == str(project_id),
                AgentVersion.tenant_id == p.tenant_id,
            )
        )
        if after:
            stmt = stmt.where(AgentVersion.id > str(after))
        rows = db.execute(stmt.order_by(AgentVersion.id).limit(limit + 1)).all()
        audit(db, p, "agents.list", str(project_id), True, "ALLOWED", str(project_id))
        return {
            "items": [
                {
                    "id": v.id,
                    "name": v.name,
                    "version": v.version,
                    "build_ref": v.build_ref,
                    "enabled": link.enabled,
                    "version_enabled": v.enabled,
                }
                for v, link in rows[:limit]
            ],
            "next_cursor": rows[limit - 1].AgentVersion.id
            if len(rows) > limit
            else None,
        }

    @router.post("/projects/{project_id}/agents", status_code=201)
    def publish(
        project_id: UUID,
        body: AgentPublish,
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        return s.publish_agent(db, p, str(project_id), body)

    @router.put("/projects/{project_id}/agents/{version_id}")
    def toggle(
        project_id: UUID,
        version_id: UUID,
        body: AgentToggle,
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        project = require_admin(db, p, str(project_id))
        link = db.scalar(
            select(ProjectAgent).where(
                ProjectAgent.project_id == str(project_id),
                ProjectAgent.agent_version_id == str(version_id),
            )
        )
        if link is None:
            raise DomainError(404, "NOT_FOUND")
        link.enabled = body.enabled
        changed(db, project)
        audit(db, p, "agent.toggle", str(version_id), True, "ALLOWED", str(project_id))
        return {"id": str(version_id), "enabled": link.enabled}

    @router.post("/projects/{project_id}/conversations", status_code=201)
    def create(
        project_id: UUID,
        body: ConversationCreate,
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        return s.create_conversation(db, p, str(project_id), body)

    @router.get("/projects/{project_id}/conversations")
    def listing(
        project_id: UUID,
        after: UUID | None = None,
        limit: int = Query(50, ge=1, le=100),
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        project_member(db, p, str(project_id))
        stmt = select(Conversation).where(
            Conversation.project_id == str(project_id),
            Conversation.owner_id == p.user_id,
            Conversation.status == "active",
        )
        if after:
            stmt = stmt.where(Conversation.id > str(after))
        rows = db.scalars(stmt.order_by(Conversation.id).limit(limit + 1)).all()
        items = []
        for row in rows[:limit]:
            try:
                s.conversation(db, p, row.id)
                items.append(
                    {
                        "id": row.id,
                        "status": "active",
                        "agent_version_id": row.agent_version_id,
                        "source_ids": row.source_ids,
                        "updated_at": row.updated_at,
                    }
                )
            except DomainError:
                items.append({"id": row.id, "status": "restricted"})
        return {
            "items": items,
            "next_cursor": rows[limit - 1].id if len(rows) > limit else None,
        }

    @router.get("/conversations/{conversation_id}")
    def detail(
        conversation_id: UUID,
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        c = s.conversation(db, p, str(conversation_id))
        messages = db.execute(
            select(Message, Run)
            .join(Run, Message.run_id == Run.id)
            .where(Run.conversation_id == c.id, Run.status == "succeeded")
            .order_by(Run.turn, Message.role.desc())
        ).all()
        active = db.scalar(
            select(Run).where(Run.conversation_id == c.id, Run.status.in_(ACTIVE))
        )
        audit(db, p, "conversation.read", c.id, True, "ALLOWED", c.project_id)
        return {
            "id": c.id,
            "agent_version_id": c.agent_version_id,
            "source_ids": c.source_ids,
            "messages": [
                {
                    "id": row.Message.id,
                    "run_id": row.Run.id,
                    "role": row.Message.role,
                    "content": row.Message.content,
                }
                for row in messages
            ],
            "active_run": s.view_run(active) if active else None,
        }

    @router.delete("/conversations/{conversation_id}", status_code=202)
    def remove(
        conversation_id: UUID,
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        c = s.conversation(db, p, str(conversation_id), scope=False)
        for run in db.scalars(
            select(Run).where(Run.conversation_id == c.id, Run.status.in_(ACTIVE))
        ).all():
            s.cancel(db, p, run.id)
        c.status = "deleted"
        audit(db, p, "conversation.delete", c.id, True, "ALLOWED", c.project_id)
        return {"conversation_id": c.id, "status": "deleted", "cleanup_job_id": c.id}

    @router.post("/conversations/{conversation_id}/runs", status_code=202)
    def submit(
        conversation_id: UUID,
        body: RunCreate,
        key: str = Header(
            alias="Idempotency-Key",
            min_length=1,
            max_length=128,
            pattern=r"^[\x21-\x7e]+$",
        ),
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        return s.submit(db, p, str(conversation_id), body.message, key)

    @router.get("/runs/{run_id}")
    def detail_run(
        run_id: UUID, p=Depends(principal), db=Depends(db_session, scope="function")
    ):
        run = s.get_run(db, p, str(run_id))
        audit(db, p, "run.read", run.id, True, "ALLOWED", run.project_id)
        return s.view_run(run)

    @router.post("/runs/{run_id}/cancel")
    def cancel(
        run_id: UUID, p=Depends(principal), db=Depends(db_session, scope="function")
    ):
        return s.cancel(db, p, str(run_id))

    @router.get("/runs/{run_id}/events")
    def stream(
        request: Request,
        run_id: UUID,
        last: str = Header("0", alias="Last-Event-ID"),
        follow: bool = True,
        credentials=Depends(bearer),
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        if (
            not last.isascii()
            or not last.isdigit()
            or len(last) > 10
            or int(last) > 2147483647
        ):
            raise DomainError(422, "INVALID_EVENT_CURSOR")
        s.events(db, p, str(run_id), int(last))  # preflight before response headers

        def batch(cursor):
            with app.state.sessions() as session:
                try:
                    begin_serialized(session)
                    identity = authenticate(
                        session, request_token(request, credentials)
                    )
                    result = s.events(session, identity, str(run_id), cursor)
                    session.commit()
                    return result
                except Exception:
                    session.rollback()
                    raise

        async def generate():
            cursor, end = int(last), time.monotonic() + 25
            while time.monotonic() < end:
                try:
                    rows, terminal = await asyncio.to_thread(batch, cursor)
                except DomainError as exc:
                    yield (
                        "event: stream.closed\ndata: "
                        + json.dumps({"code": exc.code})
                        + "\n\n"
                    )
                    break
                except Exception:
                    yield 'event: stream.closed\ndata: {"code":"POLICY_UNAVAILABLE"}\n\n'
                    break
                for row in rows:
                    cursor = row["id"]
                    yield f"id: {cursor}\nevent: {row['event']}\ndata: {json.dumps(row['data'], ensure_ascii=False)}\n\n"
                if (terminal or not follow) and len(rows) < 100:
                    break
                if not rows:
                    yield ": heartbeat\n\n"
                    await asyncio.sleep(1)

        return StreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    app.include_router(router)
