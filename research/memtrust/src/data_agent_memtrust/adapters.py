from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Iterator

from memtrust.adapters.base import (
    BackendAPIError,
    ConflictSignal,
    DeleteResult,
    ExtractionSignal,
    MemoryBackendAdapter,
    MemoryRecord,
    QueryResult,
    StoreResult,
    UpdateResult,
)


@contextmanager
def backend_call(name: str) -> Iterator[None]:
    try:
        yield
    except BackendAPIError:
        raise
    except Exception as exc:
        # Vendor SDKs expose unrelated exception hierarchies. Normalize only
        # at this boundary, retaining the actual failure for MemTrust's cases.
        raise BackendAPIError(name, f"{type(exc).__name__}: {exc}") from exc


class LocalAdapter(MemoryBackendAdapter):
    supports_update = False

    def __init__(self, top_k: int) -> None:
        self.top_k = top_k
        self.trace: list[dict[str, Any]] = []

    def update(self, session_id: str, memory_id: str, content: str) -> UpdateResult:
        raise BackendAPIError(self.name, "This LoCoMo adapter does not support update")

    def delete(self, memory_id: str) -> DeleteResult:
        raise BackendAPIError(self.name, "This LoCoMo adapter does not support delete")

    def record_query(
        self, query: str, records: list[MemoryRecord], start: float
    ) -> QueryResult:
        latency = (time.perf_counter() - start) * 1000
        self.trace.append(
            {
                "operation": "query",
                "query": query,
                "latency_ms": latency,
                "records": [
                    {"id": r.memory_id, "content": r.content, "score": r.score}
                    for r in records
                ],
            }
        )
        return QueryResult(records, ConflictSignal.NOT_APPLICABLE, latency)


class Mem0Adapter(LocalAdapter):
    name = "mem0"

    def __init__(self, config: dict[str, Any], work_dir: Path, top_k: int) -> None:
        super().__init__(top_k)
        from mem0 import Memory

        config = deepcopy(config)
        vector = config.get("vector_store", {})
        if vector.get("provider") != "qdrant":
            raise ValueError(
                "Local Mem0 verification requires vector_store.provider=qdrant"
            )
        if config.get("graph_store"):
            raise ValueError(
                "This verification measures Mem0 vector memory, not graph memory"
            )
        vector_config = vector.get("config", {})
        if any(
            key in vector_config for key in ("host", "port", "url", "client", "api_key")
        ):
            raise ValueError("Remote Qdrant is not allowed in an isolated local run")
        dims = config.get("embedder", {}).get("config", {}).get("embedding_dims")
        if type(dims) is not int or dims < 1:
            raise ValueError("Set a positive embedder.config.embedding_dims explicitly")
        if vector_config.get("embedding_model_dims", dims) != dims:
            raise ValueError("Mem0 embedder and Qdrant dimensions must match")
        vector["config"] = {
            **vector_config,
            "path": str(work_dir / "qdrant"),
            "collection_name": "locomo",
            "embedding_model_dims": dims,
        }
        config["history_db_path"] = str(work_dir / "history.db")
        with backend_call(self.name):
            self.memory = Memory.from_config(config)

    def store(
        self,
        session_id: str,
        content: str,
        metadata: dict[str, str] | None = None,
        mode: str | None = None,
    ) -> StoreResult:
        start = time.perf_counter()
        with backend_call(self.name):
            data = self.memory.add(
                [{"role": "user", "content": content}],
                user_id=session_id,
                metadata=metadata,
                infer=True,
            )
            changes = data["results"]
            if not isinstance(changes, list):
                raise ValueError("Mem0 add() results must be a list")
            ids = [
                item["id"]
                for item in changes
                if item.get("event") in ("ADD", "UPDATE") and item.get("id")
            ]
        latency = (time.perf_counter() - start) * 1000
        self.trace.append(
            {
                "operation": "store",
                "latency_ms": latency,
                "memory_ids": ids,
                "n_changes": len(changes),
                "empty_extraction": not ids,
            }
        )
        return StoreResult(
            memory_id=ids[0] if ids else "",
            latency_ms=latency,
            extraction_signal=(
                ExtractionSignal.FACTS_EXTRACTED
                if ids
                else ExtractionSignal.EMPTY_EXTRACTION
            ),
        )

    def query(
        self,
        session_id: str,
        query: str,
        top_k: int = 5,
        mode: str | None = None,
    ) -> QueryResult:
        start = time.perf_counter()
        with backend_call(self.name):
            data = self.memory.search(
                query,
                filters={"user_id": session_id},
                top_k=self.top_k,
            )
            records = [
                MemoryRecord(item["id"], item["memory"], score=item.get("score"))
                for item in data["results"]
            ]
        return self.record_query(query, records, start)

    def close(self) -> None:
        with backend_call(self.name):
            self.memory.close()


class OpenVikingAdapter(LocalAdapter):
    name = "openviking"

    def __init__(
        self,
        config: dict[str, Any],
        work_dir: Path,
        top_k: int,
        timeout: float,
    ) -> None:
        super().__init__(top_k)
        self.timeout = timeout
        self.session_index = 0
        self._config_dir = TemporaryDirectory(prefix="locomo-ov-")
        self._previous_config = os.environ.get("OPENVIKING_CONFIG_FILE")
        config = deepcopy(config)
        storage = config.setdefault("storage", {})
        storage["workspace"] = str(work_dir / "workspace")
        for key in ("agfs", "vectordb"):
            if storage.get(key, {}).get("backend", "local") != "local":
                self._config_dir.cleanup()
                raise ValueError(f"OpenViking storage.{key}.backend must be local")
        config_path = Path(self._config_dir.name) / "ov.conf"
        config_path.write_text(json.dumps(config), encoding="utf-8")
        os.environ["OPENVIKING_CONFIG_FILE"] = str(config_path)
        try:
            from openviking import OpenViking

            with backend_call(self.name):
                self.client = OpenViking(path=storage["workspace"])
                self.client.initialize()
        except Exception:
            self._restore_config()
            raise

    def _restore_config(self) -> None:
        if self._previous_config is None:
            os.environ.pop("OPENVIKING_CONFIG_FILE", None)
        else:
            os.environ["OPENVIKING_CONFIG_FILE"] = self._previous_config
        self._config_dir.cleanup()

    def store(
        self,
        session_id: str,
        content: str,
        metadata: dict[str, str] | None = None,
        mode: str | None = None,
    ) -> StoreResult:
        start = time.perf_counter()
        self.session_index += 1
        native_id = f"session-{self.session_index}"
        with backend_call(self.name):
            self.client.create_session(session_id=native_id)
            self.client.add_message(native_id, role="user", content=content)
            commit = self.client.commit_session(native_id)
            task_id = commit.get("task_id")
            if not task_id:
                raise ValueError(
                    f"OpenViking did not schedule memory extraction: {commit}"
                )
            deadline = time.monotonic() + self.timeout
            while True:
                task = self.client.get_task(task_id)
                if not isinstance(task, dict):
                    raise ValueError(f"OpenViking extraction task not found: {task_id}")
                status = task.get("status")
                if status == "completed":
                    break
                if status not in ("pending", "running"):
                    raise ValueError(f"OpenViking extraction failed: {task}")
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"OpenViking extraction timed out: {task_id}")
                time.sleep(0.1)
            queues = self.client.wait_processed(timeout=self.timeout)
            if any(
                queue.get("error_count") or queue.get("errors")
                for queue in queues.values()
            ):
                raise ValueError(f"OpenViking indexing failed: {queues}")
        latency = (time.perf_counter() - start) * 1000
        self.trace.append(
            {
                "operation": "store",
                "session_id": native_id,
                "latency_ms": latency,
                "commit": commit,
                "task": task,
                "queues": queues,
            }
        )
        return StoreResult(native_id, latency)

    def query(
        self,
        session_id: str,
        query: str,
        top_k: int = 5,
        mode: str | None = None,
    ) -> QueryResult:
        start = time.perf_counter()
        with backend_call(self.name):
            result = self.client.find(query, limit=self.top_k, level=[2])
            matches = sorted(
                result.memories, key=lambda match: match.score, reverse=True
            )
            records = [
                MemoryRecord(match.uri, self.client.read(match.uri), score=match.score)
                for match in matches[: self.top_k]
            ]
        return self.record_query(query, records, start)

    def close(self) -> None:
        try:
            with backend_call(self.name):
                self.client.close()
        finally:
            self._restore_config()
