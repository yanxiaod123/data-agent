from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from data_agent.errors import DomainError
from data_agent.models import (
    Message,
    Reservation,
    Run,
    RunAttempt,
    RunEvent,
    identifier,
    now,
)
from data_agent.runs import service as s
from data_agent.runs.state import ACTIVE, TERMINAL, TRANSITIONS, transition
from data_agent.runs.worker import MockWorker, transaction


@pytest.fixture
def ready(platform):
    p = platform
    response = p["call"]("admin", "POST", f"/projects/{p['p1']}/agents", json={})
    assert response.status_code == 201, response.text
    p["version"] = response.json()["id"]

    def create(name="east"):
        response = p["call"](
            name,
            "POST",
            f"/projects/{p['p1']}/conversations",
            json={"agent_version_id": p["version"], "source_ids": [p["r1"]]},
        )
        assert response.status_code == 201, response.text
        return response.json()["id"]

    def submit(c, message="分析", key="once", name="east"):
        return p["client"].post(
            f"/v1/conversations/{c}/runs",
            json={"message": message},
            headers={**p["headers"](name), "Idempotency-Key": key},
        )

    p.update(
        create=create,
        submit=submit,
        worker=MockWorker(
            p["factory"],
            {
                p["r1"]: [
                    {"region": "华东", "amount": 80, "private": "secret"},
                    {"region": "华北", "amount": 123456, "private": "north-marker"},
                ]
            },
        ),
    )
    return p


def test_full_lifecycle_followup_and_workspace(ready):
    p = ready
    assert (
        p["call"]("east", "GET", f"/projects/{p['p1']}/workspace").json()[
            "agent_versions"
        ][0]["id"]
        == p["version"]
    )
    c = p["create"]()
    r = p["submit"](c).json()["run_id"]
    assert p["call"]("east", "GET", f"/runs/{r}").json()["status"] == "queued"
    p["worker"].tick()
    result = p["call"]("east", "GET", f"/runs/{r}").json()
    assert result["status"] == "succeeded"
    assert result["result"]["sources"][0]["rows"] == [{"region": "华东", "amount": 80}]
    r2 = p["submit"](c, "继续", "two").json()["run_id"]
    p["worker"].tick()
    assert r != r2
    history = p["call"]("east", "GET", f"/conversations/{c}").json()
    assert [m["content"] for m in history["messages"] if m["role"] == "user"] == [
        "分析",
        "继续",
    ]
    with p["factory"]() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(Reservation)
                .where(Reservation.state == "held")
            )
            == 0
        )
        assert db.scalar(select(func.count()).select_from(Message)) == 4


def test_parallel_idempotency_and_single_writer(ready):
    p = ready
    c = p["create"]()
    with ThreadPoolExecutor(max_workers=6) as pool:
        replies = list(pool.map(lambda _: p["submit"](c), range(10)))
    assert {r.status_code for r in replies} == {202}
    assert len({r.json()["run_id"] for r in replies}) == 1
    assert p["submit"](c, "不同输入").json()["error"]["code"] == "KEY_REUSED"
    assert p["submit"](c, key="new").json()["error"]["code"] == "RUN_ACTIVE"
    with p["factory"]() as db:
        assert db.scalar(select(func.count()).select_from(Run)) == 1
        assert db.scalar(select(func.count()).select_from(Reservation)) == 2


def test_isolation_at_all_routes_and_selection(ready):
    p = ready
    c = p["create"]()
    r = p["submit"](c).json()["run_id"]
    for who in ["national", "outsider", "admin"]:
        for method, path in [
            ("GET", f"/conversations/{c}"),
            ("GET", f"/runs/{r}"),
            ("POST", f"/runs/{r}/cancel"),
            ("GET", f"/runs/{r}/events?follow=false"),
            ("DELETE", f"/conversations/{c}"),
        ]:
            assert p["call"](who, method, path).status_code == 404
        assert p["submit"](c, name=who).status_code == 404
    bad = p["call"](
        "east",
        "POST",
        f"/projects/{p['p1']}/conversations",
        json={"agent_version_id": p["version"], "source_ids": [p["r1"], p["r2"]]},
    )
    assert bad.status_code == 404
    assert (
        p["call"]("national", "GET", f"/projects/{p['p1']}/conversations").json()[
            "items"
        ]
        == []
    )


def test_sse_replay_and_cursor(ready):
    p = ready
    c = p["create"]()
    r = p["submit"](c).json()["run_id"]
    response = p["call"]("east", "GET", f"/runs/{r}/events?follow=false")
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "id: 1" in response.text and "run.queued" in response.text
    assert p["call"]("east", "GET", f"/runs/{r}").json()["status"] == "queued"
    p["worker"].tick()
    response = p["client"].get(
        f"/v1/runs/{r}/events?follow=false",
        headers={**p["headers"]("east"), "Last-Event-ID": "1"},
    )
    assert "id: 1\n" not in response.text and "run.succeeded" in response.text
    assert "华北" not in response.text and "分析" not in response.text
    assert (
        p["client"]
        .get(
            f"/v1/runs/{r}/events?follow=false",
            headers={**p["headers"]("east"), "Last-Event-ID": "-1"},
        )
        .status_code
        == 422
    )
    with p["factory"].begin() as db:
        run = db.get(Run, r)
        run.event_floor = 2
    assert p["call"]("east", "GET", f"/runs/{r}/events?follow=false").status_code == 410


def test_cancel_queued_running_and_terminal_race(ready):
    p = ready
    c = p["create"]()
    r = p["submit"](c).json()["run_id"]
    assert (
        p["call"]("east", "POST", f"/runs/{r}/cancel").json()["status"] == "cancelled"
    )
    assert p["worker"].tick() is None
    r2 = p["submit"](c, key="two").json()["run_id"]
    with transaction(p["factory"]) as db:
        lease = s.claim(db, "worker")
    assert (
        p["call"]("east", "POST", f"/runs/{r2}/cancel").json()["status"] == "cancelling"
    )
    with transaction(p["factory"]) as db:
        with pytest.raises(DomainError, match="LEASE_LOST"):
            s.complete(db, r2, lease["epoch"], {"text": "late"})
    p["worker"].tick()
    assert (
        p["call"]("east", "POST", f"/runs/{r2}/cancel").json()["status"] == "cancelled"
    )
    r3 = p["submit"](c, key="three").json()["run_id"]
    p["worker"].tick()
    assert (
        p["call"]("east", "POST", f"/runs/{r3}/cancel").json()["status"] == "succeeded"
    )
    assert len(p["call"]("east", "GET", f"/conversations/{c}").json()["messages"]) == 2


def test_lease_recovery_and_stale_worker(ready):
    p = ready
    r = p["submit"](p["create"]()).json()["run_id"]
    with transaction(p["factory"]) as db:
        lease = s.claim(db, "old")
        assert s.renew(db, r, lease["epoch"])
    with p["factory"].begin() as db:
        db.get(Run, r).lease_until = now() - 1
    with transaction(p["factory"]) as db:
        s.sweep(db)
        new = s.claim(db, "new")
    assert new["epoch"] > lease["epoch"]
    with transaction(p["factory"]) as db:
        with pytest.raises(DomainError, match="LEASE_LOST"):
            s.complete(db, r, lease["epoch"], {"text": "stale"})
    with transaction(p["factory"]) as db:
        assert s.complete(db, r, new["epoch"], {"text": "recovered"})
    with p["factory"]() as db:
        seq = db.scalars(
            select(RunEvent.seq).where(RunEvent.run_id == r).order_by(RunEvent.seq)
        ).all()
        assert seq == list(range(1, len(seq) + 1))
        assert db.scalar(select(func.count()).select_from(RunAttempt)) == 2


def test_revocation_hides_history_and_blocks_worker(ready):
    p = ready
    c = p["create"]()
    r = p["submit"](c).json()["run_id"]
    p["grant"]("east", "query", effect="deny")
    assert p["call"]("east", "GET", f"/runs/{r}").status_code == 403
    assert p["call"]("east", "GET", f"/runs/{r}/events?follow=false").status_code == 403
    assert p["call"]("east", "GET", f"/projects/{p['p1']}/conversations").json()[
        "items"
    ] == [{"id": c, "status": "restricted"}]
    p["worker"].tick()
    with p["factory"]() as db:
        assert db.get(Run, r).error_code == "ACCESS_REVOKED"
        assert db.scalar(select(func.count()).select_from(Message)) == 0
        assert (
            db.scalar(
                select(func.count())
                .select_from(Reservation)
                .where(Reservation.state == "held")
            )
            == 0
        )


def test_quota_timeout_and_definition_disable(ready):
    p = ready
    cs = [p["create"]() for _ in range(3)]
    runs = [p["submit"](c).json()["run_id"] for c in cs[:2]]
    assert p["submit"](cs[2]).status_code == 429
    with p["factory"].begin() as db:
        db.get(Run, runs[0]).deadline = now() - 1
    with transaction(p["factory"]) as db:
        s.sweep(db)
    assert p["call"]("east", "GET", f"/runs/{runs[0]}").json()["status"] == "expired"
    assert p["submit"](cs[2]).status_code == 202
    assert (
        p["call"](
            "admin",
            "PUT",
            f"/projects/{p['p1']}/agents/{p['version']}",
            json={"enabled": False},
        ).status_code
        == 200
    )
    p["worker"].tick()
    with p["factory"]() as db:
        assert db.get(Run, runs[1]).error_code == "VERSION_DISABLED"


def test_deleted_conversation_is_durable_cleanup_job(ready):
    p = ready
    c = p["create"]()
    r = p["submit"](c).json()["run_id"]
    p["worker"].tick()
    assert p["call"]("east", "DELETE", f"/conversations/{c}").status_code == 202
    assert p["call"]("east", "GET", f"/runs/{r}").status_code == 404
    p["worker"].tick()
    with p["factory"]() as db:
        assert db.get(Run, r).input_text == "" and db.get(Run, r).result is None
        assert db.scalar(select(func.count()).select_from(Message)) == 0


def test_partial_unique_index_and_all_transitions(ready):
    p = ready
    r = p["submit"](p["create"]()).json()["run_id"]
    with p["factory"]() as db:
        original = db.get(Run, r)
        fields = {
            column.name: getattr(original, column.name)
            for column in Run.__table__.columns
        }
        fields.update(id=identifier(), request_key="different", turn=2)
        db.add(Run(**fields))
        with pytest.raises(IntegrityError):
            db.commit()
    for state in ACTIVE | TERMINAL:
        for target in ACTIVE | TERMINAL:
            run = Run(status=state)
            if target in TRANSITIONS.get(state, set()):
                transition(run, target)
                assert run.status == target
            else:
                with pytest.raises(DomainError):
                    transition(run, target)


def test_two_workers_cannot_claim_the_same_run(ready):
    p = ready
    r = p["submit"](p["create"]()).json()["run_id"]

    def claim(worker):
        with transaction(p["factory"]) as db:
            return s.claim(db, worker)

    with ThreadPoolExecutor(max_workers=2) as pool:
        leases = list(pool.map(claim, ["one", "two"]))
    assert sum(lease is not None for lease in leases) == 1
    assert next(lease["run_id"] for lease in leases if lease) == r


def test_recovery_limit_and_revocation_before_publish(ready):
    p = ready
    r = p["submit"](p["create"]()).json()["run_id"]
    for _ in range(3):
        with transaction(p["factory"]) as db:
            lease = s.claim(db, "crashes")
            assert lease
        with p["factory"].begin() as db:
            db.get(Run, r).lease_until = now() - 1
        with transaction(p["factory"]) as db:
            s.sweep(db)
    assert (
        p["call"]("east", "GET", f"/runs/{r}").json()["error_code"] == "LEASE_EXHAUSTED"
    )
    r2 = p["submit"](p["create"]()).json()["run_id"]
    with transaction(p["factory"]) as db:
        lease = s.claim(db, "worker")
    p["grant"]("east", "query", effect="deny")
    with transaction(p["factory"]) as db:
        assert s.complete(db, r2, lease["epoch"], {"text": "must not publish"}) is False
    with p["factory"]() as db:
        assert db.get(Run, r2).result is None
        assert db.scalar(select(func.count()).select_from(Message)) == 0


def test_live_stream_revocation_and_disconnect(ready):
    import socket
    import threading
    import time

    import httpx
    import uvicorn

    p = ready
    r = p["submit"](p["create"]()).json()["run_id"]
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    address = f"http://127.0.0.1:{sock.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(p["app"], log_level="error", lifespan="off"))
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
    thread.start()
    try:
        until = time.monotonic() + 5
        while not server.started and time.monotonic() < until:
            time.sleep(0.01)
        assert server.started
        with httpx.Client(base_url=address, timeout=5) as client:
            with client.stream(
                "GET", f"/v1/runs/{r}/events", headers=p["headers"]("east")
            ) as response:
                lines = response.iter_lines()
                assert next(lines) == "id: 1"
            assert p["call"]("east", "GET", f"/runs/{r}").json()["status"] == "queued"
            with client.stream(
                "GET", f"/v1/runs/{r}/events", headers=p["headers"]("east")
            ) as response:
                lines = response.iter_lines()
                assert next(lines) == "id: 1"
                p["grant"]("east", "query", effect="deny")
                remaining = list(lines)
                assert "event: stream.closed" in remaining
                assert not any("run.succeeded" in line for line in remaining)
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        sock.close()
        assert not thread.is_alive()


def test_terminal_idempotency_and_atomic_submission_audit(ready):
    from sqlalchemy import text

    p = ready
    c = p["create"]()
    first = p["submit"](c).json()["run_id"]
    p["worker"].tick()
    assert p["submit"](c).json()["run_id"] == first
    assert p["worker"].tick() is None
    with p["engine"].begin() as connection:
        if connection.dialect.name == "sqlite":
            connection.execute(
                text(
                    "CREATE TRIGGER reject_run_audit BEFORE INSERT ON audit_events WHEN NEW.action = 'run.submit' BEGIN SELECT RAISE(ABORT, 'unavailable'); END"
                )
            )
        else:
            connection.execute(
                text(
                    "CREATE FUNCTION reject_run_audit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.action = 'run.submit' THEN RAISE EXCEPTION 'unavailable'; END IF; RETURN NEW; END $$"
                )
            )
            connection.execute(
                text(
                    "CREATE TRIGGER reject_run_audit BEFORE INSERT ON audit_events FOR EACH ROW EXECUTE FUNCTION reject_run_audit()"
                )
            )
    assert p["submit"](c, key="not-committed").status_code == 503
    with p["factory"]() as db:
        assert db.scalar(select(func.count()).select_from(Run)) == 1
        assert (
            db.scalar(
                select(func.count())
                .select_from(Reservation)
                .where(Reservation.state == "held")
            )
            == 0
        )
        run = db.get(Run, first)
        with pytest.raises(DomainError, match="INVALID_EVENT"):
            s.emit(db, run, "step.started", raw_tool_output="private")


def test_incremental_migration_keeps_m1_data(tmp_path, monkeypatch):
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    from data_agent.db import make_engine, sessions
    from data_agent.models import Tenant, User

    monkeypatch.delenv("DATA_AGENT_DATABASE_URL", raising=False)
    engine = make_engine(f"sqlite:///{tmp_path / 'upgrade.db'}")
    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0001")
    with sessions(engine).begin() as db:
        tenant = Tenant(name="preserved")
        db.add(tenant)
        db.flush()
        user = User(
            tenant_id=tenant.id, external_subject="existing", display_name="existing"
        )
        db.add(user)
        db.flush()
        user_id = user.id
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    with sessions(engine)() as db:
        assert db.get(User, user_id).external_subject == "existing"
    engine.dispose()


def test_shared_worker_preserves_each_users_scope(ready):
    p = ready
    east = p["submit"](p["create"]()).json()["run_id"]
    national = p["submit"](p["create"]("national"), name="national").json()["run_id"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: p["worker"].tick(), range(2)))
    rows_east = p["call"]("east", "GET", f"/runs/{east}").json()["result"]["sources"][
        0
    ]["rows"]
    rows_national = p["call"]("national", "GET", f"/runs/{national}").json()["result"][
        "sources"
    ][0]["rows"]
    assert rows_east == [{"region": "华东", "amount": 80}]
    assert len(rows_national) == 2
    assert all("private" not in row for row in rows_national)


def test_admin_version_catalog_retains_disabled_versions(ready):
    p = ready
    path = f"/projects/{p['p1']}/agents"
    assert p["call"]("east", "GET", path).status_code == 403
    assert p["call"]("outsider", "GET", path).status_code == 404
    assert (
        p["call"](
            "admin", "PUT", path + "/" + p["version"], json={"enabled": False}
        ).status_code
        == 200
    )
    result = p["call"]("admin", "GET", path).json()
    assert result["items"][0]["id"] == p["version"]
    assert result["items"][0]["enabled"] is False
    assert (
        p["call"]("east", "GET", f"/projects/{p['p1']}/workspace").json()[
            "agent_versions"
        ]
        == []
    )


def test_human_paced_worker_can_be_cancelled_without_publishing(ready, monkeypatch):
    from types import SimpleNamespace

    from data_agent.runs import worker as worker_module

    p = ready
    rid = p["submit"](p["create"]()).json()["run_id"]
    p["worker"].execution_delay = 4

    def cancel_during_delay(seconds):
        assert seconds == 4
        assert (
            p["call"]("east", "POST", f"/runs/{rid}/cancel").json()["status"]
            == "cancelling"
        )

    monkeypatch.setattr(
        worker_module, "time", SimpleNamespace(sleep=cancel_during_delay)
    )
    p["worker"].tick()
    p["worker"].execution_delay = 0
    p["worker"].tick()
    final = p["call"]("east", "GET", f"/runs/{rid}").json()
    assert final["status"] == "cancelled"
    assert final["result"] is None
