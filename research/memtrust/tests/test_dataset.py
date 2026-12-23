import json

import pytest
from memtrust.evals.locomo import load_dataset

from data_agent_memtrust.dataset import CATEGORIES, UNANSWERABLE, normalize


def test_official_shape_is_accepted_by_real_memtrust(official_dataset, tmp_path):
    data = normalize(official_dataset)
    target = tmp_path / "normalized.json"
    target.write_text(json.dumps(data), encoding="utf-8")
    conversation = load_dataset(target)[0]
    assert conversation["conversation_id"] == "sample-a"
    first = conversation["session_1"][0]
    assert first["speaker"] == "session_1 (10:00 am on 1 May, 2023)"
    assert "[D1:1] Alice: I live in Paris." in first["text"]
    assert "Image caption: A red bicycle" in first["text"]
    assert conversation["session_2"][0]["speaker"].startswith("session_10")
    assert conversation["qa"][1]["answer"] == "2023"
    assert conversation["qa"][2]["answer"] == UNANSWERABLE
    assert conversation["qa"][2]["category"] == "adversarial"
    assert conversation["qa"][2]["question_id"] == "sample-a::2"
    serialized = json.dumps(data)
    for leaked in (
        "SECRET_DISTRACTOR",
        "SECRET_SUMMARY",
        "SECRET_OBSERVATION",
        "img_url",
    ):
        assert leaked not in serialized
    assert CATEGORIES == {
        1: "multi-hop",
        2: "temporal",
        3: "open-domain",
        4: "single-hop",
        5: "adversarial",
    }


def test_question_limit_preserves_all_history_and_stable_ids(official_dataset):
    conversation = normalize(official_dataset, 1, 1)["conversations"][0]
    assert "session_2" in conversation
    assert len(conversation["qa"]) == 1
    assert conversation["qa"][0]["question_id"] == "sample-a::0"


@pytest.mark.parametrize(
    "kind", ["empty", "wrong_shape", "duplicate", "bad_qa", "bad_turn"]
)
def test_malformed_dataset_fails_explicitly(official_dataset, kind):
    data = json.loads(official_dataset.read_text())
    if kind == "empty":
        data = []
    elif kind == "wrong_shape":
        data = {"conversations": data}
    elif kind == "duplicate":
        data.append(data[0])
    elif kind == "bad_qa":
        data[0]["qa"][0]["category"] = 99
    else:
        del data[0]["conversation"]["session_1"][0]["text"]
    official_dataset.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        normalize(official_dataset)
