"""Embedding Service: one pinned model for documents and for questions.

The target design pins BGE-M3. "hash-embedder@v1" is a small stand-in that needs no download: it hashes words
and three-letter pieces into 512 numbers, so texts that share words get similar vectors.
"""
import math
import zlib

from .text import tokens


class EmbeddingService:
    def __init__(self, config):
        self.model = config["embedding"]["model"]

    def embed(self, texts):
        return [self._hash(text) for text in texts]

    @staticmethod
    def _hash(text, size=512):
        vector = [0.0] * size
        for word in tokens(text):
            pieces = [(word, 1.0)] + [(f"#{word}#"[i:i + 3], 0.4) for i in range(len(word))]
            for piece, weight in pieces:
                code = zlib.crc32(piece.encode("utf-8"))
                vector[code % size] += weight if code & 0x10000 else -weight
        length = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / length for value in vector]
