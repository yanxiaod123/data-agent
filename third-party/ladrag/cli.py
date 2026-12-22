from __future__ import annotations

import argparse
import json

from .pipeline import LADRAG


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest a PDF and run LAD-RAG retrieval.")
    parser.add_argument("pdf")
    parser.add_argument("question")
    parser.add_argument("--limit", type=int, default=8)
    parser.add_argument("--artifact-root", help="Enable resumable offline ingestion and write artifacts here")
    args = parser.parse_args()
    rag = LADRAG()
    document = rag.ingest_offline(args.pdf, args.artifact_root) if args.artifact_root else rag.ingest(args.pdf)
    result = LADRAG.retrieve(document, args.question, args.limit)
    print(json.dumps({"evidence_node_ids": result.object_ids, "trace": result.trace}, indent=2))
