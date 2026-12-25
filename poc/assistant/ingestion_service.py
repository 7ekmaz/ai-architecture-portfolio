"""Ingestion Service (offline path): sync -> parse -> scan -> chunk -> embed -> publish.

Nobody waits for this path. It runs when a document changes and once a night.
"""
import hashlib
import re
from collections import Counter

from .safeguards import find_injection, find_pii

HEADING = re.compile(r"^## (\d+)\. (.+)$", re.MULTILINE)
MAX_WORDS = 220            # about 300 tokens
OVERLAP = 0.15


def parse(path):
    raw = path.read_text(encoding="utf-8")
    _, header, body = raw.split("---\n", 2)
    document = dict(line.split(": ", 1) for line in header.strip().splitlines())
    document["access"] = [role.strip() for role in document["access"].split(",")]
    document["body"] = body.strip()
    document["version_hash"] = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
    return document


def chunk(document):
    """One chunk per numbered section. A long section is split, with 15% overlap between the pieces."""
    pieces = HEADING.split(document["body"])[1:]
    chunks = []
    for number, heading, text in zip(pieces[0::3], pieces[1::3], pieces[2::3]):
        words = text.split()
        step = int(MAX_WORDS * (1 - OVERLAP))
        parts = [" ".join(words[i:i + MAX_WORDS]) for i in range(0, max(len(words) - int(MAX_WORDS * OVERLAP), 1), step)]
        for index, part in enumerate(parts):
            suffix = f".{index + 1}" if len(parts) > 1 else ""
            chunks.append({
                "chunk_id": f"{document['doc_id']}#{number}{suffix}",
                "section": f"§{number} {heading.strip()}",
                "text": part,
                "search_text": f"{document['doc_id']} {document['title']}. {heading.strip()}. {part}",
            })
    return chunks


class IngestionService:
    def __init__(self, config, embedding_service, vector_db):
        self.patterns = config["guardrails"]["injection_patterns"]
        self.embedding_service = embedding_service
        self.vector_db = vector_db

    def sync(self, folder):
        known = self.vector_db.documents()
        report, seen = Counter(), set()
        for path in sorted(folder.glob("*.md")):
            document = parse(path)
            doc_id = document["doc_id"]
            seen.add(doc_id)
            if doc_id in known and known[doc_id]["version_hash"] == document["version_hash"]:
                report["unchanged"] += 1
                continue
            problem = self._scan(document)
            if problem:
                self.vector_db.hold_for_review(document, problem)
                report["held for human review"] += 1
                continue
            chunks = chunk(document)
            vectors = self.embedding_service.embed([item["search_text"] for item in chunks])
            self.vector_db.publish(document, chunks, vectors)
            report["updated" if doc_id in known else "added"] += 1
            report["chunks written"] += len(chunks)
        for doc_id in set(known) - seen:                # the nightly reconciliation
            self.vector_db.delete(doc_id)
            report["deleted"] += 1
        return dict(report)

    def _scan(self, document):
        if find_injection(document["body"], self.patterns):
            return "contains text that tries to instruct the model"
        kinds = find_pii(document["body"])
        return f"contains personal data: {', '.join(kinds)}" if kinds else None
