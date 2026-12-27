from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from data_agent.errors import DomainError
from data_agent.identity.auth import authenticate
from data_agent.models import (
    AuditEvent,
    AuthSession,
    Environment,
    EnvironmentRevision,
    Membership,
    Resource,
    User,
    now,
)


def scope(p, name="east", ids=None):
    return p["call"](
        name,
        "POST",
        f"/projects/{p['p1']}/scope",
        json={"source_ids": ids or [p["r1"]]},
    )


def decision(p, name, action, resource=None):
    return p["call"](
        name,
        "POST",
        f"/projects/{p['p1']}/authorize",
        json={"action": action, "resource_id": resource or p["r1"]},
    )


def test_identity_and_session_revocation(platform):
    p = platform
    assert p["client"].get("/v1/projects").status_code == 401
    assert (
        p["client"]
        .get("/v1/me", headers={"Authorization": "Bearer forged"})
        .status_code
        == 401
    )
    assert p["call"]("east", "GET", "/me").json()["user_id"] == p["users"]["east"].id
    with p["factory"].begin() as db:
        auth = db.scalar(
            select(AuthSession).where(AuthSession.user_id == p["users"]["national"].id)
        )
        auth.expires_at = now() - 1
    assert p["call"]("national", "GET", "/me").status_code == 401
    assert p["call"]("east", "POST", "/auth/logout").status_code == 204
    assert p["call"]("east", "GET", "/me").status_code == 401


def test_directory_isolation_and_private_metadata(platform):
    p = platform
    assert [
        item["id"] for item in p["call"]("east", "GET", "/projects").json()["items"]
    ] == [p["p1"]]
    for route in ["workspace", "environment", "resources", "members", "audit"]:
        response = p["call"]("outsider", "GET", f"/projects/{p['p1']}/{route}")
        missing = p["call"]("outsider", "GET", f"/projects/{uuid4()}/{route}")
        assert response.status_code == missing.status_code == 404
        assert response.json() == missing.json()
    for name in ["east", "national"]:
        workspace = p["call"](name, "GET", f"/projects/{p['p1']}/workspace")
        assert [item["id"] for item in workspace.json()["sources"]] == [p["r1"]]
        assert "secrets/" not in workspace.text and "connectors/" not in workspace.text
        assert (
            "export" in workspace.json()["sources"][0]["actions"]
            if name == "national"
            else "export" not in workspace.json()["sources"][0]["actions"]
        )
    assert (
        p["call"]("admin", "GET", f"/projects/{p['p1']}/workspace").json()["sources"]
        == []
    )
    assert decision(p, "admin", "query").status_code == 404
    assert decision(p, "east", "query", p["r2"]).status_code == 404
    assert scope(p, ids=[p["r1"], p["r2"]]).status_code == 404


def test_effective_scopes_and_parallel_users(platform):
    p = platform
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(
            pool.map(lambda name: scope(p, name).json(), ["east", "national"] * 8)
        )
    east, national = responses[:2]
    assert east["fingerprint"] != national["fingerprint"]
    fixture = [
        {"region": "华东", "amount": 80, "private": "hidden"},
        {"region": "华北", "amount": 123456, "private": "north-marker"},
    ]

    # A connector stub enforces actual returned constraints, not the user's name.
    def read(constraints):
        return [
            {
                key: value
                for key, value in row.items()
                if constraints["columns"] is None or key in constraints["columns"]
            }
            for row in fixture
            if all(row[rule["field"]] in rule["values"] for rule in constraints["rows"])
        ]

    assert read(east["sources"][0]["constraints"]) == [{"region": "华东", "amount": 80}]
    assert len(read(national["sources"][0]["constraints"])) == 2
    assert all(
        response["fingerprint"] == (east if i % 2 == 0 else national)["fingerprint"]
        for i, response in enumerate(responses)
    )


def test_deny_intersection_expiry_and_fingerprint(platform):
    p = platform
    before = scope(p).json()["fingerprint"]
    p["grant"]("east", "export")
    assert scope(p).json()["fingerprint"] == before
    p["grant"](
        "analyst",
        "query",
        {
            "rows": [{"field": "region", "values": ["华北", "华东"]}],
            "columns": ["amount"],
            "masked_columns": ["amount"],
        },
        subject_kind="role",
    )
    result = scope(p).json()
    assert result["fingerprint"] != before
    assert result["sources"][0]["constraints"] == {
        "rows": [{"field": "region", "op": "in", "values": ["华东"]}],
        "columns": ["amount"],
        "masked_columns": ["amount"],
    }
    deny = p["grant"]("analyst", "query", effect="deny", subject_kind="role")
    assert decision(p, "east", "query").json()["reason"] == "EXPLICIT_DENY"
    assert scope(p).status_code == 403
    path = f"/projects/{p['p1']}/resources/{p['r1']}/grants/{deny['id']}"
    assert p["call"]("admin", "DELETE", path).status_code == 204
    assert scope(p).status_code == 200
    p["grant"]("east", "query", expires_at=now() - 1)
    assert scope(p).status_code == 403


def test_environment_revision_pause_and_rollback(platform):
    p = platform
    path = f"/projects/{p['p1']}/environment"
    original = p["call"]("admin", "GET", path).json()
    fp = scope(p).json()["fingerprint"]
    body = {
        "expected_revision": original["revision"],
        "status": "paused",
        "config": original["config"],
        "reason": "维护",
    }
    assert p["call"]("east", "PUT", path, json=body).status_code == 403
    assert p["call"]("admin", "PUT", path, json=body).json()["revision"] == 2
    assert scope(p).status_code == 403
    assert (
        p["call"]("east", "GET", f"/projects/{p['p1']}/workspace").json()["sources"]
        == []
    )
    assert p["call"]("admin", "PUT", path, json=body).status_code == 409
    body.update(expected_revision=2, status="active")
    assert p["call"]("admin", "PUT", path, json=body).status_code == 200
    assert scope(p).json()["fingerprint"] == fp
    with p["factory"]() as db:
        revisions = db.scalars(
            select(EnvironmentRevision).order_by(EnvironmentRevision.revision)
        ).all()
        assert (
            len([rev for rev in revisions if rev.environment_id == original["id"]]) == 3
        )
        assert revisions[0].config == original["config"]


def test_membership_revocation_and_user_disabled(platform):
    p = platform
    path = f"/projects/{p['p1']}/members/{p['users']['east'].id}"
    assert p["call"]("east", "PUT", path, json={"role": "admin"}).status_code == 403
    assert (
        p["call"](
            "admin", "PUT", path, json={"role": "analyst", "status": "revoked"}
        ).status_code
        == 200
    )
    assert scope(p).status_code == 404
    assert p["call"]("east", "GET", "/projects").json()["items"] == []
    with p["factory"].begin() as db:
        db.get(User, p["users"]["national"].id).status = "disabled"
    assert p["call"]("national", "GET", "/projects").status_code == 401


def test_strict_inputs_cross_project_mutations_and_audit(platform):
    p = platform
    path = f"/projects/{p['p1']}/resources"
    response = p["call"](
        "admin",
        "POST",
        path,
        json={
            "name": "bad",
            "kind": "dataset",
            "source_version": "v1",
            "connector_ref": "postgres://user:password@host",
            "tenant_id": p["users"]["outsider"].tenant_id,
        },
    )
    assert response.status_code == 422 and "password" not in response.text
    assert (
        p["call"]("east", "POST", "/projects", json={"name": "unapproved"}).status_code
        == 403
    )
    assert (
        p["call"](
            "admin", "PUT", f"{path}/{p['r2']}/status", json={"status": "disabled"}
        ).status_code
        == 404
    )
    assert (
        p["call"](
            "admin",
            "PUT",
            f"/projects/{p['p1']}/members/{p['users']['outsider'].id}",
            json={"role": "analyst"},
        ).status_code
        == 404
    )
    assert scope(p, ids=[str(uuid4())]).status_code == 404
    assert p["call"]("admin", "GET", f"/projects/{p['p1']}/audit").status_code == 403
    events = p["call"]("auditor", "GET", f"/projects/{p['p1']}/audit").json()["items"]
    assert any(not event["allowed"] for event in events)
    assert all("constraints" not in event for event in events)
    with p["factory"]() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(
                    AuditEvent.actor_id == p["users"]["east"].id,
                    AuditEvent.allowed.is_(False),
                )
            )
            > 0
        )


def test_database_ownership_constraints(platform):
    p = platform
    with p["factory"]() as db:
        env = db.scalar(select(Environment).where(Environment.project_id == p["p1"]))
        db.add(
            Resource(
                tenant_id=p["users"]["outsider"].tenant_id,
                project_id=p["p2"],
                environment_id=env.id,
                name="illegal",
                kind="dataset",
                source_version="v1",
                connector_ref="test",
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
    with p["factory"]() as db:
        db.add(
            Membership(
                tenant_id=p["users"]["east"].tenant_id,
                project_id=p["p1"],
                user_id=p["users"]["outsider"].id,
                role="member",
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()


def test_failure_closed_and_transactional_audit(platform):
    p = platform
    with p["engine"].begin() as connection:
        if connection.dialect.name == "sqlite":
            connection.execute(
                text(
                    "CREATE TRIGGER reject_audit BEFORE INSERT ON audit_events BEGIN SELECT RAISE(ABORT, 'unavailable'); END"
                )
            )
        else:
            connection.execute(
                text(
                    "CREATE FUNCTION reject_audit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'unavailable'; END $$"
                )
            )
            connection.execute(
                text(
                    "CREATE TRIGGER reject_audit BEFORE INSERT ON audit_events FOR EACH ROW EXECUTE FUNCTION reject_audit()"
                )
            )
    response = p["call"]("admin", "POST", "/projects", json={"name": "must rollback"})
    assert response.status_code == 503
    with p["factory"]() as db:
        from data_agent.models import Project

        assert db.scalar(select(Project).where(Project.name == "must rollback")) is None


def test_export_requires_current_data_permission(platform):
    p = platform
    export = decision(p, "national", "export").json()
    assert export["allowed"] and export["constraints"]["columns"] == [
        "amount",
        "region",
    ]
    p["grant"]("national", "query", effect="deny")
    assert decision(p, "national", "export").json()["reason"] == "DATA_ACCESS_REQUIRED"


def test_config_history_grants_and_pagination(platform):
    p = platform
    prefix = f"/projects/{p['p1']}"
    history = p["call"]("admin", "GET", prefix + "/environment/revisions").json()[
        "items"
    ]
    assert history[0]["revision"] == 1
    page = p["call"](
        "admin", "GET", prefix + f"/resources/{p['r1']}/grants?limit=1"
    ).json()
    assert len(page["items"]) == 1 and page["next_cursor"]
    next_page = p["call"](
        "admin",
        "GET",
        prefix + f"/resources/{p['r1']}/grants?limit=1&after={page['next_cursor']}",
    ).json()
    assert page["items"][0]["id"] != next_page["items"][0]["id"]
    assert (
        p["call"]("east", "GET", prefix + f"/resources/{p['r1']}/grants").status_code
        == 403
    )
    workspace = p["call"]("auditor", "GET", prefix + "/workspace").json()
    assert workspace["actions"] == ["audit.read"]


def test_schema_migrations_round_trip_and_no_drift(tmp_path, monkeypatch):
    from pathlib import Path

    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from data_agent.db import make_engine
    from data_agent.models import Base

    monkeypatch.delenv("DATA_AGENT_DATABASE_URL", raising=False)
    engine = make_engine(f"sqlite:///{tmp_path / 'migrations.db'}")
    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
        assert (
            compare_metadata(MigrationContext.configure(connection), Base.metadata)
            == []
        )
        command.downgrade(config, "base")
        command.upgrade(config, "head")
        assert (
            compare_metadata(MigrationContext.configure(connection), Base.metadata)
            == []
        )
    engine.dispose()


def test_resource_version_rotation_and_disabled_state(platform):
    p = platform
    path = f"/projects/{p['p1']}/resources/{p['r1']}"
    body = {
        "name": "销售月报",
        "kind": "dataset",
        "source_version": "v1",
        "expected_source_version": "v1",
        "connector_ref": "connectors/sales",
        "secret_ref": "secrets/rotated",
    }
    fp = scope(p).json()["fingerprint"]
    assert p["call"]("admin", "PUT", path, json=body).status_code == 200
    assert scope(p).json()["fingerprint"] == fp
    body["source_version"] = "v2"
    assert p["call"]("admin", "PUT", path, json=body).status_code == 200
    assert scope(p).json()["fingerprint"] != fp
    assert p["call"]("admin", "PUT", path, json=body).status_code == 409
    assert (
        p["call"](
            "admin", "PUT", path + "/status", json={"status": "disabled"}
        ).status_code
        == 200
    )
    assert scope(p).status_code == 404


def test_cli_provisioning_and_token_storage(platform, monkeypatch, capsys):
    import json
    import sys

    from data_agent.cli import main

    p = platform
    monkeypatch.setattr("data_agent.cli.make_engine", lambda _: p["engine"])
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "data-agent",
            "bootstrap",
            "--tenant",
            "新租户",
            "--subject",
            "idp-subject",
            "--name",
            "Owner",
        ],
    )
    main()
    identity = json.loads(capsys.readouterr().out)
    monkeypatch.setattr(
        sys, "argv", ["data-agent", "issue-session", "--user-id", identity["user_id"]]
    )
    main()
    token = json.loads(capsys.readouterr().out)["token"]
    with p["factory"]() as db:
        principal = authenticate(db, token)
        assert (
            principal.user_id == identity["user_id"]
            and principal.tenant_role == "admin"
        )
        assert (
            db.scalar(
                select(AuthSession).where(AuthSession.user_id == principal.user_id)
            ).token_digest
            != token
        )
    monkeypatch.setattr(
        sys, "argv", ["data-agent", "revoke-sessions", "--user-id", identity["user_id"]]
    )
    main()
    capsys.readouterr()
    with p["factory"]() as db:
        with pytest.raises(DomainError):
            authenticate(db, token)


def test_resource_editor_reads_only_authorized_reference_metadata(platform):
    p = platform
    path = f"/projects/{p['p1']}/resources/{p['r1']}"
    result = p["call"]("admin", "GET", path)
    assert result.status_code == 200
    assert result.json()["connector_ref"] == "connectors/sales"
    assert result.json()["secret_ref"] == "secrets/sales"
    assert p["call"]("east", "GET", path).status_code == 403
    assert p["call"]("outsider", "GET", path).status_code == 404
