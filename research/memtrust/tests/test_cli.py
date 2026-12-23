import io
import json
import subprocess
from argparse import Namespace
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest
from memtrust.adapters.base import (
    ConflictSignal,
    MemoryRecord,
    QueryResult,
    StoreResult,
)
from memtrust.evals.locomo import run_locomo
from memtrust.scoring.llm_judge import LLMJudge

from data_agent_memtrust import cli
from data_agent_memtrust.dataset import normalize


def test_config_expansion_requires_variables_and_handles_json_escaping(
    tmp_path, monkeypatch
):
    path = tmp_path / "config.json"
    path.write_text('{"api_key": "${BENCH_TEST_KEY}"}')
    monkeypatch.delenv("BENCH_TEST_KEY", raising=False)
    with pytest.raises(ValueError, match="BENCH_TEST_KEY"):
        cli.load_config(path)
    monkeypatch.setenv("BENCH_TEST_KEY", 'key"with\\escapes')
    assert cli.load_config(path)["api_key"] == 'key"with\\escapes'


def test_prepare_is_offline_and_does_not_overwrite(official_dataset, tmp_path):
    target = tmp_path / "prepared.json"
    command = [
        "prepare",
        "--dataset",
        str(official_dataset),
        "--output",
        str(target),
        "--max-questions",
        "1",
    ]
    assert cli.main(command) == 0
    data = target.read_bytes()
    assert cli.main(command) == 1
    assert target.read_bytes() == data


def test_metrics_never_hide_errors_not_run_or_excluded_questions():
    cases = [
        {"verdict": "correct", "category": "single-hop"},
        {"verdict": "partial", "category": "single-hop", "records_empty": True},
        {"verdict": "correct", "category": "adversarial"},
        {"verdict": "not_run", "category": "temporal"},
        {"verdict": "not_run", "category": "temporal", "error": "failed"},
        {"verdict": "not_run", "category": "temporal", "excluded_ground_truth": True},
    ]
    metrics = cli.summarize(cases)
    assert metrics["status"] == "incomplete"
    assert metrics["n_graded"] == 3
    assert metrics["n_eligible"] == 5
    assert metrics["n_errors"] == metrics["n_not_run"] == 1
    assert metrics["coverage"] == 3 / 5
    assert metrics["accuracy"] == 2 / 3
    assert metrics["non_adversarial_accuracy"] == 1 / 2
    assert cli.summarize([])["accuracy"] is None


def test_real_memtrust_runner_and_http_judge_use_retrieved_text(
    official_dataset, tmp_path
):
    fixture = tmp_path / "fixture.json"
    cli.write_json(fixture, normalize(official_dataset))
    adapter = Mock()
    adapter.name = "test"
    adapter.store.return_value = StoreResult("id", 1.0)
    adapter.query.return_value = QueryResult(
        [MemoryRecord("id", "Alice lives in Paris.")],
        ConflictSignal.NOT_APPLICABLE,
        1.0,
    )
    prompts = []

    def respond(request):
        prompts.append(json.loads(request.content)["messages"][0]["content"])
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "CORRECT\nMatches."}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    judge = LLMJudge()
    judge.api_key = "local-test-not-a-key"
    judge._http = httpx.Client(
        transport=httpx.MockTransport(respond),
        base_url="https://judge.invalid",
    )
    try:
        result = run_locomo(adapter, judge, fixture, {"sample-a::1"})
    finally:
        judge.close()
    assert adapter.store.call_count == 2
    assert adapter.query.call_count == 2
    assert result.n_excluded_ground_truth == 1
    assert result.case_results[0].actual_answer == "Alice lives in Paris."
    assert "System's actual answer: Alice lives in Paris." in prompts[0]
    assert result.accuracy == 1.0
    assert len(judge.cost_tracker.entries) == 2


def run_arguments(dataset: Path, tmp_path: Path) -> list[str]:
    config = tmp_path / "config.json"
    config.write_text("{}")
    return [
        "run",
        "--dataset",
        str(dataset),
        "--output-dir",
        str(tmp_path / "run"),
        "--mem0-config",
        str(config),
        "--openviking-config",
        str(config),
    ]


def test_run_requires_judge_before_creating_artifacts(
    official_dataset, tmp_path, monkeypatch
):
    monkeypatch.delenv("MEMTRUST_JUDGE_API_KEY", raising=False)
    assert cli.main(run_arguments(official_dataset, tmp_path)) == 1
    assert not (tmp_path / "run").exists()


def test_run_isolates_workers_and_persists_both_backend_reports(
    official_dataset,
    tmp_path,
    monkeypatch,
):
    monkeypatch.setenv("MEMTRUST_JUDGE_API_KEY", "do-not-persist-this-value")
    calls = []

    def run_child(command, **kwargs):
        calls.append(command)
        work_dir = Path(command[command.index("--work-dir") + 1])
        fixture = Path(command[command.index("--fixture") + 1])
        assert kwargs["timeout"] == 7200
        assert json.loads(kwargs["input"]) == {}
        assert len(json.loads(fixture.read_text())["conversations"]) == 1
        cases = cli.error_cases(
            json.loads(fixture.read_text())["conversations"][0],
            "",
            set(),
        )
        for case in cases:
            case.update(verdict="correct", error=None)
        cli.write_json(
            work_dir / "result.json",
            {**cli.summarize(cases), "cases": cases, "judge_estimated_cost_usd": 0.5},
        )
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(cli.subprocess, "run", run_child)
    assert cli.main(run_arguments(official_dataset, tmp_path)) == 0
    assert len(calls) == 2
    assert calls[0] != calls[1]
    report_text = (tmp_path / "run/report.json").read_text()
    assert "do-not-persist-this-value" not in report_text
    report = json.loads(report_text)
    assert set(report["backends"]) == {"openviking", "mem0"}
    assert report["backends"]["mem0"]["n_graded"] == 3
    assert report["backends"]["mem0"]["judge_estimated_cost_usd"] == 0.5
    assert (tmp_path / "run/summary.csv").read_text().count("\n") == 3


def test_fully_excluded_conversation_does_not_start_workers(
    official_dataset,
    tmp_path,
    monkeypatch,
):
    samples = json.loads(official_dataset.read_text())
    second = {**samples[0], "sample_id": "sample-b"}
    official_dataset.write_text(json.dumps([*samples, second]))
    excluded = tmp_path / "exclude.json"
    excluded.write_text(json.dumps([f"sample-a::{index}" for index in range(3)]))
    monkeypatch.setenv("MEMTRUST_JUDGE_API_KEY", "local-test-not-a-key")
    started = []

    def fake_child(command, **kwargs):
        work_dir = Path(command[command.index("--work-dir") + 1])
        fixture = Path(command[command.index("--fixture") + 1])
        conversation = json.loads(fixture.read_text())["conversations"][0]
        assert conversation["conversation_id"] == "sample-b"
        started.append(command)
        cases = cli.error_cases(conversation, None, set())
        for case in cases:
            case["verdict"] = "correct"
        cli.write_json(
            work_dir / "result.json",
            {"cases": cases, "judge_estimated_cost_usd": 0},
        )
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(cli.subprocess, "run", fake_child)
    arguments = run_arguments(official_dataset, tmp_path) + ["--exclude", str(excluded)]
    assert cli.main(arguments) == 0
    assert len(started) == 2
    result = json.loads((tmp_path / "run/report.json").read_text())["backends"]["mem0"]
    assert result["n_graded"] == result["n_excluded_ground_truth"] == 3
    assert result["coverage"] == 1


@pytest.mark.parametrize("failure", ["exit", "timeout", "missing_output"])
def test_run_marks_worker_failures_incomplete(
    official_dataset, tmp_path, monkeypatch, failure
):
    monkeypatch.setenv("MEMTRUST_JUDGE_API_KEY", "local-test-not-a-key")

    def fail(command, **kwargs):
        if failure == "timeout":
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        return subprocess.CompletedProcess(command, 1 if failure == "exit" else 0)

    monkeypatch.setattr(cli.subprocess, "run", fail)
    assert cli.main(run_arguments(official_dataset, tmp_path)) == 1
    result = json.loads((tmp_path / "run/report.json").read_text())["backends"]["mem0"]
    assert result["status"] == "incomplete"
    assert result["n_errors"] == result["n_eligible"] == 3
    assert result["accuracy"] is None
    assert result["worker_failures"]


def test_worker_closes_adapter_and_judge(official_dataset, tmp_path, monkeypatch):
    from data_agent_memtrust import adapters

    fixture = tmp_path / "fixture.json"
    cli.write_json(fixture, normalize(official_dataset, max_questions=1))
    adapter = Mock()
    adapter.name = "test"
    adapter.store.return_value = StoreResult("id", 0)
    adapter.query.return_value = QueryResult([], ConflictSignal.NOT_APPLICABLE, 0)
    adapter.trace = []
    monkeypatch.setattr(adapters, "Mem0Adapter", lambda *args: adapter)
    monkeypatch.delenv("MEMTRUST_JUDGE_API_KEY", raising=False)
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO("{}"))
    args = Namespace(
        backend="mem0",
        work_dir=tmp_path,
        fixture=fixture,
        top_k=5,
        timeout=1,
        exclude=None,
    )
    assert cli.worker(args) == 1
    adapter.close.assert_called_once()
    result = json.loads((tmp_path / "result.json").read_text())
    assert result["n_not_run"] == 1
    assert result["n_records_empty"] == 1
