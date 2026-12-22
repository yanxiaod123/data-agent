import os
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import event, text

from data_agent.api import create_app
from data_agent.db import make_engine, sessions
from data_agent.identity.auth import issue_session
from data_agent.models import Tenant, User


@pytest.fixture
def platform(tmp_path):
    postgres_url = os.environ.get("DATA_AGENT_TEST_DATABASE_URL")
    admin_engine = None
    schema = "test_" + uuid4().hex
    if postgres_url:
        admin_engine = make_engine(postgres_url)
        with admin_engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        engine = make_engine(postgres_url)

        @event.listens_for(engine, "connect")
        def set_schema(connection, _):
            previous = connection.autocommit
            connection.autocommit = True
            with connection.cursor() as cursor:
                cursor.execute(f'SET search_path TO "{schema}"')
            connection.autocommit = previous
    else:
        engine = make_engine(f"sqlite:///{tmp_path / 'platform.db'}")
    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    factory = sessions(engine)
    users, tokens = {}, {}
    with factory.begin() as db:
        t1, t2 = Tenant(name="T1"), Tenant(name="T2")
        db.add_all([t1, t2])
        db.flush()
        for name, tenant, role in [
            ("admin", t1, "admin"),
            ("east", t1, "member"),
            ("national", t1, "member"),
            ("auditor", t1, "member"),
            ("outsider", t2, "admin"),
        ]:
            user = User(
                tenant_id=tenant.id,
                external_subject=name,
                display_name=name,
                tenant_role=role,
            )
            db.add(user)
            db.flush()
            users[name] = user
            tokens[name] = issue_session(db, user)
    app = create_app(engine)
    with TestClient(app) as client:

        def headers(name):
            return {"Authorization": "Bearer " + tokens[name]}

        def call(name, method, path, **kwargs):
            return client.request(method, "/v1" + path, headers=headers(name), **kwargs)

        p1 = call("admin", "POST", "/projects", json={"name": "经营分析"}).json()["id"]
        p2 = call("outsider", "POST", "/projects", json={"name": "经营分析"}).json()[
            "id"
        ]
        for name, role in [
            ("east", "analyst"),
            ("national", "analyst"),
            ("auditor", "auditor"),
        ]:
            assert (
                call(
                    "admin",
                    "PUT",
                    f"/projects/{p1}/members/{users[name].id}",
                    json={"role": role},
                ).status_code
                == 200
            )

        def source(project, owner):
            response = call(
                owner,
                "POST",
                f"/projects/{project}/resources",
                json={
                    "name": "销售月报",
                    "kind": "dataset",
                    "source_version": "v1",
                    "connector_ref": "connectors/sales",
                    "secret_ref": "secrets/sales",
                },
            )
            assert response.status_code == 201, response.text
            resource_id = response.json()["id"]
            assert (
                call(
                    owner,
                    "PUT",
                    f"/projects/{project}/resources/{resource_id}/status",
                    json={"status": "active"},
                ).status_code
                == 200
            )
            return resource_id

        r1, r2 = source(p1, "admin"), source(p2, "outsider")

        def grant(
            name, action, constraints=None, effect="allow", subject_kind="user", **extra
        ):
            body = {
                "subject_kind": subject_kind,
                "subject_id": users[name].id if subject_kind == "user" else name,
                "action": action,
                "effect": effect,
                "constraints": constraints or {},
                **extra,
            }
            response = call(
                "admin", "PUT", f"/projects/{p1}/resources/{r1}/grants", json=body
            )
            assert response.status_code == 200, response.text
            return response.json()

        for name in ["east", "national"]:
            grant(name, "discover")
            grant(
                name,
                "query",
                {
                    "rows": [{"field": "region", "values": ["华东"]}]
                    if name == "east"
                    else [],
                    "columns": ["region", "amount"],
                },
            )
        grant("national", "export")
        yield dict(
            engine=engine,
            factory=factory,
            app=app,
            client=client,
            call=call,
            users=users,
            tokens=tokens,
            headers=headers,
            p1=p1,
            p2=p2,
            r1=r1,
            r2=r2,
            grant=grant,
        )
    engine.dispose()
    if admin_engine is not None:
        with admin_engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin_engine.dispose()
