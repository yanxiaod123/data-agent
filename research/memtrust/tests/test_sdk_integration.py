import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from data_agent_memtrust.adapters import OpenVikingAdapter
from data_agent_memtrust.cli import load_config

CONFIGS = Path(__file__).resolve().parents[1] / "configs"


def test_real_openviking_embedded_client_initializes_isolated_storage(
    tmp_path, monkeypatch
):
    pytest.importorskip("openviking")
    monkeypatch.setenv("OPENAI_API_KEY", "local-test-not-a-key")
    monkeypatch.setenv("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    from openviking.models.embedder.base import EmbedResult
    from openviking.models.embedder.openai_embedders import OpenAIDenseEmbedder
    from openviking.session.compressor_v2 import SessionCompressorV2
    from openviking.session.session import Session

    def embed(*_args, **_kwargs):
        return EmbedResult(dense_vector=[1.0] + [0.0] * 1535)

    async def embed_async(*args, **kwargs):
        return embed()

    async def embed_batch_async(self, texts, **_kwargs):
        return [embed() for _ in texts]

    async def no_memories(*_args, **_kwargs):
        return []

    async def no_agent_memories(*_args, **_kwargs):
        return {"contexts": [], "session_skills": []}

    async def no_summary(*_args, **_kwargs):
        return ""

    monkeypatch.setattr(SessionCompressorV2, "extract_long_term_memories", no_memories)
    monkeypatch.setattr(
        SessionCompressorV2, "extract_agent_memories", no_agent_memories
    )
    monkeypatch.setattr(Session, "_generate_archive_summary_async", no_summary)
    monkeypatch.setattr(OpenAIDenseEmbedder, "embed", embed)
    monkeypatch.setattr(OpenAIDenseEmbedder, "embed_async", embed_async)
    monkeypatch.setattr(OpenAIDenseEmbedder, "embed_batch_async", embed_batch_async)
    config = load_config(CONFIGS / "openviking.json.example")
    config["embedding"]["dense"]["api_base"] = "http://127.0.0.1:1/v1"
    config["vlm"]["api_base"] = "http://127.0.0.1:1/v1"
    adapter = OpenVikingAdapter(config, tmp_path, 5, 5)
    try:
        result = adapter.client.create_session(session_id="sdk-contract")
        assert result["session_id"] == "sdk-contract"
        adapter.client.add_message("sdk-contract", role="user", content="Alice: Paris.")
        assert (tmp_path / "workspace").is_dir()
        adapter.store("scope", "session_1 (date): Alice: Paris.")
        assert adapter.trace[-1]["task"]["status"] == "completed"
        assert adapter.trace[-1]["task"]["result"]["session_id"] == "session-1"
        assert adapter.query("scope", "Where does Alice live?").records == []
    finally:
        adapter.close()


def test_mem0_cli_subprocess_round_trip_with_fake_model_server(
    official_dataset,
    tmp_path,
    monkeypatch,
):
    monkeypatch.setenv("MEM0_TELEMETRY", "False")
    pytest.importorskip("mem0")
    calls = []

    class ModelHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, payload))
            if self.path.endswith("/embeddings"):
                result = {
                    "data": [
                        {
                            "object": "embedding",
                            "index": index,
                            "embedding": [1.0, 0.0, 0.0],
                        }
                        for index, _ in enumerate(payload["input"])
                    ],
                    "model": payload["model"],
                    "usage": {"prompt_tokens": 1, "total_tokens": 1},
                }
            else:
                content = (
                    "CORRECT\nMatches Paris."
                    if payload["model"] == "test-judge"
                    else '{"memory": [{"text": "Alice lives in Paris", "event": "ADD"}]}'
                )
                result = {
                    "id": "local-response",
                    "object": "chat.completion",
                    "created": 1,
                    "model": payload["model"],
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "stop",
                            "message": {"role": "assistant", "content": content},
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 10,
                        "completion_tokens": 5,
                        "total_tokens": 15,
                    },
                }
            body = json.dumps(result).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), ModelHandler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_port}/v1"
        monkeypatch.setenv("OPENAI_API_KEY", "local-test-not-a-key")
        monkeypatch.setenv("MEMTRUST_JUDGE_API_KEY", "local-test-not-a-key")
        monkeypatch.setenv("MEMTRUST_JUDGE_BASE_URL", base_url)
        monkeypatch.setenv("MEMTRUST_JUDGE_MODEL", "test-judge")
        config = load_config(CONFIGS / "mem0.json.example")
        config["llm"]["config"]["openai_base_url"] = base_url
        config["embedder"]["config"].update(openai_base_url=base_url, embedding_dims=3)
        config["vector_store"]["config"]["embedding_model_dims"] = 3
        config_path = tmp_path / "mem0.json"
        config_path.write_text(json.dumps(config))
        output = tmp_path / "experiment"
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "data_agent_memtrust",
                "run",
                "--backends",
                "mem0",
                "--dataset",
                str(official_dataset),
                "--mem0-config",
                str(config_path),
                "--output-dir",
                str(output),
                "--max-conversations",
                "1",
                "--max-questions",
                "1",
                "--worker-timeout",
                "60",
            ],
            env=os.environ.copy(),
            capture_output=True,
            text=True,
            timeout=90,
        )
        log = output / "mem0/0/worker.log"
        assert result.returncode == 0, (
            result.stdout + result.stderr + (log.read_text() if log.exists() else "")
        )
        report = json.loads((output / "report.json").read_text())
        assert report["backends"]["mem0"]["n_graded"] == 1
        assert (
            report["backends"]["mem0"]["cases"][0]["actual_answer"]
            == "Alice lives in Paris"
        )
        assert any(path.endswith("/embeddings") for path, _ in calls)
        assert any(body["model"] == "test-judge" for _, body in calls)
        assert "local-test-not-a-key" not in (output / "report.json").read_text()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
