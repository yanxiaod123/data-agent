import pytest
from sqlalchemy import select

from data_agent.identity.passwords import set_password
from data_agent.models import AuthSession, LocalAccount, Tenant, User, now

HEADERS = {"X-Requested-With": "DataAgent"}
PASSWORD = "测试密码 with spaces 2026!"


@pytest.fixture
def local_account(platform):
    with platform["factory"].begin() as db:
        account = set_password(
            db, db.get(User, platform["users"]["east"].id), "east.login", PASSWORD
        )
        db.flush()
        assert account.password_hash != PASSWORD and account.password_hash.startswith(
            "$argon2id$"
        )
    return platform


def login(p, username="east.login", password=PASSWORD):
    return p["client"].post(
        "/v1/auth/login",
        json={"username": username, "password": password},
        headers=HEADERS,
    )


def test_login_cookie_restore_csrf_and_logout(local_account):
    p = local_account
    response = login(p, " EAST.LOGIN ")
    assert response.status_code == 200 and response.json() == {"expires_in": 3600}
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/v1" in cookie
    assert p["client"].get("/v1/me").json()["username"] == "east.login"
    assert p["client"].post("/v1/auth/logout").status_code == 403
    assert p["client"].post("/v1/auth/logout", headers=HEADERS).status_code == 204
    assert p["client"].get("/v1/me").status_code == 401


def test_failures_persist_lock_and_unknown_accounts_are_uniform(local_account):
    p = local_account
    unknown = login(p, "unknown.account", "wrong")
    for _ in range(5):
        response = login(p, password="wrong")
        assert response.status_code == unknown.status_code == 401
        assert response.json() == unknown.json()
    with p["factory"]() as db:
        a = db.scalar(select(LocalAccount))
        assert a.failed_attempts == 5 and a.locked_until > now()
    assert login(p).status_code == 401
    with p["factory"].begin() as db:
        db.scalar(select(LocalAccount)).locked_until = now() - 1
    assert login(p).status_code == 200


def test_password_change_revokes_all_sessions_and_preserves_whitespace(local_account):
    p = local_account
    assert login(p).status_code == 200
    other = login(p).cookies.get("data_agent_session")
    new = "  新密码 has intentional spaces!  "
    assert (
        p["client"]
        .post(
            "/v1/auth/password",
            headers=HEADERS,
            json={"current_password": "wrong", "new_password": new},
        )
        .status_code
        == 400
    )
    assert (
        p["client"]
        .post(
            "/v1/auth/password",
            headers=HEADERS,
            json={"current_password": PASSWORD, "new_password": new},
        )
        .status_code
        == 204
    )
    assert (
        p["client"]
        .get("/v1/me", headers={"Cookie": "data_agent_session=" + other})
        .status_code
        == 401
    )
    assert login(p, password=PASSWORD).status_code == 401
    assert login(p, password=new.strip()).status_code == 401
    assert login(p, password=new).status_code == 200


@pytest.mark.parametrize("kind", ["user", "tenant"])
def test_disabled_identity_cannot_login(local_account, kind):
    p = local_account
    with p["factory"].begin() as db:
        obj = (
            db.get(User, p["users"]["east"].id)
            if kind == "user"
            else db.get(Tenant, p["users"]["east"].tenant_id)
        )
        obj.status = "disabled"
    assert login(p).status_code == 401


def test_password_provisioning_does_not_grant_data_or_accept_duplicates(local_account):
    p = local_account
    with p["factory"].begin() as db:
        set_password(db, db.get(User, p["users"]["admin"].id), "admin.login", PASSWORD)
    assert login(p, "admin.login").status_code == 200
    workspace = p["client"].get(f"/v1/projects/{p['p1']}/workspace").json()
    assert workspace["actions"] == ["project.manage"] and workspace["sources"] == []
    assert (
        p["client"]
        .post("/v1/auth/login", json={"username": "admin.login", "password": PASSWORD})
        .status_code
        == 403
    )
    with p["factory"]() as db:
        from data_agent.errors import DomainError

        with pytest.raises(DomainError, match="USERNAME_UNAVAILABLE"):
            set_password(
                db, db.get(User, p["users"]["national"].id), "admin.login", PASSWORD
            )


def test_login_audit_failure_prevents_session_issuance(local_account):
    from sqlalchemy import func, text

    p = local_account
    with p["factory"]() as db:
        initial = db.scalar(select(func.count()).select_from(AuthSession))
    with p["engine"].begin() as c:
        if c.dialect.name == "sqlite":
            c.execute(
                text(
                    "CREATE TRIGGER reject_login_audit BEFORE INSERT ON audit_events WHEN NEW.action='auth.login' BEGIN SELECT RAISE(ABORT,'unavailable'); END"
                )
            )
        else:
            c.execute(
                text(
                    "CREATE FUNCTION reject_login_audit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.action='auth.login' THEN RAISE EXCEPTION 'unavailable'; END IF; RETURN NEW; END $$"
                )
            )
            c.execute(
                text(
                    "CREATE TRIGGER reject_login_audit BEFORE INSERT ON audit_events FOR EACH ROW EXECUTE FUNCTION reject_login_audit()"
                )
            )
    response = login(p)
    assert response.status_code == 503 and "set-cookie" not in response.headers
    with p["factory"]() as db:
        assert db.scalar(select(func.count()).select_from(AuthSession)) == initial


def test_https_cookie_and_invalid_inputs_do_not_echo_credentials(
    local_account, monkeypatch
):
    monkeypatch.setenv("DATA_AGENT_COOKIE_SECURE", "1")
    response = login(local_account)
    assert response.status_code == 200 and "Secure" in response.headers["set-cookie"]
    secret = "never echo this password"
    response = local_account["client"].post(
        "/v1/auth/login",
        headers=HEADERS,
        json={"username": "east.login", "password": secret, "unexpected": secret},
    )
    assert response.status_code == 422 and secret not in response.text
    with local_account["factory"]() as db:
        user = db.get(User, local_account["users"]["east"].id)
        from data_agent.errors import DomainError

        for invalid in ["short", "a" * 129]:
            with pytest.raises(DomainError, match="INVALID_INPUT"):
                set_password(db, user, "east.login", invalid)
