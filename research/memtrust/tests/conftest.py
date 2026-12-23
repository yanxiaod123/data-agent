import json

import pytest


@pytest.fixture
def official_dataset(tmp_path):
    samples = [
        {
            "sample_id": "sample-a",
            "conversation": {
                "speaker_a": "Alice",
                "speaker_b": "Bob",
                "session_10_date_time": "12:00 pm on 10 May, 2023",
                "session_10": [
                    {"speaker": "Bob", "dia_id": "D10:1", "text": "I visited Alice."}
                ],
                "session_1_date_time": "10:00 am on 1 May, 2023",
                "session_1": [
                    {"speaker": "Alice", "dia_id": "D1:1", "text": "I live in Paris."},
                    {
                        "speaker": "Bob",
                        "dia_id": "D1:2",
                        "text": "Here is a picture.",
                        "blip_caption": "A red bicycle",
                        "img_url": "https://invalid/image.png",
                    },
                ],
            },
            "qa": [
                {
                    "question": "Where does Alice live?",
                    "answer": "Paris",
                    "category": 4,
                    "evidence": ["D1:1"],
                },
                {"question": "What year?", "answer": 2023, "category": 2},
                {
                    "question": "What is Alice's dog named?",
                    "category": 5,
                    "adversarial_answer": "SECRET_DISTRACTOR",
                },
            ],
            "session_summary": "SECRET_SUMMARY",
            "observation": "SECRET_OBSERVATION",
        }
    ]
    path = tmp_path / "locomo.json"
    path.write_text(json.dumps(samples), encoding="utf-8")
    return path
