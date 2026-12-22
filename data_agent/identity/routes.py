"""Identity HTTP routes."""

from dataclasses import asdict

from fastapi import APIRouter, Depends, Response

from data_agent.identity.policy import audit


def mount(app, db_session, principal, bearer):
    router = APIRouter()

    @router.get("/v1/me")
    def me(p=Depends(principal)):
        return asdict(p)

    @router.post("/v1/auth/logout", status_code=204)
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

    app.include_router(router)
