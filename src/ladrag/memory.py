"""Deterministic working-memory updates; replaceable with the paper's LVLM prompt."""
from __future__ import annotations

import re

from .types import DocumentElement, WorkingMemory


class WorkingMemoryUpdater:
    def update(self, memory: WorkingMemory, elements: list[DocumentElement]) -> WorkingMemory:
        updated = WorkingMemory.from_dict(memory.as_dict())
        headings = [element for element in elements if element.type in {"title", "section_header"}]
        for heading in headings:
            level = self._heading_level(heading.content)
            entry = {"text": heading.content, "object_id": heading.object_id}
            if level is None:
                updated.section_queue = [entry]
            else:
                updated.section_queue = updated.section_queue[: level - 1] + [entry]
        topics = [element.title_or_heading or element.summary for element in elements if element.type in {"title", "section_header"}]
        updated.semantic_topics = (updated.semantic_topics + topics)[-20:]
        for element in elements:
            if element.type in {"figure", "table"}:
                updated.unresolved_objects.append({"object_id": element.object_id, "type": element.type})
        updated.unresolved_objects = updated.unresolved_objects[-50:]
        return updated

    @staticmethod
    def _heading_level(text: str) -> int | None:
        match = re.match(r"^\s*(\d+(?:\.\d+)*)\b", text)
        return len(match.group(1).split(".")) if match else None
