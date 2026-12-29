"""M1 and M2 HTTP API. Run migrations before starting this application."""

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from data_agent.db import begin_serialized, database_url, make_engine, sessions
from data_agent.errors import DomainError
from data_agent.identity.auth import authenticate, request_token, require_browser_header
from data_agent.models import AuditEvent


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
        identity = authenticate(db, request_token(request, credentials))
        if credentials is None and request.method not in {"GET", "HEAD", "OPTIONS"}:
            require_browser_header(request)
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

    from data_agent.environments.routes import mount as mount_environments
    from data_agent.identity.routes import mount as mount_identity
    from data_agent.runs.routes import mount as mount_runs

    mount_identity(app, db_session, principal, bearer)
    mount_environments(app, db_session, principal)
    mount_runs(app, db_session, principal, bearer)
    return app
