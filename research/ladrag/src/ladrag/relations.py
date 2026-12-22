"""Offline relation inference with a simple, inspectable baseline."""
from __future__ import annotations

from .types import DocumentElement, DocumentRelation, WorkingMemory


class RelationExtractor:
    def extract(
        self, elements: list[DocumentElement], memory_before_page: WorkingMemory,
        previous_page_elements: list[DocumentElement],
    ) -> list[DocumentRelation]:
        relations: list[DocumentRelation] = []
        section = memory_before_page.section_queue[-1] if memory_before_page.section_queue else None
        for element in elements:
            if section and element.type not in {"title", "section_header"}:
                relations.append(DocumentRelation(element.object_id, section["object_id"], "is_part_of_section"))
        if previous_page_elements and elements:
            relations.append(DocumentRelation(
                elements[0].object_id, previous_page_elements[-1].object_id,
                "continues", confidence=0.5,
            ))
        return relations
