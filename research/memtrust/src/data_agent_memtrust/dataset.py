from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

CATEGORIES = {
    1: "multi-hop",
    2: "temporal",
    3: "open-domain",
    4: "single-hop",
    5: "adversarial",
}
UNANSWERABLE = "This question cannot be answered from the conversation."


def nonempty_text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    return value


def normalize(
    source: Path,
    max_conversations: int | None = None,
    max_questions: int | None = None,
) -> dict[str, Any]:
    for label, limit in (
        ("max_conversations", max_conversations),
        ("max_questions", max_questions),
    ):
        if limit is not None and limit < 1:
            raise ValueError(f"{label} must be positive")
    samples = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(samples, list) or not samples:
        raise ValueError(
            "Expected the official, non-empty LoCoMo top-level sample list"
        )
    conversations = []
    seen = set()
    for sample in samples[:max_conversations]:
        if not isinstance(sample, dict):
            raise ValueError("Each LoCoMo sample must be an object")
        conv_id = nonempty_text(sample.get("sample_id"), "sample_id")
        if conv_id in seen:
            raise ValueError(f"Duplicate sample_id: {conv_id}")
        seen.add(conv_id)
        history = sample.get("conversation")
        if not isinstance(history, dict):
            raise ValueError(f"{conv_id}: conversation must be an object")
        keys = sorted(
            (key for key in history if re.fullmatch(r"session_[1-9]\d*", key)),
            key=lambda key: int(key.split("_")[1]),
        )
        if not keys:
            raise ValueError(f"{conv_id}: no sessions")
        converted: dict[str, Any] = {"conversation_id": conv_id}
        for index, key in enumerate(keys, 1):
            turns = history[key]
            if not isinstance(turns, list) or not turns:
                raise ValueError(f"{conv_id}/{key}: session must be a non-empty list")
            date = nonempty_text(
                history.get(f"{key}_date_time"), f"{conv_id}/{key} date"
            )
            lines = []
            for turn in turns:
                if not isinstance(turn, dict):
                    raise ValueError(f"{conv_id}/{key}: turn must be an object")
                speaker = nonempty_text(turn.get("speaker"), "speaker")
                text = nonempty_text(turn.get("text"), "turn text")
                dia_id = nonempty_text(turn.get("dia_id"), "dia_id")
                caption = turn.get("blip_caption")
                if caption is not None:
                    text += (
                        f" [Image caption: {nonempty_text(caption, 'blip_caption')}]"
                    )
                lines.append(f"[{dia_id}] {speaker}: {text}")
            # One store() call per original session gives both backends identical
            # timestamped input and preserves OpenViking's extraction boundaries.
            converted[f"session_{index}"] = [
                {"speaker": f"{key} ({date})", "text": "\n".join(lines)}
            ]
        questions = sample.get("qa")
        if not isinstance(questions, list) or not questions:
            raise ValueError(f"{conv_id}: qa must be a non-empty list")
        converted["qa"] = []
        for index, qa in enumerate(questions[:max_questions]):
            if not isinstance(qa, dict) or type(qa.get("category")) is not int:
                raise ValueError(f"{conv_id}::{index}: invalid QA category")
            category = qa["category"]
            if category not in CATEGORIES:
                raise ValueError(f"{conv_id}::{index}: unknown QA category {category}")
            answer = qa.get("answer")
            if category == 5:
                # adversarial_answer is a distractor, never the ground truth.
                answer = UNANSWERABLE
            elif isinstance(answer, (int, float)) and not isinstance(answer, bool):
                answer = str(answer)
            elif isinstance(answer, list) and answer:
                answer = "; ".join(
                    nonempty_text(item, "answer item") for item in answer
                )
            converted["qa"].append(
                {
                    "question_id": f"{conv_id}::{index}",
                    "question": nonempty_text(qa.get("question"), "question"),
                    "answer": nonempty_text(answer, f"{conv_id}::{index} answer"),
                    "category": CATEGORIES[category],
                    "evidence": qa.get("evidence", []),
                }
            )
        conversations.append(converted)
    return {
        "_note": (
            "Official LoCoMo converted for MemTrust; session-level ingestion; "
            "text and supplied image captions only; no QA/summary/observation ingestion."
        ),
        "conversations": conversations,
    }
