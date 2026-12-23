from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any
from urllib.request import urlopen

from . import LOCOMO_REVISION, LOCOMO_URL, MEMTRUST_REVISION
from .dataset import CATEGORIES, normalize

LOCOMO_SHA256 = "79fa87e90f04081343b8c8debecb80a9a6842b76a7aa537dc9fdf651ea698ff4"
BACKENDS = ("openviking", "mem0")


def write_json(path: Path, data: Any) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_config(path: Path) -> dict[str, Any]:
    def expand(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: expand(item) for key, item in value.items()}
        if isinstance(value, list):
            return [expand(item) for item in value]
        if not isinstance(value, str):
            return value

        def substitute(match: re.Match[str]) -> str:
            name = match.group(1)
            if not os.environ.get(name):
                raise ValueError(f"{path}: missing environment variable {name}")
            return os.environ[name]

        return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", substitute, value)

    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: config must be a JSON object")
    return expand(data)


def package_versions() -> dict[str, str | None]:
    result = {}
    for package in ("data-agent-memtrust", "memtrust-cli", "mem0ai", "openviking"):
        try:
            result[package] = version(package)
        except PackageNotFoundError:
            result[package] = None
    return result


def model_settings(config: dict[str, Any], backend: str) -> dict[str, Any]:
    components = (
        {"llm": config.get("llm", {}), "embedding": config.get("embedder", {})}
        if backend == "mem0"
        else {
            "llm": config.get("vlm", {}),
            "embedding": config.get("embedding", {}).get("dense", {}),
        }
    )
    fields = (
        "model",
        "temperature",
        "embedding_dims",
        "dimension",
        "max_tokens",
        "is_reasoning_model",
    )
    return {
        name: {
            "provider": component.get("provider"),
            **{
                key: component.get("config", component)[key]
                for key in fields
                if key in component.get("config", component)
            },
        }
        for name, component in components.items()
    }


def summarize(cases: list[dict[str, Any]]) -> dict[str, Any]:
    eligible = [case for case in cases if not case.get("excluded_ground_truth")]
    graded = [
        case
        for case in eligible
        if case["verdict"] != "not_run" and case.get("error") is None
    ]

    def accuracy(rows: list[dict[str, Any]]) -> float | None:
        return (
            sum(row["verdict"] == "correct" for row in rows) / len(rows)
            if rows
            else None
        )

    return {
        "status": "complete"
        if eligible and len(graded) == len(eligible)
        else "incomplete",
        "n_cases": len(cases),
        "n_eligible": len(eligible),
        "n_graded": len(graded),
        "n_errors": sum(bool(case.get("error")) for case in eligible),
        "n_not_run": sum(
            case["verdict"] == "not_run" and not case.get("error") for case in eligible
        ),
        "n_excluded_ground_truth": len(cases) - len(eligible),
        "n_records_empty": sum(bool(case.get("records_empty")) for case in eligible),
        "coverage": len(graded) / len(eligible) if eligible else None,
        "accuracy": accuracy(graded),
        "non_adversarial_accuracy": accuracy(
            [case for case in graded if case["category"] != "adversarial"]
        ),
        "accuracy_by_category": {
            category: accuracy(
                [case for case in graded if case["category"] == category]
            )
            for category in CATEGORIES.values()
        },
    }


def error_cases(
    conversation: dict[str, Any], error: str | None, excluded: set[str]
) -> list[dict]:
    return [
        {
            "conversation_id": conversation["conversation_id"],
            "question_id": qa["question_id"],
            "category": qa["category"],
            "question": qa["question"],
            "expected_answer": qa["answer"],
            "actual_answer": "",
            "verdict": "not_run",
            "reasoning": (
                "Worker failed before completing the conversation"
                if error
                else "Excluded via exclude_question_ids"
            ),
            "excluded_ground_truth": qa["question_id"] in excluded,
            "error": error,
        }
        for qa in conversation["qa"]
    ]


def worker(args: argparse.Namespace) -> int:
    from memtrust.evals.locomo import load_exclude_question_ids, run_locomo
    from memtrust.scoring.llm_judge import LLMJudge

    from .adapters import Mem0Adapter, OpenVikingAdapter

    # Set before importing the optional SDK, not globally in the host project.
    os.environ["MEM0_TELEMETRY"] = "False"
    os.environ["MEM0_DIR"] = str(args.work_dir / "mem0")
    config = json.load(sys.stdin)
    if not isinstance(config, dict):
        raise ValueError("Worker config must be a JSON object")
    adapter = (
        Mem0Adapter(config, args.work_dir, args.top_k)
        if args.backend == "mem0"
        else OpenVikingAdapter(config, args.work_dir, args.top_k, args.timeout)
    )
    judge = LLMJudge(timeout=args.timeout)
    try:
        excluded = load_exclude_question_ids(args.exclude) if args.exclude else set()
        result = run_locomo(adapter, judge, args.fixture, exclude_question_ids=excluded)
        cases = [asdict(case) for case in result.case_results]
        payload = {
            **summarize(cases),
            "cases": cases,
            "trace": adapter.trace,
            "judge_usage": [asdict(entry) for entry in judge.cost_tracker.entries],
            "judge_estimated_cost_usd": judge.cost_tracker.total_cost_usd,
        }
        write_json(args.work_dir / "result.json", payload)
    finally:
        try:
            write_json(args.work_dir / "trace.json", adapter.trace)
        finally:
            try:
                judge.close()
            finally:
                adapter.close()
    return 0 if payload["status"] == "complete" else 1


def save_reports(output: Path, report: dict[str, Any]) -> None:
    write_json(output / "report.json", report)
    columns = [
        "backend",
        "status",
        "n_cases",
        "n_eligible",
        "n_graded",
        "n_errors",
        "n_not_run",
        "n_excluded_ground_truth",
        "n_records_empty",
        "coverage",
        "accuracy",
        "non_adversarial_accuracy",
    ]
    with (output / "summary.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for backend, result in report["backends"].items():
            writer.writerow(
                {"backend": backend, **{key: result[key] for key in columns[1:]}}
            )


def print_report(report: dict[str, Any]) -> None:
    print(
        "MemTrust LoCoMo: retrieval-graded accuracy (not generated-answer QA accuracy)"
    )
    for backend, result in report["backends"].items():
        accuracy = result["non_adversarial_accuracy"]
        score = f"{accuracy:.2%}" if accuracy is not None else "not measured"
        print(
            f"{backend}: {result['status']}; graded "
            f"{result['n_graded']}/{result['n_eligible']}; non-adversarial={score}"
        )


def run(args: argparse.Namespace) -> int:
    from memtrust.evals.locomo import load_exclude_question_ids

    names = [name.strip() for name in args.backends.split(",")]
    if (
        not names
        or len(set(names)) != len(names)
        or any(name not in BACKENDS for name in names)
    ):
        raise ValueError("--backends must contain unique names from openviking,mem0")
    if not os.environ.get("MEMTRUST_JUDGE_API_KEY"):
        raise ValueError(
            "Set MEMTRUST_JUDGE_API_KEY; ungraded runs are not successful validation"
        )
    configs = {}
    for name in names:
        path = getattr(args, f"{name}_config")
        if path is None:
            raise ValueError(f"--{name}-config is required for {name}")
        configs[name] = (path.resolve(), load_config(path))
    dataset = normalize(args.dataset, args.max_conversations, args.max_questions)
    excluded = load_exclude_question_ids(args.exclude) if args.exclude else set()
    all_ids = {
        qa["question_id"] for conv in dataset["conversations"] for qa in conv["qa"]
    }
    if unknown := excluded - all_ids:
        raise ValueError(
            f"Exclusion IDs not present in the selected dataset: {sorted(unknown)}"
        )
    if not all_ids - excluded:
        raise ValueError("Every selected question is excluded; nothing to grade")

    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / "dataset.json", dataset)
    if args.exclude:
        write_json(output / "excluded.json", sorted(excluded))
    manifest = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "metric": "memtrust_retrieval_graded_accuracy",
        "memtrust_revision": MEMTRUST_REVISION,
        "versions": package_versions(),
        "dataset_source": str(args.dataset.resolve()),
        "dataset_sha256": checksum(args.dataset),
        "normalized_sha256": checksum(output / "dataset.json"),
        "official_pinned_dataset": checksum(args.dataset) == LOCOMO_SHA256,
        "ingestion": "one timestamped transcript per original session",
        "modalities": "text and supplied blip_caption; no image fetching",
        "top_k": args.top_k,
        "timeout_seconds": args.timeout,
        "worker_timeout_seconds": args.worker_timeout,
        "max_conversations": args.max_conversations,
        "max_questions_per_conversation": args.max_questions,
        "judge": {
            "model": os.environ.get("MEMTRUST_JUDGE_MODEL", "deepseek-chat"),
            "base_url": os.environ.get(
                "MEMTRUST_JUDGE_BASE_URL", "https://api.deepseek.com"
            ),
        },
        "configs": {
            name: {"sha256": checksum(path), "models": model_settings(config, name)}
            for name, (path, config) in configs.items()
        },
        "excluded_question_ids": sorted(excluded),
        "category_counts": dict(
            Counter(
                qa["category"] for conv in dataset["conversations"] for qa in conv["qa"]
            )
        ),
    }
    write_json(output / "manifest.json", manifest)
    fixtures = output / "inputs"
    fixtures.mkdir()
    for index, conversation in enumerate(dataset["conversations"]):
        write_json(fixtures / f"{index}.json", {"conversations": [conversation]})
    report: dict[str, Any] = {"manifest": manifest, "backends": {}}
    for name in names:
        cases: list[dict[str, Any]] = []
        failures = []
        cost = 0.0
        for index, conversation in enumerate(dataset["conversations"]):
            work_dir = output / name / str(index)
            work_dir.mkdir(parents=True)
            if all(qa["question_id"] in excluded for qa in conversation["qa"]):
                skipped = error_cases(conversation, None, excluded)
                cases.extend(skipped)
                write_json(
                    work_dir / "result.json",
                    {
                        **summarize(skipped),
                        "status": "excluded",
                        "cases": skipped,
                        "trace": [],
                        "judge_estimated_cost_usd": 0.0,
                    },
                )
                continue
            command = [
                sys.executable,
                "-m",
                "data_agent_memtrust",
                "_worker",
                "--backend",
                name,
                "--fixture",
                str(fixtures / f"{index}.json"),
                "--work-dir",
                str(work_dir),
                "--top-k",
                str(args.top_k),
                "--timeout",
                str(args.timeout),
            ]
            if args.exclude:
                command.extend(["--exclude", str(output / "excluded.json")])
            print(
                f"{name}: conversation {index + 1}/{len(dataset['conversations'])}",
                flush=True,
            )
            error = None
            with (work_dir / "worker.log").open("w", encoding="utf-8") as log:
                try:
                    completed = subprocess.run(
                        command,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        input=json.dumps(configs[name][1]),
                        text=True,
                        timeout=args.worker_timeout,
                        check=False,
                    )
                except subprocess.TimeoutExpired:
                    error = f"Worker exceeded {args.worker_timeout}s; see {work_dir / 'worker.log'}"
                else:
                    if completed.returncode:
                        error = f"Worker exited {completed.returncode}; see {work_dir / 'worker.log'}"
            result_path = work_dir / "result.json"
            if result_path.exists():
                result = json.loads(result_path.read_text(encoding="utf-8"))
                cases.extend(result["cases"])
                cost += result["judge_estimated_cost_usd"]
            else:
                error = (
                    error or f"Worker produced no result; see {work_dir / 'worker.log'}"
                )
                cases.extend(error_cases(conversation, error, excluded))
            if error:
                failures.append(error)
        report["backends"][name] = {
            **summarize(cases),
            "cases": cases,
            "worker_failures": failures,
            "judge_estimated_cost_usd": round(cost, 6),
        }
        if failures:
            report["backends"][name]["status"] = "incomplete"
        save_reports(output, report)
    print_report(report)
    print(f"Artifacts: {output}")
    return (
        0 if all(r["status"] == "complete" for r in report["backends"].values()) else 1
    )


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be positive")
    return number


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MemTrust LoCoMo local verification")
    commands = parser.add_subparsers(
        dest="command",
        required=True,
        metavar="{download,prepare,run,report}",
    )
    download = commands.add_parser(
        "download", help="Download the pinned official LoCoMo dataset"
    )
    download.add_argument("--output", type=Path, required=True)
    prepare = commands.add_parser(
        "prepare", help="Validate and convert official LoCoMo, offline"
    )
    prepare.add_argument("--dataset", type=Path, required=True)
    prepare.add_argument("--output", type=Path, required=True)
    run_parser = commands.add_parser("run", help="Run both local memory backends")
    run_parser.add_argument("--dataset", type=Path, required=True)
    run_parser.add_argument("--output-dir", type=Path, required=True)
    run_parser.add_argument("--backends", default="openviking,mem0")
    run_parser.add_argument("--openviking-config", type=Path)
    run_parser.add_argument("--mem0-config", type=Path)
    run_parser.add_argument("--exclude", type=Path)
    run_parser.add_argument("--top-k", type=positive_int, default=5)
    run_parser.add_argument("--timeout", type=positive_int, default=600)
    run_parser.add_argument("--worker-timeout", type=positive_int, default=7200)
    for command in (prepare, run_parser):
        command.add_argument("--max-conversations", type=positive_int)
        command.add_argument("--max-questions", type=positive_int)
    report_parser = commands.add_parser(
        "report", help="Print an existing report without model calls"
    )
    report_parser.add_argument("path", type=Path)
    worker_parser = commands.add_parser("_worker")
    worker_parser.add_argument("--backend", choices=BACKENDS, required=True)
    for option in ("fixture", "work-dir"):
        worker_parser.add_argument(f"--{option}", type=Path, required=True)
    worker_parser.add_argument("--exclude", type=Path)
    worker_parser.add_argument("--top-k", type=positive_int, required=True)
    worker_parser.add_argument("--timeout", type=positive_int, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "download":
            if args.output.exists():
                raise ValueError(f"Refusing to overwrite {args.output}")
            with urlopen(LOCOMO_URL, timeout=120) as response:
                content = response.read()
            if hashlib.sha256(content).hexdigest() != LOCOMO_SHA256:
                raise ValueError("LoCoMo checksum mismatch; dataset was not saved")
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("xb") as stream:
                stream.write(content)
            write_json(
                args.output.with_suffix(".source.json"),
                {
                    "url": LOCOMO_URL,
                    "revision": LOCOMO_REVISION,
                    "sha256": LOCOMO_SHA256,
                },
            )
            print(f"Downloaded official LoCoMo: {args.output}")
            return 0
        if args.command == "prepare":
            if args.output.exists():
                raise ValueError(f"Refusing to overwrite {args.output}")
            data = normalize(args.dataset, args.max_conversations, args.max_questions)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            write_json(args.output, data)
            print(f"Prepared {len(data['conversations'])} conversations: {args.output}")
            return 0
        if args.command == "run":
            return run(args)
        if args.command == "report":
            print_report(json.loads(args.path.read_text(encoding="utf-8")))
            return 0
        return worker(args)
    except (OSError, ValueError, ImportError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
