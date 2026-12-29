"""Persistent local M1/M2 experience environment, isolated from developer data."""

import argparse
import json
import os
import secrets
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import select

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
from data_agent.models import AuditEvent, LocalAccount, Tenant, User
from data_agent.runs.service import publish_agent
from data_agent.schemas import (
    AgentPublish,
    GrantPut,
    MemberPut,
    ProjectCreate,
    ResourceCreate,
    ResourceStatus,
)

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / "data/demo"
DB_URL = f"sqlite:///{DIRECTORY / 'platform.sqlite'}"
ROLES = {
    "east": "华东分析师",
    "national": "全国分析师",
    "admin": "配置管理员",
    "auditor": "审计员",
}


def write_private(path, content):
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".demo-")
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(content)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def save_json(path, content):
    write_private(path, json.dumps(content, ensure_ascii=False, indent=2))


def migrate():
    DIRECTORY.mkdir(mode=0o700, parents=True, exist_ok=True)
    engine = make_engine(DB_URL)
    cfg = Config(str(ROOT / "alembic.ini"))
    with engine.begin() as connection:
        cfg.attributes["connection"] = connection
        command.upgrade(cfg, "head")
    return engine


def prepare():
    engine = migrate()
    if (DIRECTORY / "manifest.json").exists():
        print("Existing demo retained, including conversations and permissions.")
        engine.dispose()
        renew()
        return
    with sessions(engine).begin() as db:
        tenant = Tenant(name="DataAgent 本地体验企业")
        db.add(tenant)
        db.flush()
        users = {}
        for role, name in ROLES.items():
            user = User(
                tenant_id=tenant.id,
                external_subject="demo-" + role,
                display_name=name,
                tenant_role="admin" if role == "admin" else "member",
            )
            db.add(user)
            db.flush()
            users[role] = user
        admin = Principal(tenant.id, users["admin"].id, "admin")
        project = create_project(db, admin, ProjectCreate(name="经营分析体验"))
        pid = project["id"]
        for role in ["east", "national", "auditor"]:
            put_member(
                db,
                admin,
                pid,
                users[role].id,
                MemberPut(role="auditor" if role == "auditor" else "analyst"),
            )
        empty = create_project(db, admin, ProjectCreate(name="产品运营（空项目）"))
        for role in ["east", "national", "auditor"]:
            put_member(
                db,
                admin,
                empty["id"],
                users[role].id,
                MemberPut(role="auditor" if role == "auditor" else "analyst"),
            )
        resource = create_resource(
            db,
            admin,
            pid,
            ResourceCreate(
                name="销售月报 · 演示数据",
                kind="dataset",
                source_version="demo-sales-v1",
                connector_ref="fixtures/demo-sales",
            ),
        )
        rid = resource["id"]
        set_resource_status(db, admin, pid, rid, ResourceStatus(status="active"))
        columns = ["region", "month", "channel", "net_sales", "owner", "currency"]
        for role in ["east", "national"]:
            for action in ["discover", "query"]:
                constraints = (
                    {}
                    if action == "discover"
                    else {
                        "rows": [{"field": "region", "values": ["华东"]}]
                        if role == "east"
                        else [],
                        "columns": columns,
                        "masked_columns": ["owner"] if role == "east" else [],
                    }
                )
                put_grant(
                    db,
                    admin,
                    pid,
                    rid,
                    GrantPut(
                        subject_kind="user",
                        subject_id=users[role].id,
                        action=action,
                        effect="allow",
                        constraints=constraints,
                    ),
                )
        version = publish_agent(
            db, admin, pid, AgentPublish(name="体验分析助手", version="v1")
        )
        db.add(
            AuditEvent(
                tenant_id=tenant.id,
                actor_id=admin.user_id,
                action="demo.prepare",
                project_id=pid,
                target_id=pid,
                allowed=True,
                reason="LOCAL_DEMO",
            )
        )
        manifest = {
            "tenant_id": tenant.id,
            "project_id": pid,
            "empty_project_id": empty["id"],
            "resource_id": rid,
            "agent_version_id": version["id"],
            "users": {role: user.id for role, user in users.items()},
        }
    fixture_rows = []
    for region, amounts in [("华东", [60, 40, 45, 35]), ("华北", [40, 20, 70, 50])]:
        for i, value in enumerate(amounts):
            fixture_rows.append(
                {
                    "region": region,
                    "month": "2026-03" if i < 2 else "2026-04",
                    "channel": "直营" if i % 2 == 0 else "经销",
                    "net_sales": value,
                    "owner": region + "业务组",
                    "currency": "万元 / 人民币",
                    "internal_note": "内部测试字段，不应出现在任一业务账号结果中",
                }
            )
    save_json(DIRECTORY / "fixtures.json", {rid: fixture_rows})
    save_json(DIRECTORY / "manifest.json", manifest)
    engine.dispose()
    renew()
    print("Demo project, resource, accounts and 8 fixture rows prepared.")


def renew():
    manifest = json.loads((DIRECTORY / "manifest.json").read_text())
    engine = migrate()
    login_path = DIRECTORY / "logins.json"
    logins = json.loads(login_path.read_text()) if login_path.exists() else {}
    with sessions(engine).begin() as db:
        tokens = {}
        for role, user_id in manifest["users"].items():
            user = db.get(User, user_id)
            if user is None or user.status != "active":
                raise RuntimeError(
                    "Demo identity unavailable. Existing data was not modified."
                )
            account = db.scalar(
                select(LocalAccount).where(LocalAccount.user_id == user.id)
            )
            if account is None:
                password = secrets.token_urlsafe(24)
                account = set_password(db, user, "demo." + role, password)
                logins[role] = {"username": account.username, "password": password}
            elif role not in logins or logins[role]["username"] != account.username:
                # Existing passwords cannot be recovered. Never reset them during prepare.
                logins[role] = {"username": account.username}
            tokens[role] = issue_session(db, user, 86400)
            db.add(
                AuditEvent(
                    tenant_id=user.tenant_id,
                    actor_id=user.id,
                    action="demo.issue-session",
                    target_id=user.id,
                    allowed=True,
                    reason="LOCAL_DEMO",
                )
            )
    save_json(login_path, logins)
    expiry = (
        datetime.fromtimestamp(time.time() + 86400, timezone.utc)
        .astimezone()
        .isoformat(timespec="seconds")
    )
    save_json(DIRECTORY / "sessions.json", {"expires_at": expiry, "tokens": tokens})
    text = [
        "# 本地体验账号",
        "",
        "使用下方账号与初始密码登录。初始密码仅保存在本机忽略目录中。",
        "",
        f"入口 http://127.0.0.1:5173/projects/{manifest['project_id']}/analysis",
        "",
        "刷新会恢复登录。切换账号请退出后重新登录，或使用不同浏览器/独立浏览器配置；同源标签页共享登录 Cookie。",
        "",
        "登录会话有效 1 小时。退出或过期后用账号密码重新登录，无须续签。修改密码后下方初始密码不再有效。",
        "",
    ]
    for role, name in ROLES.items():
        route = (
            "settings/resources"
            if role == "admin"
            else "audit"
            if role == "auditor"
            else "analysis"
        )
        text += [
            f"## {name}",
            "",
            f"用户 ID `{manifest['users'][role]}`",
            f"入口 http://127.0.0.1:5173/projects/{manifest['project_id']}/{route}",
            "",
            f"登录账号 `{logins[role]['username']}`",
            "",
            "初始密码（已自行修改时请使用新密码）",
            "",
            "```text",
            logins[role].get(
                "password",
                "已存在本地账号；密码不可恢复，请使用原密码或通过受信任 CLI 重置。",
            ),
            "```",
            "",
        ]
    text += [
        "## 调试会话",
        "",
        f"API 验证脚本使用 sessions.json 中的 Bearer 凭据，有效至 {expiry}。renew 只续签调试会话，不覆盖账号密码。",
        "",
        "## 授权管理参考",
        "",
        f"销售数据源 ID `{manifest['resource_id']}`",
        "",
        "修改华东账号 query 授权可验证撤权后隐藏旧内容。不要删除 discover 授权来模拟 query 动作拒绝。",
        "",
        "恢复华东 query 约束时使用下列 JSON，masked_columns 保留负责人脱敏。",
        "",
        "```json",
        json.dumps(
            {
                "rows": [{"field": "region", "op": "in", "values": ["华东"]}],
                "columns": [
                    "region",
                    "month",
                    "channel",
                    "net_sales",
                    "owner",
                    "currency",
                ],
                "masked_columns": ["owner"],
            },
            ensure_ascii=False,
            indent=2,
        ),
        "```",
        "",
    ]
    write_private(DIRECTORY / "accounts.md", "\n".join(text))
    engine.dispose()
    print(
        "Login details saved to data/demo/accounts.md. Existing passwords retained. Secrets were not printed."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["prepare", "renew", "api", "worker"])
    args = parser.parse_args()
    if args.command == "prepare":
        prepare()
    elif args.command == "renew":
        renew()
    else:
        if not (DIRECTORY / "manifest.json").exists():
            parser.error("Run prepare first")
        if args.command == "api":
            import uvicorn

            from data_agent.api import create_app

            uvicorn.run(create_app(make_engine(DB_URL)), host="127.0.0.1", port=8000)
        else:
            from data_agent.runs.worker import MockWorker

            worker = MockWorker(
                sessions(make_engine(DB_URL)),
                json.loads((DIRECTORY / "fixtures.json").read_text()),
                "experience-worker",
                execution_delay=4,
            )
            print(
                "Demo worker ready. Each attempt waits 4 seconds after claim.",
                flush=True,
            )
            try:
                while True:
                    worker.tick()
                    time.sleep(1)
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
