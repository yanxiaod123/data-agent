"""Local password authentication using the established Argon2id implementation."""

import re
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import select, update

from data_agent.errors import DomainError
from data_agent.models import AuthSession, LocalAccount, Tenant, User, now

from .auth import Principal, issue_session
from .policy import audit

HASHER = PasswordHasher()
DUMMY_HASH = HASHER.hash(secrets.token_urlsafe(32))


def normalize_username(value):
    return value.strip().casefold()


def verify(encoded, password):
    try:
        return HASHER.verify(encoded, password)
    except (VerificationError, InvalidHashError):
        return False


def set_password(db, user, username, password, *, reason="TRUSTED_PROVISIONING"):
    username = normalize_username(username)
    if (
        not re.fullmatch(r"[a-z0-9][a-z0-9._@+-]{2,119}", username)
        or not 12 <= len(password) <= 128
    ):
        raise DomainError(422, "INVALID_INPUT")
    collision = db.scalar(select(LocalAccount).where(LocalAccount.username == username))
    if collision and collision.user_id != user.id:
        raise DomainError(409, "USERNAME_UNAVAILABLE")
    account = db.scalar(
        select(LocalAccount).where(LocalAccount.user_id == user.id).with_for_update()
    )
    if account is None:
        account = LocalAccount(tenant_id=user.tenant_id, user_id=user.id)
        db.add(account)
    account.username, account.password_hash = username, HASHER.hash(password)
    account.failed_attempts, account.locked_until = 0, None
    account.password_changed_at = now()
    db.execute(
        update(AuthSession).where(AuthSession.user_id == user.id).values(revoked=True)
    )
    audit(
        db,
        Principal(user.tenant_id, user.id, user.tenant_role),
        "password.set",
        user.id,
        True,
        reason,
    )
    return account


def password_login(db, username, password):
    account = db.scalar(
        select(LocalAccount)
        .where(LocalAccount.username == normalize_username(username))
        .with_for_update()
    )
    valid = verify(account.password_hash if account else DUMMY_HASH, password)
    if not account:
        return None
    user, tenant = db.get(User, account.user_id), db.get(Tenant, account.tenant_id)
    p = Principal(user.tenant_id, user.id, user.tenant_role)
    locked = account.locked_until is not None and account.locked_until > now()
    if locked or not valid or user.status != "active" or tenant.status != "active":
        if not locked:
            if account.locked_until is not None:
                account.failed_attempts = 0
            account.failed_attempts += 1
            account.locked_until = now() + 900 if account.failed_attempts >= 5 else None
        audit(db, p, "auth.login", user.id, False, "INVALID_CREDENTIALS")
        return None
    account.failed_attempts, account.locked_until = 0, None
    if HASHER.check_needs_rehash(account.password_hash):
        account.password_hash = HASHER.hash(password)
    token = issue_session(db, user, 3600)
    audit(db, p, "auth.login", user.id, True, "ALLOWED")
    return token
