"""Vector DB: a small SQLite stand-in for Qdrant.

Two rules from the design are kept exactly:
- the access filter runs inside the search, before ranking, so a chunk the employee may not read never leaves here;
- the index is bound to one embedding model, so vectors from two models can never be mixed.
"""
import sqlite3
import threading
from array import array

from .text import tokens

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    doc_id TEXT PRIMARY KEY, version_hash TEXT, title TEXT, owner TEXT, effective_date TEXT,
    status TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS chunks (
    point_id TEXT PRIMARY KEY, chunk_id TEXT, doc_id TEXT, version_hash TEXT, title TEXT, section TEXT,
    owner TEXT, text TEXT, access TEXT, lang TEXT, embed_model TEXT, vector BLOB);
CREATE VIRTUAL TABLE IF NOT EXISTS keyword_index USING fts5 (point_id UNINDEXED, words);
"""


class VectorDB:
    def __init__(self, path, embed_model):
        self.embed_model = embed_model
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    # --- written by the Ingestion Service only ---

    def documents(self):
        with self.lock:
            return {row["doc_id"]: dict(row) for row in self.db.execute("SELECT * FROM documents")}

    def publish(self, document, chunks, vectors):
        """Add the new version first, then remove the old one, so there is never a moment with no answer."""
        with self.lock, self.db:
            for chunk, vector in zip(chunks, vectors):
                point_id = f"{chunk['chunk_id']}@{document['version_hash']}"
                self.db.execute(
                    "INSERT OR REPLACE INTO chunks VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (point_id, chunk["chunk_id"], document["doc_id"], document["version_hash"], document["title"],
                     chunk["section"], document["owner"], chunk["text"], "|" + "|".join(document["access"]) + "|",
                     document["lang"], self.embed_model, array("f", vector).tobytes()))
                self.db.execute("INSERT INTO keyword_index VALUES (?,?)", (point_id, " ".join(tokens(chunk["search_text"]))))
            self._remove(document["doc_id"], keep=document["version_hash"])
            self._save(document, "indexed", "")

    def hold_for_review(self, document, reason):
        """Any earlier, already approved version stays searchable."""
        with self.lock, self.db:
            self._save(document, "human review", reason)

    def delete(self, doc_id):
        with self.lock, self.db:
            self._remove(doc_id, keep=None)
            self.db.execute("DELETE FROM documents WHERE doc_id = ?", (doc_id,))

    def _save(self, document, status, reason):
        self.db.execute("INSERT OR REPLACE INTO documents VALUES (?,?,?,?,?,?,?)",
                        (document["doc_id"], document["version_hash"], document["title"], document["owner"],
                         document["effective_date"], status, reason))

    def _remove(self, doc_id, keep):
        old = [row[0] for row in self.db.execute(
            "SELECT point_id FROM chunks WHERE doc_id = ? AND version_hash IS NOT ?", (doc_id, keep))]
        for point_id in old:
            self.db.execute("DELETE FROM chunks WHERE point_id = ?", (point_id,))
            self.db.execute("DELETE FROM keyword_index WHERE point_id = ?", (point_id,))

    # --- read by the Query (RAG) Service only ---

    def allowed_chunks(self, role):
        with self.lock:
            rows = self.db.execute("SELECT * FROM chunks WHERE access LIKE ?", (f"%|{role}|%",)).fetchall()
        return {row["point_id"]: dict(row) for row in rows}

    def search(self, query_vector, query_words, role, limit, mode="hybrid", rrf_k=60):
        """Dense search and keyword search, merged with reciprocal rank fusion: score = sum of 1 / (k + rank)."""
        allowed = self.allowed_chunks(role)
        dense, sparse = [], []
        if mode in ("hybrid", "dense") and query_vector:
            for chunk in allowed.values():
                if chunk["embed_model"] != self.embed_model:
                    raise ValueError("The index was built with a different embedding model")
                vector = array("f")
                vector.frombytes(chunk["vector"])
                chunk["similarity"] = sum(a * b for a, b in zip(query_vector, vector))
            dense = sorted(allowed, key=lambda point: -allowed[point]["similarity"])[:limit]
        if mode in ("hybrid", "sparse") and query_words:
            match = " OR ".join(f'"{word}"' for word in dict.fromkeys(query_words))
            with self.lock:
                rows = self.db.execute("SELECT point_id FROM keyword_index WHERE words MATCH ? ORDER BY bm25(keyword_index)",
                                       (match,)).fetchall()
            sparse = [row[0] for row in rows if row[0] in allowed][:limit]

        scores = {}
        for ranking in (dense, sparse):
            for rank, point in enumerate(ranking, start=1):
                scores[point] = scores.get(point, 0.0) + 1.0 / (rrf_k + rank)
        results = []
        for point in sorted(scores, key=scores.get, reverse=True)[:limit]:
            results.append({**allowed[point],
                            "dense_rank": dense.index(point) + 1 if point in dense else None,
                            "sparse_rank": sparse.index(point) + 1 if point in sparse else None,
                            "rrf_score": scores[point]})
        return results
