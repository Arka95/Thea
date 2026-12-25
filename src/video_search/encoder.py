"""Local text encoder for semantic search: a pinned sentence-embedding model run with ONNX.

The model turns catalogue text and queries into vectors whose cosine similarity
reflects meaning, so "paddling" finds a video described as "Kayaking ...".
Files download once into ``DATA_DIR/models`` and are verified by SHA-256.
"""

from __future__ import annotations

import hashlib
import logging
import os
import urllib.request
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from utils.settings import get_models_dir

logger = logging.getLogger("thea")

BATCH_SIZE = 64
_DOWNLOAD_TIMEOUT_SEC = 60


@dataclass(frozen=True)
class ModelSpec:
    repo: str
    revision: str
    # local file name -> (repository path, SHA-256)
    files: dict[str, tuple[str, str]]
    dimensions: int
    max_tokens: int


MODELS = {
    "all-MiniLM-L6-v2": ModelSpec(
        repo="sentence-transformers/all-MiniLM-L6-v2",
        revision="1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
        files={
            "model.onnx": (
                "onnx/model.onnx",
                "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452",
            ),
            "tokenizer.json": (
                "tokenizer.json",
                "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
            ),
        },
        dimensions=384,
        max_tokens=256,
    ),
}


class TextEncoder:
    """Encode texts into L2-normalized float32 vectors with mean pooling."""

    def __init__(self, name: str, directory: Path, spec: ModelSpec) -> None:
        import onnxruntime
        from tokenizers import Tokenizer

        self.model_id = f"{spec.repo}@{spec.revision[:12]}"
        self.name = name
        self.dimensions = spec.dimensions
        self._tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self._tokenizer.enable_truncation(max_length=spec.max_tokens)
        self._tokenizer.enable_padding()
        self._session = onnxruntime.InferenceSession(
            str(directory / "model.onnx"), providers=["CPUExecutionProvider"]
        )
        self._inputs = {item.name for item in self._session.get_inputs()}

    def encode(self, texts: list[str]) -> np.ndarray:
        batches = [
            self._encode_batch(texts[start : start + BATCH_SIZE])
            for start in range(0, len(texts), BATCH_SIZE)
        ]
        if not batches:
            return np.zeros((0, self.dimensions), dtype=np.float32)
        return np.concatenate(batches)

    def _encode_batch(self, texts: list[str]) -> np.ndarray:
        encodings = self._tokenizer.encode_batch(texts)
        mask = np.array([item.attention_mask for item in encodings], dtype=np.int64)
        feed = {
            "input_ids": np.array([item.ids for item in encodings], dtype=np.int64),
            "attention_mask": mask,
            "token_type_ids": np.array([item.type_ids for item in encodings], dtype=np.int64),
        }
        hidden = self._session.run(None, {k: v for k, v in feed.items() if k in self._inputs})[0]
        weights = mask[..., None].astype(np.float32)
        pooled = (hidden * weights).sum(axis=1) / np.clip(weights.sum(axis=1), 1e-9, None)
        norms = np.linalg.norm(pooled, axis=1, keepdims=True)
        return (pooled / np.clip(norms, 1e-12, None)).astype(np.float32)


@lru_cache(maxsize=2)
def load_encoder(name: str) -> TextEncoder:
    """Return the named encoder, downloading and verifying its files on first use.

    Raises ImportError when the ``search`` extra is missing and LookupError for an
    unknown model name.
    """
    spec = MODELS.get(name)
    if spec is None:
        raise LookupError(f"Unknown search model {name!r}; choose one of: {', '.join(MODELS)}.")
    directory = Path(get_models_dir()) / name
    for local, (remote, sha256) in spec.files.items():
        _ensure_file(directory / local, spec, remote, sha256)
    try:
        return TextEncoder(name, directory, spec)
    except ImportError as error:
        raise ImportError(
            "Semantic search needs the search extra: pip install -e .[search]"
        ) from error


def _ensure_file(target: Path, spec: ModelSpec, remote: str, sha256: str) -> None:
    if target.is_file():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://huggingface.co/{spec.repo}/resolve/{spec.revision}/{remote}"
    partial = target.with_name(target.name + ".part")
    logger.info("Downloading search model file %s", url)
    digest = hashlib.sha256()
    with (
        urllib.request.urlopen(url, timeout=_DOWNLOAD_TIMEOUT_SEC) as response,
        partial.open("wb") as handle,
    ):
        for chunk in iter(lambda: response.read(1 << 20), b""):
            digest.update(chunk)
            handle.write(chunk)
    if digest.hexdigest() != sha256:
        partial.unlink(missing_ok=True)
        raise OSError(f"Checksum mismatch for {url}; the download was discarded.")
    os.replace(partial, target)
