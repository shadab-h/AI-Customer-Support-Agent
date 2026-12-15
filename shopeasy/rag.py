"""RAG pipeline: chunk policy docs -> embed (fastembed, local ONNX) -> FAISS -> retrieve.

Chunking strategy: the policy docs are short bullet lists where each bullet is one
self-contained rule, so each bullet becomes one chunk. The document title is
prepended ("Return Policy: ...") so a chunk still carries its context when it is
retrieved on its own. Longer free-text paragraphs (if a doc ever has them) are
split on blank lines and capped at ~CHUNK_CHARS characters.
"""
from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass
from pathlib import Path

import faiss
import numpy as np
from fastembed import TextEmbedding

from .config import PROJECT_ROOT, settings

log = logging.getLogger(__name__)
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

CHUNK_CHARS = 500


@dataclass
class Chunk:
    text: str
    source: str  # file name, e.g. "return_policy.md"
    title: str   # document title, e.g. "Return Policy"


def chunk_document(path: Path) -> list[Chunk]:
    lines = [l.rstrip() for l in path.read_text(encoding="utf-8").splitlines()]
    lines = [l for l in lines if l.strip()]
    if not lines:
        return []
    title = lines[0].lstrip("# ").strip()
    chunks: list[Chunk] = []
    buffer = ""
    for line in lines[1:]:
        is_bullet = line.lstrip().startswith(("- ", "* "))
        text = line.lstrip("-* ").strip()
        if is_bullet:
            if buffer:
                chunks.append(Chunk(f"{title}: {buffer}", path.name, title))
                buffer = ""
            chunks.append(Chunk(f"{title}: {text}", path.name, title))
        else:  # free text: accumulate until the size cap
            if len(buffer) + len(text) > CHUNK_CHARS and buffer:
                chunks.append(Chunk(f"{title}: {buffer}", path.name, title))
                buffer = ""
            buffer = f"{buffer} {text}".strip()
    if buffer:
        chunks.append(Chunk(f"{title}: {buffer}", path.name, title))
    return chunks


class PolicyStore:
    """In-memory FAISS index over the policy documents (cosine similarity)."""

    def __init__(self, policies_dir: Path = settings.policies_dir, model_name: str = settings.embedding_model):
        self.embedder = TextEmbedding(model_name=model_name, cache_dir=str(PROJECT_ROOT / ".cache" / "fastembed"))
        self.chunks: list[Chunk] = []
        for path in sorted(policies_dir.glob("*.md")):
            self.chunks.extend(chunk_document(path))
        if not self.chunks:
            raise RuntimeError(f"No policy documents found in {policies_dir}")
        vectors = np.array(list(self.embedder.passage_embed([c.text for c in self.chunks])), dtype="float32")
        faiss.normalize_L2(vectors)
        self.index = faiss.IndexFlatIP(vectors.shape[1])
        self.index.add(vectors)
        log.info("Indexed %d chunks from %s", len(self.chunks), policies_dir)

    def search(self, query: str, k: int = settings.rag_top_k) -> list[dict]:
        q = np.array(list(self.embedder.query_embed([query])), dtype="float32")
        faiss.normalize_L2(q)
        scores, ids = self.index.search(q, min(k, len(self.chunks)))
        results = []
        for score, idx in zip(scores[0], ids[0]):
            if idx < 0:
                continue
            c = self.chunks[idx]
            results.append({"source": c.source, "text": c.text, "score": round(float(score), 3)})
        return results


_store: PolicyStore | None = None
_lock = threading.Lock()


def get_store() -> PolicyStore:
    """Lazily build the index once per process."""
    global _store
    with _lock:
        if _store is None:
            _store = PolicyStore()
        return _store
