"""Replayable fixture executor. No model or external database is invoked in M2."""

import time
from contextlib import contextmanager

from data_agent.db import begin_serialized
from data_agent.errors import DomainError

from . import service as s


@contextmanager
def transaction(factory):
    with factory() as db:
        try:
            begin_serialized(db)
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise


class MockWorker:
    def __init__(
        self, factory, fixtures=None, worker_id="mock-worker", execution_delay=0
    ):
        if not 0 <= execution_delay <= 10:
            raise ValueError("execution_delay must be between 0 and 10 seconds")
        self.execution_delay = execution_delay
        self.factory = factory
        self.fixtures = fixtures or {}
        self.worker_id = worker_id

    def tick(self):
        with transaction(self.factory) as db:
            s.sweep(db)
        with transaction(self.factory) as db:
            claim = s.claim(db, self.worker_id)
        if claim is None:
            return None
        try:
            # Human-paced demo delay happens outside any database transaction.
            if self.execution_delay:
                time.sleep(self.execution_delay)
            with transaction(self.factory) as db:
                run = s.owned(db, claim["run_id"], claim["epoch"])
                if not s.guard(db, run):
                    return claim
                # Fixture access uses the same M1 scope as a future real connector.
                scope = s.Policy(db).resolve_scope(
                    s.execution_access(db, run),
                    run.project_id,
                    db.get(s.Conversation, run.conversation_id).source_ids,
                )
                sources = []
                for source in scope.sources:
                    rules = source["constraints"]
                    rows = []
                    for row in self.fixtures.get(source["id"], []):
                        if not all(
                            rule["field"] in row
                            and row[rule["field"]] in rule["values"]
                            for rule in rules["rows"]
                        ):
                            continue
                        rows.append(
                            {
                                key: (
                                    "***" if key in rules["masked_columns"] else value
                                )
                                for key, value in row.items()
                                if rules["columns"] is None or key in rules["columns"]
                            }
                        )
                    sources.append(
                        {
                            "source_id": source["id"],
                            "rows": rows[:50],
                            "truncated": len(rows) > 50,
                        }
                    )
                s.emit(
                    db,
                    run,
                    "step.started",
                    step="fixture_query",
                    label="读取授权测试数据",
                )
                result = {
                    "text": "模拟任务已完成，结果仅用于联调。",
                    "mock": True,
                    "sources": sources,
                }
            with transaction(self.factory) as db:
                s.complete(db, claim["run_id"], claim["epoch"], result)
        except DomainError as exc:
            if exc.code != "LEASE_LOST":
                raise
        except Exception:
            with transaction(self.factory) as db:
                run = s.lock_internal(db, claim["run_id"])
                if run.status == "running" and run.epoch == claim["epoch"]:
                    s.finish(db, run, "failed", "EXECUTION_FAILED")
        return claim
