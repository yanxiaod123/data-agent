"""Resumable and auditable offline data preparation for LAD-RAG."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .extractors import PerPageExtractor
from .graph import DocumentGraphBuilder
from .index import TfidfNodeIndex
from .memory import WorkingMemoryUpdater
from .relations import RelationExtractor
from .types import DocumentElement, DocumentRelation, IngestedDocument, WorkingMemory


@dataclass(frozen=True)
class OfflineIngestionConfig:
    artifact_root: Path
    render_dpi: int = 300
    render_pages: bool = True
    overwrite: bool = False


class OfflineIngestor:
    """Build durable per-document artifacts, resuming from completed pages by default."""
    def __init__(
        self, extractor: PerPageExtractor, config: OfflineIngestionConfig,
        memory_updater: WorkingMemoryUpdater | None = None,
        relation_extractor: RelationExtractor | None = None,
    ) -> None:
        self.extractor, self.config = extractor, config
        self.memory_updater = memory_updater or WorkingMemoryUpdater()
        self.relation_extractor = relation_extractor or RelationExtractor()

    def ingest(self, pdf_path: str | Path, document_id: str | None = None) -> IngestedDocument:
        pdf = Path(pdf_path)
        document_id = document_id or pdf.stem
        root = self.config.artifact_root / document_id
        pages_dir = root / "pages"
        pages_dir.mkdir(parents=True, exist_ok=True)
        page_count = self._page_count(pdf)
        memory = self._load_memory(root)
        all_elements: list[DocumentElement] = []
        all_relations: list[DocumentRelation] = []
        previous: list[DocumentElement] = []
        for page_number in range(1, page_count + 1):
            elements_path = pages_dir / f"page_{page_number:04d}.elements.json"
            relations_path = pages_dir / f"page_{page_number:04d}.relations.json"
            memory_path = pages_dir / f"page_{page_number:04d}.memory.json"
            if elements_path.exists() and relations_path.exists() and memory_path.exists() and not self.config.overwrite:
                elements = self._read_elements(elements_path)
                relations = self._read_relations(relations_path)
                memory = WorkingMemory.from_dict(self._read_json(memory_path))
            else:
                if self.config.render_pages:
                    self._render_page(pdf, pages_dir / f"page_{page_number:04d}.png", page_number)
                before = WorkingMemory.from_dict(memory.as_dict())
                elements = self.extractor.extract_page(pdf, document_id, page_number)
                self._validate_page(elements, document_id, page_number)
                relations = self.relation_extractor.extract(elements, before, previous)
                memory = self.memory_updater.update(memory, elements)
                self._write_json(elements_path, [element.as_dict() for element in elements])
                self._write_json(relations_path, [relation.as_dict() for relation in relations])
                self._write_json(memory_path, memory.as_dict())
            all_elements.extend(elements)
            all_relations.extend(relations)
            previous = elements
        graph = DocumentGraphBuilder().build(all_elements, all_relations)
        self._write_json(root / "document_graph.json", self._graph_payload(graph))
        self._write_json(root / "working_memory.json", memory.as_dict())
        self._write_json(root / "manifest.json", {
            "document_id": document_id, "source_pdf": str(pdf.resolve()),
            "source_sha256": self._sha256(pdf), "page_count": page_count,
            "render_dpi": self.config.render_dpi, "element_count": len(all_elements),
            "relation_count": len(all_relations), "schema_version": 1,
        })
        return IngestedDocument(document_id, graph, TfidfNodeIndex(all_elements))

    @staticmethod
    def _page_count(pdf: Path) -> int:
        try:
            import fitz  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError("Install the PDF extra: pip install -e '.[pdf]'") from exc
        with fitz.open(pdf) as document:
            return len(document)

    def _render_page(self, pdf: Path, output: Path, page_number: int) -> None:
        """Persist the exact 300-DPI-style input used by a visual extractor."""
        if output.exists() and not self.config.overwrite:
            return
        try:
            import fitz  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError("Install the PDF extra: pip install -e '.[pdf]'") from exc
        scale = self.config.render_dpi / 72
        with fitz.open(pdf) as document:
            pixmap = document[page_number - 1].get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            temporary = output.with_suffix(".tmp.png")
            pixmap.save(str(temporary))
            temporary.replace(output)

    def _load_memory(self, root: Path) -> WorkingMemory:
        path = root / "working_memory.json"
        return WorkingMemory.from_dict(self._read_json(path)) if path.exists() else WorkingMemory()

    @staticmethod
    def _validate_page(elements: list[DocumentElement], document_id: str, page_number: int) -> None:
        prefix = f"{document_id}/page_{page_number}-obj_"
        ids = [element.object_id for element in elements]
        if len(ids) != len(set(ids)) or any(not item.startswith(prefix) for item in ids):
            raise ValueError(f"Invalid or duplicate object IDs on page {page_number}")
        if any(element.page_number != page_number for element in elements):
            raise ValueError(f"Element page number mismatch on page {page_number}")

    @staticmethod
    def _graph_payload(graph: Any) -> dict[str, Any]:
        return {"nodes": [{"id": node_id, **data} for node_id, data in graph.nodes(data=True)],
                "edges": [{"source": source, "target": target, **data} for source, target, data in graph.edges(data=True)]}

    @staticmethod
    def _sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _write_json(path: Path, payload: Any) -> None:
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(path)

    @staticmethod
    def _read_json(path: Path) -> Any:
        return json.loads(path.read_text(encoding="utf-8"))

    def _read_elements(self, path: Path) -> list[DocumentElement]:
        return [DocumentElement.from_dict(item) for item in self._read_json(path)]

    def _read_relations(self, path: Path) -> list[DocumentRelation]:
        return [DocumentRelation(**item) for item in self._read_json(path)]
