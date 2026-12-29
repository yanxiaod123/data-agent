"""Disposable full-stack fixture. Never touches the developer database."""

import json
import secrets
import tempfile
import threading
from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config

from data_agent.api import create_app
from data_agent.db import make_engine, sessions
from data_agent.environments.service import (
    create_project,
    create_resource,
    put_grant,
    put_member,
    set_resource_status,
)
from data_agent.identity.auth import Principal, issue_session
from data_agent.identity.passwords import set_password
from data_agent.models import Tenant, User
from data_agent.runs.service import publish_agent
from data_agent.runs.worker import MockWorker
from data_agent.schemas import (
    AgentPublish,
    GrantPut,
    MemberPut,
    ProjectCreate,
    ResourceCreate,
    ResourceStatus,
)


def main():
    root = Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory(prefix="data-agent-web-e2e-") as tmp:
        engine = make_engine(f"sqlite:///{tmp}/db.sqlite")
        cfg = Config(str(root / "alembic.ini"))
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "head")
        factory = sessions(engine)
        with factory.begin() as db:
            tenant = Tenant(name="前端联调企业")
            db.add(tenant)
            db.flush()
            users = {}
            for name in ["admin", "analyst", "auditor"]:
                u = User(
                    tenant_id=tenant.id,
                    external_subject=name,
                    display_name=name,
                    tenant_role="admin" if name == "admin" else "member",
                )
                db.add(u)
                db.flush()
                users[name] = u
            admin = Principal(tenant.id, users["admin"].id, "admin")
            project = create_project(db, admin, ProjectCreate(name="经营分析"))
            pid = project["id"]
            for name, role in [("analyst", "analyst"), ("auditor", "auditor")]:
                put_member(db, admin, pid, users[name].id, MemberPut(role=role))
            resource = create_resource(
                db,
                admin,
                pid,
                ResourceCreate(
                    name="销售月报",
                    kind="dataset",
                    source_version="v1",
                    connector_ref="fixtures/sales",
                ),
            )
            rid = resource["id"]
            set_resource_status(db, admin, pid, rid, ResourceStatus(status="active"))
            for action in ["discover", "query"]:
                put_grant(
                    db,
                    admin,
                    pid,
                    rid,
                    GrantPut(
                        subject_kind="user",
                        subject_id=users["analyst"].id,
                        action=action,
                        effect="allow",
                        constraints={
                            "rows": [{"field": "region", "values": ["华东"]}],
                            "columns": ["region", "amount"],
                        },
                    ),
                )
            other = create_project(db, admin, ProjectCreate(name="产品运营"))
            put_member(
                db, admin, other["id"], users["analyst"].id, MemberPut(role="analyst")
            )
            agent = publish_agent(db, admin, pid, AgentPublish())
            accounts = {}
            for name, user in users.items():
                password = secrets.token_urlsafe(18)
                set_password(db, user, "e2e." + name, password)
                accounts[name] = {"username": "e2e." + name, "password": password}
            fixture = {
                "accounts": accounts,
                "project_id": pid,
                "other_project_id": other["id"],
                "resource_id": rid,
                "agent_id": agent["id"],
                "user_id": users["analyst"].id,
                "tokens": {
                    name: issue_session(db, u, 3600) for name, u in users.items()
                },
            }
            fixture["tokens"]["control"] = issue_session(db, users["admin"], 3600)
        output = root / "frontend/test-results/session.json"
        output.parent.mkdir(exist_ok=True)
        output.write_text(json.dumps(fixture))
        output.chmod(0o600)
        worker = MockWorker(
            factory,
            {
                rid: [
                    {"region": "华东", "amount": 80, "private": "hidden"},
                    {"region": "华北", "amount": 123456, "private": "other-region"},
                ]
            },
        )
        stop = threading.Event()

        def execute():
            while not stop.wait(2):
                worker.tick()

        thread = threading.Thread(target=execute, daemon=True)
        thread.start()
        try:
            uvicorn.run(
                create_app(engine), host="127.0.0.1", port=18000, log_level="error"
            )
        finally:
            stop.set()
            thread.join(timeout=5)
            output.unlink(missing_ok=True)
            engine.dispose()


if __name__ == "__main__":
    main()
