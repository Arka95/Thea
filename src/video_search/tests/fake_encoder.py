"""Deterministic text encoder standing in for the semantic model in unit tests.

Related words share one heavily weighted axis per concept, the way a real
sentence-embedding model places "paddling" near "kayaking". Other words fall
into hashed buckets, so texts sharing a word are similar and unrelated texts
score near zero, below the search threshold.
"""

from __future__ import annotations

import zlib

import numpy as np

from video_search.places import words

CONCEPTS = {
    "kayak": {"kayak", "kayaking", "paddling", "paddle", "canoe"},
    "monkey": {"monkey", "macaque", "primate"},
    "food": {"food", "hawker", "satay", "takoyaki", "pho", "noodle", "snack", "seafood", "eating"},
    "temple": {"temple", "shrine", "pagoda", "buddha"},
    "underwater": {"snorkeling", "diving", "underwater", "reef"},
    "night": {"night", "neon"},
}
CONCEPT_WEIGHT = 3.0
BUCKETS = 1024


class FakeEncoder:
    model_id = "fake/concepts@test"
    dimensions = len(CONCEPTS) + BUCKETS

    def __init__(self) -> None:
        self.encoded = 0

    def encode(self, texts: list[str]) -> np.ndarray:
        self.encoded += len(texts)
        rows = np.zeros((len(texts), self.dimensions), dtype=np.float32)
        for row, text in zip(rows, texts):
            for word in words(text):
                stem = word[:-1] if word.endswith("s") and len(word) > 3 else word
                axes = [i for i, group in enumerate(CONCEPTS.values()) if {word, stem} & group]
                for axis in axes:
                    row[axis] += CONCEPT_WEIGHT
                if not axes:
                    row[len(CONCEPTS) + zlib.crc32(stem.encode()) % BUCKETS] += 1.0
        norms = np.linalg.norm(rows, axis=1, keepdims=True)
        return rows / np.clip(norms, 1e-12, None)
