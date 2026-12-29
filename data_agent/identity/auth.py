"""Opaque bearer sessions, issued by trusted server provisioning or an IdP adapter."""

import hashlib
import secrets
from dataclasses import dataclass

from sqlalchemy import select

from data_agent.errors import DomainError
from data_agent.models import AuthSession, Tenant, User, now


@dataclass(frozen=True)
class Principal:
    tenant_id: str
    user_id: str
    tenant_role: str


def issue_session(db, user: User, ttl_seconds: int = 3600) -> str:
    if not 1 <= ttl_seconds <= 86400:
        raise ValueError("Session lifetime must be between 1 and 86400 seconds")
    token = secrets.token_urlsafe(32)
    db.add(
        AuthSession(
            tenant_id=user.tenant_id,
            user_id=user.id,
            token_digest=hashlib.sha256(token.encode()).hexdigest(),
            expires_at=now() + ttl_seconds,
        )
    )
    return token


def authenticate(db, token: str) -> Principal:
    if not token or len(token) > 256:
        raise DomainError(401, "AUTH_REQUIRED")
    digest = hashlib.sha256(token.encode()).hexdigest()
    row = db.execute(
        select(AuthSession, User, Tenant)
        .join(
            User,
            (AuthSession.user_id == User.id)
            & (AuthSession.tenant_id == User.tenant_id),
        )
        .join(Tenant, User.tenant_id == Tenant.id)
        .where(
            AuthSession.token_digest == digest,
            AuthSession.revoked.is_(False),
            AuthSession.expires_at > now(),
            User.status == "active",
            Tenant.status == "active",
        )
    ).first()
    if row is None:
        raise DomainError(401, "AUTH_REQUIRED")
    return Principal(row.User.tenant_id, row.User.id, row.User.tenant_role)


COOKIE_NAME = "data_agent_session"


def request_token(request, credentials):
    if credentials is not None:
        return credentials.credentials
    return request.cookies.get(COOKIE_NAME, "")


def require_browser_header(request):
    if request.headers.get("x-requested-with") != "DataAgent":
        raise DomainError(403, "BROWSER_REQUEST_REQUIRED")
