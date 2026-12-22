"""M1 and M2 HTTP API. Run migrations before starting this application."""

from dataclasses import asdict
from uuid import UUID

from fastapi import Depends, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from data_agent.db import begin_serialized, database_url, make_engine, sessions
from data_agent.environments import service
from data_agent.errors import DomainError
from data_agent.identity.auth import authenticate
from data_agent.identity.policy import (
    Policy,
    ResourceRef,
    audit,
    project_member,
    require_admin,
)
from data_agent.models import (
    AuditEvent,
    EnvironmentRevision,
    Grant,
    Membership,
    Project,
    Resource,
)
from data_agent.schemas import (
    AuthorizationRequest,
    EnvironmentPut,
    GrantPut,
    MemberPut,
    ProjectCreate,
    ResourceCreate,
    ResourcePut,
    ResourceStatus,
    ScopeRequest,
)


def create_app(engine=None):
    app = FastAPI(title="DataAgent", version="0.2.0")
    app.state.engine = engine if engine is not None else make_engine(database_url())
    app.state.sessions = sessions(app.state.engine)
    bearer = HTTPBearer(auto_error=False)

    def db_session():
        with app.state.sessions() as db:
            try:
                begin_serialized(db)
                yield db
                db.commit()
            except Exception:
                db.rollback()
                raise

    def principal(
        request: Request,
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
        db=Depends(db_session, scope="function"),
    ):
        if credentials is None:
            raise DomainError(401, "AUTH_REQUIRED")
        identity = authenticate(db, credentials.credentials)
        request.state.principal = identity
        return identity

    @app.exception_handler(DomainError)
    async def domain_error(request, exc):
        if exc.audit is None and hasattr(request.state, "principal"):
            identity = request.state.principal
            exc.audit = dict(
                tenant_id=identity.tenant_id,
                actor_id=identity.user_id,
                action="request.denied",
                target_id="request",
                allowed=False,
                reason=exc.code,
            )
        if exc.audit:
            try:
                with app.state.sessions.begin() as db:
                    db.add(AuditEvent(**exc.audit))
            except SQLAlchemyError:
                return JSONResponse(
                    status_code=503, content={"error": {"code": "POLICY_UNAVAILABLE"}}
                )
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else {}
        return JSONResponse(
            status_code=exc.status,
            content={"error": {"code": exc.code}},
            headers=headers,
        )

    @app.exception_handler(IntegrityError)
    async def conflict(request, exc):
        unique = (
            getattr(exc.orig, "sqlstate", None) == "23505"
            or getattr(exc.orig, "sqlite_errorname", None) == "SQLITE_CONSTRAINT_UNIQUE"
        )
        return JSONResponse(
            status_code=409 if unique else 503,
            content={"error": {"code": "CONFLICT" if unique else "POLICY_UNAVAILABLE"}},
        )

    @app.exception_handler(SQLAlchemyError)
    async def unavailable(request, exc):
        return JSONResponse(
            status_code=503, content={"error": {"code": "POLICY_UNAVAILABLE"}}
        )

    @app.exception_handler(RequestValidationError)
    async def validation(request, exc):
        # Pydantic errors may echo input values, including unexpected credentials.
        return JSONResponse(
            status_code=422, content={"error": {"code": "INVALID_INPUT"}}
        )

    @app.middleware("http")
    async def no_store(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/v1/me")
    def me(p=Depends(principal)):
        return asdict(p)

    @app.post("/v1/auth/logout", status_code=204)
    def logout(
        p=Depends(principal),
        credentials=Depends(bearer),
        db=Depends(db_session, scope="function"),
    ):
        import hashlib

        from sqlalchemy import update

        from data_agent.models import AuthSession

        db.execute(
            update(AuthSession)
            .where(
                AuthSession.token_digest
                == hashlib.sha256(credentials.credentials.encode()).hexdigest()
            )
            .values(revoked=True)
        )
        audit(db, p, "session.revoke", p.user_id, True, "ALLOWED")
        return Response(status_code=204)

    @app.get("/v1/projects")
    def projects(
        after: UUID | None = None,
        limit: int = Query(50, ge=1, le=100),
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        stmt = (
            select(Project)
            .join(Membership, Membership.project_id == Project.id)
            .where(
                Project.tenant_id == p.tenant_id,
                Project.status == "active",
                Membership.user_id == p.user_id,
                Membership.status == "active",
            )
        )
        if after:
            stmt = stmt.where(Project.id > str(after))
        rows = db.scalars(stmt.order_by(Project.id).limit(limit + 1)).all()
        audit(db, p, "projects.list", p.user_id, True, "ALLOWED")
        return {
            "items": [{"id": row.id, "name": row.name} for row in rows[:limit]],
            "next_cursor": rows[limit - 1].id if len(rows) > limit else None,
        }

    @app.post("/v1/projects", status_code=201)
    def project_create(
        body: ProjectCreate,
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        return service.create_project(db, p, body)

    @app.put("/v1/projects/{project_id}/members/{user_id}")
    def member_put(
        project_id: UUID,
        user_id: UUID,
        body: MemberPut,
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        return service.put_member(db, p, str(project_id), str(user_id), body)

    @app.get("/v1/projects/{project_id}/members")
    def member_list(
        project_id: UUID,
        after: UUID | None = None,
        limit: int = Query(50, ge=1, le=100),
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        require_admin(db, p, str(project_id))
        stmt = select(Membership).where(Membership.project_id == str(project_id))
        if after:
            stmt = stmt.where(Membership.id > str(after))
        rows = db.scalars(stmt.order_by(Membership.id).limit(limit + 1)).all()
        audit(db, p, "members.list", str(project_id), True, "ALLOWED", str(project_id))
        return {
            "items": [
                {
                    "id": row.id,
                    "user_id": row.user_id,
                    "role": row.role,
                    "status": row.status,
                }
                for row in rows[:limit]
            ],
            "next_cursor": rows[limit - 1].id if len(rows) > limit else None,
        }

    @app.get("/v1/projects/{project_id}/workspace")
    def workspace(
        project_id: UUID, p=Depends(principal), db=Depends(db_session, scope="function")
    ):
        return Policy(db).workspace(p, str(project_id))

    @app.get("/v1/projects/{project_id}/environment")
    def environment(
        project_id: UUID, p=Depends(principal), db=Depends(db_session, scope="function")
    ):
        return service.environment_view(db, p, str(project_id))

    @app.get("/v1/projects/{project_id}/environment/revisions")
    def revisions(
        project_id: UUID,
        after: int = Query(0, ge=0),
        limit: int = Query(50, ge=1, le=100),
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        require_admin(db, p, str(project_id))
        rows = db.scalars(
            select(EnvironmentRevision)
            .where(
                EnvironmentRevision.project_id == str(project_id),
                EnvironmentRevision.revision > after,
            )
            .order_by(EnvironmentRevision.revision)
            .limit(limit + 1)
        ).all()
        audit(
            db,
            p,
            "environment.revisions",
            str(project_id),
            True,
            "ALLOWED",
            str(project_id),
        )
        return {
            "items": [
                {
                    key: getattr(row, key)
                    for key in (
                        "revision",
                        "status",
                        "config",
                        "actor_id",
                        "reason",
                        "created_at",
                    )
                }
                for row in rows[:limit]
            ],
            "next_cursor": rows[limit - 1].revision if len(rows) > limit else None,
        }

    @app.put("/v1/projects/{project_id}/environment")
    def environment_put(
        project_id: UUID,
        body: EnvironmentPut,
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        return service.put_environment(db, p, str(project_id), body)

    @app.get("/v1/projects/{project_id}/resources")
    def resource_list(
        project_id: UUID,
        after: UUID | None = None,
        limit: int = Query(50, ge=1, le=100),
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        require_admin(db, p, str(project_id))
        stmt = select(Resource).where(Resource.project_id == str(project_id))
        if after:
            stmt = stmt.where(Resource.id > str(after))
        rows = db.scalars(stmt.order_by(Resource.id).limit(limit + 1)).all()
        audit(
            db, p, "resources.list", str(project_id), True, "ALLOWED", str(project_id)
        )
        return {
            "items": [
                {
                    "id": row.id,
                    "name": row.name,
                    "kind": row.kind,
                    "status": row.status,
                    "source_version": row.source_version,
                }
                for row in rows[:limit]
            ],
            "next_cursor": rows[limit - 1].id if len(rows) > limit else None,
        }

    @app.post("/v1/projects/{project_id}/resources", status_code=201)
    def resource_create(
        project_id: UUID,
        body: ResourceCreate,
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        return service.create_resource(db, p, str(project_id), body)

    @app.put("/v1/projects/{project_id}/resources/{resource_id}")
    def resource_put(
        project_id: UUID,
        resource_id: UUID,
        body: ResourcePut,
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        return service.put_resource(db, p, str(project_id), str(resource_id), body)

    @app.put("/v1/projects/{project_id}/resources/{resource_id}/status")
    def resource_status(
        project_id: UUID,
        resource_id: UUID,
        body: ResourceStatus,
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        return service.set_resource_status(
            db, p, str(project_id), str(resource_id), body
        )

    @app.get("/v1/projects/{project_id}/resources/{resource_id}/grants")
    def grants(
        project_id: UUID,
        resource_id: UUID,
        after: UUID | None = None,
        limit: int = Query(50, ge=1, le=100),
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        require_admin(db, p, str(project_id))
        service.resource_in_project(db, str(project_id), str(resource_id))
        stmt = select(Grant).where(Grant.resource_id == str(resource_id))
        if after:
            stmt = stmt.where(Grant.id > str(after))
        rows = db.scalars(stmt.order_by(Grant.id).limit(limit + 1)).all()
        audit(db, p, "grants.list", str(resource_id), True, "ALLOWED", str(project_id))
        return {
            "items": [
                {
                    key: getattr(row, key)
                    for key in (
                        "id",
                        "subject_kind",
                        "subject_id",
                        "action",
                        "effect",
                        "constraints",
                        "expires_at",
                    )
                }
                for row in rows[:limit]
            ],
            "next_cursor": rows[limit - 1].id if len(rows) > limit else None,
        }

    @app.put("/v1/projects/{project_id}/resources/{resource_id}/grants")
    def grant_put(
        project_id: UUID,
        resource_id: UUID,
        body: GrantPut,
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        return service.put_grant(db, p, str(project_id), str(resource_id), body)

    @app.delete(
        "/v1/projects/{project_id}/resources/{resource_id}/grants/{grant_id}",
        status_code=204,
    )
    def grant_delete(
        project_id: UUID,
        resource_id: UUID,
        grant_id: UUID,
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        service.delete_grant(db, p, str(project_id), str(resource_id), str(grant_id))
        return Response(status_code=204)

    @app.post("/v1/projects/{project_id}/authorize")
    def authorize(
        project_id: UUID,
        body: AuthorizationRequest,
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        policy = Policy(db)
        ref = ResourceRef(str(project_id), str(body.resource_id))
        if not policy.authorize(p, "discover", ref, record=False).allowed:
            payload = audit(
                db, p, body.action, ref.resource_id, False, "NOT_FOUND", ref.project_id
            )
            raise DomainError(404, "NOT_FOUND", payload)
        return asdict(policy.authorize(p, body.action, ref))

    @app.post("/v1/projects/{project_id}/scope")
    def scope(
        project_id: UUID,
        body: ScopeRequest,
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        return asdict(
            Policy(db).resolve_scope(
                p, str(project_id), [str(item) for item in body.source_ids]
            )
        )

    @app.get("/v1/projects/{project_id}/audit")
    def audit_list(
        project_id: UUID,
        after: UUID | None = None,
        limit: int = Query(50, ge=1, le=100),
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        project, member = project_member(db, p, str(project_id))
        if member.role != "auditor":
            payload = audit(
                db, p, "audit.read", project.id, False, "ACTION_DENIED", project.id
            )
            raise DomainError(403, "ACTION_DENIED", payload)
        stmt = select(AuditEvent).where(
            AuditEvent.tenant_id == p.tenant_id, AuditEvent.project_id == project.id
        )
        if after:
            stmt = stmt.where(AuditEvent.id > str(after))
        rows = db.scalars(stmt.order_by(AuditEvent.id).limit(limit + 1)).all()
        audit(db, p, "audit.read", project.id, True, "ALLOWED", project.id)
        return {
            "items": [
                {
                    key: getattr(row, key)
                    for key in (
                        "id",
                        "created_at",
                        "actor_id",
                        "action",
                        "target_id",
                        "allowed",
                        "reason",
                        "revision",
                    )
                }
                for row in rows[:limit]
            ],
            "next_cursor": rows[limit - 1].id if len(rows) > limit else None,
        }

    from data_agent.runs.routes import mount

    mount(app, db_session, principal, bearer)
    return app
