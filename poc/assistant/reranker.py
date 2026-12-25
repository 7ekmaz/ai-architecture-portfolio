"""Reranker: scores each candidate against the question from 0 to 1.

The target design uses a multilingual cross-encoder. This stand-in measures how much of the question's
information a chunk covers: rare words count more, and a word no document contains lowers every score.
That is what lets the assistant say "I don't know".
"""
import math

from .text import tokens


def rerank(question, candidates, allowed_chunks, top_n):
    words = set(tokens(question))
    documents = [set(tokens(f"{c['doc_id']} {c['title']} {c['section']} {c['text']}")) for c in allowed_chunks]

    def rarity(word):
        return math.log((len(documents) + 1) / (sum(word in document for document in documents) + 0.5))

    weights = {word: max(rarity(word), 0.05) for word in words}
    total = sum(weights.values()) or 1.0
    for candidate in candidates:
        covered = set(tokens(f"{candidate['doc_id']} {candidate['title']} {candidate['section']} {candidate['text']}"))
        candidate["rerank_score"] = round(sum(w for word, w in weights.items() if word in covered) / total, 3)
    return sorted(candidates, key=lambda c: (-c["rerank_score"], -c["rrf_score"]))[:top_n]
