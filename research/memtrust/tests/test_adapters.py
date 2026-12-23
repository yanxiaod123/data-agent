import json
import os
import sys
from types import SimpleNamespace

import pytest
from memtrust.adapters.base import BackendAPIError, ExtractionSignal

from data_agent_memtrust.adapters import Mem0Adapter, OpenVikingAdapter


def mem0_config():
    return {
        "embedder": {"config": {"embedding_dims": 3}},
        "vector_store": {"provider": "qdrant", "config": {"embedding_model_dims": 3}},
    }


class FakeMemory:
    config = None

    @classmethod
    def from_config(cls, config):
        memory = cls()
        memory.config = config
        memory.adds = []
        memory.searches = []
        memory.closed = False
        return memory

    def add(self, messages, *, user_id, metadata, infer):
        self.adds.append((messages, user_id, metadata, infer))
        return {"results": [{"id": "m1", "event": "ADD"}]}

    def search(self, query, *, filters, top_k):
        self.searches.append((query, filters, top_k))
        return {"results": [{"id": "m1", "memory": "Paris", "score": 0.8}]}

    def close(self):
        self.closed = True


class FakeViking:
    def __init__(self, *, path):
        self.path = path
        self.config = json.loads(open(os.environ["OPENVIKING_CONFIG_FILE"]).read())
        self.events = []

    def initialize(self):
        self.events.append("initialize")

    def create_session(self, *, session_id):
        self.events.append(("create", session_id))

    def add_message(self, session_id, *, role, content):
        self.events.append(("add", session_id, role, content))

    def commit_session(self, session_id):
        self.events.append(("commit", session_id))
        return {"task_id": "t1"}

    def get_task(self, task_id):
        self.events.append(("task", task_id))
        return {"status": "completed", "result": {"memories_extracted": {"total": 1}}}

    def wait_processed(self, *, timeout):
        self.events.append(("wait", timeout))
        return {"Embedding": {"processed": 1, "error_count": 0, "errors": []}}

    def find(self, query, *, limit, level):
        self.events.append(("find", query, limit, level))
        return SimpleNamespace(
            memories=[SimpleNamespace(uri="viking://user/m1.md", score=0.9)]
        )

    def read(self, uri):
        self.events.append(("read", uri))
        return "Paris"

    def close(self):
        self.events.append("close")


@pytest.fixture
def sdk_fakes(monkeypatch):
    monkeypatch.setitem(sys.modules, "mem0", SimpleNamespace(Memory=FakeMemory))
    monkeypatch.setitem(
        sys.modules, "openviking", SimpleNamespace(OpenViking=FakeViking)
    )


def test_mem0_uses_actual_v2_filters_top_k_and_isolated_paths(sdk_fakes, tmp_path):
    config = mem0_config()
    adapter = Mem0Adapter(config, tmp_path, 2)
    stored = adapter.store("scope", "Alice lives in Paris")
    queried = adapter.query("scope", "Where?", top_k=5)
    memory = adapter.memory
    assert memory.config["vector_store"]["config"]["path"] == str(tmp_path / "qdrant")
    assert memory.config["history_db_path"] == str(tmp_path / "history.db")
    assert "path" not in config["vector_store"]["config"]
    assert stored.extraction_signal == ExtractionSignal.FACTS_EXTRACTED
    assert memory.adds[0][1:] == ("scope", None, True)
    assert memory.searches == [("Where?", {"user_id": "scope"}, 2)]
    assert queried.records[0].content == "Paris"
    adapter.close()
    assert memory.closed


def test_mem0_empty_extraction_is_visible(sdk_fakes, monkeypatch, tmp_path):
    monkeypatch.setattr(FakeMemory, "add", lambda *a, **k: {"results": []})
    adapter = Mem0Adapter(mem0_config(), tmp_path, 5)
    assert (
        adapter.store("scope", "hello").extraction_signal
        == ExtractionSignal.EMPTY_EXTRACTION
    )
    assert adapter.trace[0]["empty_extraction"] is True
    adapter.close()


@pytest.mark.parametrize("change", ["dims", "remote", "graph"])
def test_mem0_rejects_nonisolated_or_mismatched_configuration(
    sdk_fakes, tmp_path, change
):
    config = mem0_config()
    if change == "dims":
        config["vector_store"]["config"]["embedding_model_dims"] = 99
    elif change == "remote":
        config["vector_store"]["config"]["url"] = "https://invalid"
    else:
        config["graph_store"] = {"provider": "neo4j"}
    with pytest.raises(ValueError):
        Mem0Adapter(config, tmp_path, 5)


def test_openviking_commits_waits_and_reads_l2(sdk_fakes, tmp_path, monkeypatch):
    monkeypatch.setenv("OPENVIKING_CONFIG_FILE", "/previous/config")
    adapter = OpenVikingAdapter({}, tmp_path, 3, 5)
    config_path = os.environ["OPENVIKING_CONFIG_FILE"]
    assert adapter.client.path == str(tmp_path / "workspace")
    assert adapter.client.config["storage"]["workspace"] == str(tmp_path / "workspace")
    adapter.store("scope", "session_1 (date): Alice: Paris")
    assert adapter.query("scope", "Where?").records[0].content == "Paris"
    events = adapter.client.events
    assert events.index(("task", "t1")) < events.index(("wait", 5))
    assert events.index(("wait", 5)) < events.index(("find", "Where?", 3, [2]))
    adapter.close()
    assert os.environ["OPENVIKING_CONFIG_FILE"] == "/previous/config"
    assert not os.path.exists(config_path)
    assert events[-1] == "close"


@pytest.mark.parametrize(
    "failure", ["task", "queue", "missing_task", "malformed_search", "timeout"]
)
def test_openviking_surfaces_background_and_protocol_errors(
    sdk_fakes,
    tmp_path,
    monkeypatch,
    failure,
):
    adapter = OpenVikingAdapter({}, tmp_path, 5, 1)
    if failure == "task":
        monkeypatch.setattr(
            FakeViking, "get_task", lambda *a: {"status": "failed", "error": "bad"}
        )
    elif failure == "queue":
        monkeypatch.setattr(
            FakeViking,
            "wait_processed",
            lambda *a, **k: {"Embedding": {"error_count": 1}},
        )
    elif failure == "missing_task":
        monkeypatch.setattr(FakeViking, "get_task", lambda *a: None)
    elif failure == "timeout":
        monkeypatch.setattr(FakeViking, "get_task", lambda *a: {"status": "running"})
        times = iter([0, 2])
        monkeypatch.setattr(
            "data_agent_memtrust.adapters.time.monotonic", lambda: next(times)
        )
    else:
        monkeypatch.setattr(FakeViking, "find", lambda *a, **k: {})
    with pytest.raises(BackendAPIError):
        if failure == "malformed_search":
            adapter.query("scope", "Where?")
        else:
            adapter.store("scope", "Paris")
    adapter.close()


def test_real_mem0_sdk_contract_with_local_qdrant(tmp_path, monkeypatch):
    monkeypatch.setenv("MEM0_TELEMETRY", "False")
    monkeypatch.setenv("MEM0_DIR", str(tmp_path / "mem0-home"))
    pytest.importorskip("mem0")
    from mem0.embeddings.openai import OpenAIEmbedding
    from mem0.llms.openai import OpenAILLM

    monkeypatch.setenv("OPENAI_API_KEY", "local-test-not-a-key")
    monkeypatch.setattr(OpenAIEmbedding, "embed", lambda *a, **k: [1.0, 0.0, 0.0])
    monkeypatch.setattr(
        OpenAIEmbedding,
        "embed_batch",
        lambda self, texts, *a, **k: [[1.0, 0.0, 0.0] for text in texts],
    )
    responses = iter(
        [
            '{"memory": [{"id": "0", "text": "Alice lives in Paris", "event": "ADD"}]}',
        ]
    )
    monkeypatch.setattr(OpenAILLM, "generate_response", lambda *a, **k: next(responses))
    config = mem0_config()
    config["embedder"].update(provider="openai")
    config["llm"] = {"provider": "openai", "config": {"model": "gpt-4o-mini"}}
    adapter = Mem0Adapter(config, tmp_path, 1)
    try:
        adapter.store("scope", "Alice: I live in Paris")
        records = adapter.query("scope", "Where does Alice live?").records
        assert len(records) == 1
        assert "Paris" in records[0].content
        assert adapter.query("different-scope", "Where?").records == []
    finally:
        adapter.close()
