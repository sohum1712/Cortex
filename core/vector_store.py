"""
core/vector_store.py — A project's sources and passages, and search over them.

Uploaded files are not kept: only the extracted text and its vectors, stored in
the database. A project is small enough to rank with NumPy, so no separate
vector database is needed.
"""

import hashlib
import json
import threading
import time
from functools import lru_cache
from typing import List

import numpy as np
from langchain_core.documents import Document

from config import settings
from core import chunking
from core.database import connect
from core.embeddings import get_embeddings
from core.loaders import LoadError
from core.ranking import bm25, fuse

_write_lock = threading.RLock()


def _unit(vector) -> np.ndarray:
    array = np.asarray(vector, dtype=np.float32)
    return array / (np.linalg.norm(array) or 1.0)


@lru_cache(maxsize=8)
def _corpus(project_id: str, version: tuple) -> tuple[dict, dict]:
    """Every passage and vector of a project, re-read only when its sources change."""
    with connect() as db:
        rows = db.execute("SELECT source_id, idx, content, meta, embedding FROM passages "
                          "WHERE project_id=?", (project_id,)).fetchall()
    documents, vectors = {}, {}
    for row in sorted(rows, key=lambda r: (json.loads(r["meta"])["source"].lower(), r["idx"])):
        key = (row["source_id"], row["idx"])
        documents[key] = Document(page_content=row["content"], metadata=json.loads(row["meta"]))
        vectors[key] = np.frombuffer(bytes(row["embedding"]), dtype=np.float32)
    return documents, vectors


class VectorStore:
    """The knowledge base of a single project."""

    def __init__(self, project_id: str) -> None:
        self.project = project_id

    def sources(self) -> List[dict]:
        with connect() as db:
            rows = db.execute("SELECT id, name, kind, hash, chunks, added FROM sources "
                              "WHERE project_id=? ORDER BY added, id", (self.project,)).fetchall()
        return [dict(r) for r in rows]

    # ── Writing ─────────────────────────────────────────────────────────────
    def add(self, name: str, kind: str, documents: List[Document],
            max_sources: int | None = None) -> dict:
        """Index documents as one source. Same content twice is a no-op."""
        digest = hashlib.sha256(
            "\f".join(d.page_content for d in documents).encode("utf-8", "replace")
        ).hexdigest()
        source_id = hashlib.sha256(f"{kind}:{name}".encode("utf-8", "replace")).hexdigest()[:16]

        chunks = chunking.split(documents, settings.CHUNK_SIZE, settings.CHUNK_OVERLAP)
        if not chunks:
            raise LoadError("No readable text found.")
        if len(chunks) > settings.MAX_CHUNKS_PER_SOURCE:
            raise LoadError("This document is too long. Split it into smaller files.")
        for index, chunk in enumerate(chunks):
            chunk.metadata.update(source_id=source_id, source=name, index=index)

        with _write_lock:
            sources = self.sources()
            if any(s["hash"] == digest for s in sources):
                return {"status": "duplicate"}
            replacing = any(s["id"] == source_id for s in sources)
            limit = max_sources or settings.MAX_SOURCES
            if not replacing and len(sources) >= limit:
                raise LoadError(f"Limit of {limit} sources reached. Remove one first.")
            rows = []
            for start in range(0, len(chunks), 100):
                batch = chunks[start:start + 100]
                vectors = get_embeddings().embed_documents(
                    [chunking.searchable(c.page_content, c.metadata) for c in batch])
                rows += [(self.project, source_id, c.metadata["index"],
                          c.page_content.replace("\0", ""),
                          json.dumps({k: v for k, v in c.metadata.items() if v not in (None, "")},
                                     ensure_ascii=False),
                          _unit(v).tobytes()) for c, v in zip(batch, vectors)]
            with connect() as db:
                self._delete(db, source_id)
                db.executemany("INSERT INTO passages (project_id, source_id, idx, content, meta, "
                               "embedding) VALUES (?,?,?,?,?,?)", rows)
                db.execute("INSERT INTO sources (project_id, id, name, kind, hash, chunks, added) "
                           "VALUES (?,?,?,?,?,?,?)",
                           (self.project, source_id, name, kind, digest, len(chunks), time.time()))
        return {"status": "updated" if replacing else "indexed"}

    def _delete(self, db, source_id: str) -> None:
        db.execute("DELETE FROM passages WHERE project_id=? AND source_id=?", (self.project, source_id))
        db.execute("DELETE FROM sources WHERE project_id=? AND id=?", (self.project, source_id))

    def remove(self, source_id: str) -> bool:
        with _write_lock:
            if not any(s["id"] == source_id for s in self.sources()):
                return False
            with connect() as db:
                self._delete(db, source_id)
        return True

    def clear(self) -> None:
        with _write_lock, connect() as db:
            db.execute("DELETE FROM passages WHERE project_id=?", (self.project,))
            db.execute("DELETE FROM sources WHERE project_id=?", (self.project,))

    # ── Reading ─────────────────────────────────────────────────────────────
    def _passages(self, source_ids) -> tuple[list, dict, dict]:
        sources = [s for s in self.sources() if not source_ids or s["id"] in source_ids]
        if not sources:
            return [], {}, {}
        version = tuple((s["id"], s["hash"], s["added"]) for s in self.sources())
        documents, vectors = _corpus(self.project, version)
        wanted = {s["id"] for s in sources}
        return sources, {k: d for k, d in documents.items() if k[0] in wanted}, vectors

    def search(self, queries: str | List[str], k: int, hybrid: bool = True,
               source_ids: List[str] | None = None, whole_if_under: int = 0) -> List[Document]:
        """
        Hybrid search: meaning (vectors) and exact words (BM25), merged by rank.
        Exact matching helps with names, codes and numbers that embeddings blur.
        A project small enough to read in full is returned whole, so nothing is missed.
        """
        sources, corpus, vectors = self._passages(source_ids)
        if not corpus:
            return []
        if sum(len(d.page_content) for d in corpus.values()) <= whole_if_under:
            return list(corpus.values())
        pool = max(k * 4, 20)
        texts = {key: chunking.searchable(d.page_content, d.metadata) for key, d in corpus.items()}
        keys = list(corpus)
        matrix = np.stack([vectors[key] for key in keys])
        rankings = []
        for query in [queries] if isinstance(queries, str) else queries:
            wanted = _unit(get_embeddings().embed_query(query))
            rankings.append([keys[i] for i in np.argsort(-(matrix @ wanted))[:pool]])
            if hybrid:
                rankings.append(bm25(query, texts)[:pool])
        return [corpus[key] for key in fuse(rankings) if key in corpus][:k]

    def overview(self, limit: int, source_ids: List[str] | None = None) -> List[Document]:
        """Passages spread evenly over every source, for "summarise" style questions."""
        sources, corpus, _ = self._passages(source_ids)
        if not sources:
            return []
        per_source = max(1, limit // len(sources))
        picked: List[Document] = []
        for source in sources:
            total = source["chunks"]
            count = min(per_source, total)
            picked += [corpus[key] for i in range(count)
                       if (key := (source["id"], i * total // count)) in corpus]
        return picked[:limit]
