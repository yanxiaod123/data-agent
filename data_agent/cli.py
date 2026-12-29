"""Trusted local provisioning. No public user or token creation endpoint."""

import argparse
import json

from sqlalchemy import update

from data_agent.db import database_url, make_engine, sessions
from data_agent.identity.auth import issue_session
from data_agent.models import AuditEvent, AuthSession, Tenant, User


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    bootstrap = commands.add_parser(
        "bootstrap", help="Create a tenant and its first administrator"
    )
    bootstrap.add_argument("--tenant", required=True)
    bootstrap.add_argument("--subject", required=True)
    bootstrap.add_argument("--name", required=True)
    user = commands.add_parser(
        "create-user", help="Provision an identity from a trusted identity provider"
    )
    user.add_argument("--tenant-id", required=True)
    user.add_argument("--subject", required=True)
    user.add_argument("--name", required=True)
    token = commands.add_parser(
        "issue-session", help="Issue a bearer token, printed only once"
    )
    token.add_argument("--user-id", required=True)
    token.add_argument("--ttl", type=int, default=3600)
    revoke = commands.add_parser("revoke-sessions")
    revoke.add_argument("--user-id", required=True)
    password = commands.add_parser(
        "set-password",
        help="Provision/reset a local login; password is prompted securely",
    )
    password.add_argument("--user-id", required=True)
    password.add_argument("--username", required=True)
    worker = commands.add_parser("worker", help="Run the M2 durable mock executor")
    worker.add_argument(
        "--fixtures", help="Trusted JSON mapping resource UUIDs to test rows"
    )
    worker.add_argument("--once", action="store_true")
    worker.add_argument("--worker-id", default="mock-worker")
    args = parser.parse_args()
    if args.command == "worker":
        import time
        from pathlib import Path

        from data_agent.runs.worker import MockWorker

        fixtures = json.loads(Path(args.fixtures).read_text()) if args.fixtures else {}
        if not isinstance(fixtures, dict) or any(
            not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows)
            for rows in fixtures.values()
        ):
            parser.error("Fixtures must map source IDs to lists of JSON objects")
        executor = MockWorker(
            sessions(make_engine(database_url())), fixtures, args.worker_id
        )
        try:
            while True:
                result = executor.tick()
                if args.once:
                    print(json.dumps(result))
                    return
                if result is None:
                    time.sleep(1)
        except KeyboardInterrupt:
            return

    with sessions(make_engine(database_url())).begin() as db:
        if args.command == "bootstrap":
            tenant = Tenant(name=args.tenant)
            db.add(tenant)
            db.flush()
            person = User(
                tenant_id=tenant.id,
                external_subject=args.subject,
                display_name=args.name,
                tenant_role="admin",
            )
            db.add(person)
            db.flush()
            output = {"tenant_id": tenant.id, "user_id": person.id}
        elif args.command == "create-user":
            tenant = db.get(Tenant, args.tenant_id)
            if tenant is None or tenant.status != "active":
                parser.error("Active tenant not found")
            person = User(
                tenant_id=tenant.id,
                external_subject=args.subject,
                display_name=args.name,
            )
            db.add(person)
            db.flush()
            output = {"user_id": person.id}
        else:
            person = db.get(User, args.user_id)
            tenant = db.get(Tenant, person.tenant_id) if person else None
            if person is None or person.status != "active" or tenant.status != "active":
                parser.error("Active identity not found")
            if args.command == "set-password":
                from getpass import getpass

                from data_agent.identity.passwords import set_password

                secret = getpass("New password (12–128 characters): ")
                if secret != getpass("Confirm password: "):
                    parser.error("Passwords do not match")
                set_password(db, person, args.username, secret)
                output = {
                    "user_id": person.id,
                    "username": args.username,
                    "password_set": True,
                }
            elif args.command == "issue-session":
                if not 1 <= args.ttl <= 86400:
                    parser.error("TTL must be between 1 and 86400 seconds")
                output = {"token": issue_session(db, person, args.ttl)}
            else:
                db.execute(
                    update(AuthSession)
                    .where(AuthSession.user_id == person.id)
                    .values(revoked=True)
                )
                output = {"revoked": True}
        db.add(
            AuditEvent(
                tenant_id=person.tenant_id,
                actor_id=person.id,
                action="provision." + args.command,
                target_id=person.id,
                allowed=True,
                reason="TRUSTED_PROVISIONING",
            )
        )
    print(json.dumps(output))
