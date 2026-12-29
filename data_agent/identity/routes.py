"""Identity HTTP routes."""

import hashlib
import os
from dataclasses import asdict

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select, update

from data_agent.identity.auth import COOKIE_NAME, request_token, require_browser_header
from data_agent.identity.passwords import password_login, set_password, verify
from data_agent.identity.policy import audit
from data_agent.models import LocalAccount, User
from data_agent.schemas import PasswordChange, PasswordLogin


def mount(app, db_session, principal, bearer):
    router = APIRouter()

    @router.post("/v1/auth/login")
    def login(
        request: Request, body: PasswordLogin, db=Depends(db_session, scope="function")
    ):
        require_browser_header(request)
        token = password_login(db, body.username, body.password)
        if token is None:
            # Return normally so failure counters and audit commit atomically.
            return JSONResponse(
                status_code=401, content={"error": {"code": "INVALID_CREDENTIALS"}}
            )
        result = JSONResponse({"expires_in": 3600})
        result.set_cookie(
            COOKIE_NAME,
            token,
            max_age=3600,
            httponly=True,
            secure=os.environ.get("DATA_AGENT_COOKIE_SECURE") == "1",
            samesite="strict",
            path="/v1",
        )
        return result

    @router.post("/v1/auth/password", status_code=204)
    def change_password(
        request: Request,
        body: PasswordChange,
        p=Depends(principal),
        db=Depends(db_session, scope="function"),
    ):
        account = db.scalar(
            select(LocalAccount)
            .where(LocalAccount.user_id == p.user_id)
            .with_for_update()
        )
        if account is None or not verify(account.password_hash, body.current_password):
            audit(db, p, "password.change", p.user_id, False, "INVALID_CREDENTIALS")
            return JSONResponse(
                status_code=400, content={"error": {"code": "INVALID_CREDENTIALS"}}
            )
        set_password(
            db,
            db.get(User, p.user_id),
            account.username,
            body.new_password,
            reason="CURRENT_PASSWORD_VERIFIED",
        )
        audit(db, p, "password.change", p.user_id, True, "ALLOWED")
        response = Response(status_code=204)
        response.delete_cookie(COOKIE_NAME, path="/v1")
        return response

    @router.get("/v1/me")
    def me(p=Depends(principal), db=Depends(db_session, scope="function")):
        user = db.get(User, p.user_id)
        account = db.scalar(
            select(LocalAccount).where(LocalAccount.user_id == p.user_id)
        )
        return {
            **asdict(p),
            "display_name": user.display_name,
            "username": account.username if account else None,
        }

    @router.post("/v1/auth/logout", status_code=204)
    def logout(
        request: Request,
        p=Depends(principal),
        credentials=Depends(bearer),
        db=Depends(db_session, scope="function"),
    ):

        from data_agent.models import AuthSession

        db.execute(
            update(AuthSession)
            .where(
                AuthSession.token_digest
                == hashlib.sha256(
                    request_token(request, credentials).encode()
                ).hexdigest()
            )
            .values(revoked=True)
        )
        audit(db, p, "session.revoke", p.user_id, True, "ALLOWED")
        response = Response(status_code=204)
        response.delete_cookie(COOKIE_NAME, path="/v1")
        return response

    app.include_router(router)
