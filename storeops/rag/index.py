"""Knowledge-base retrieval for the Knowledge agent.

Pipeline: markdown docs -> section chunks -> (a) BM25 lexical index and (b) dense vectors
from a feature-hashing embedder -> hybrid score -> top-k with citations.

The embedder is deliberately dependency-free so the system runs offline; swap `HashEmbedder`
for a model embedder (e.g. Voyage or a sentence-transformer) behind the same `embed()` call.
Vectors live in memory locally, or in Qdrant when QDRANT_URL is set (Docker Compose).
"""
from __future__ import annotations

import hashlib
import logging
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import httpx

from storeops.common import config

log = logging.getLogger("storeops.rag")

STOP = set(
    "a an the and or of to in on for with is are be by it this that as at from can my i you your our we do does "
    "what which how when why will not if than then there their was were has have had any all into about after".split()
)


def stem(w: str) -> str:
    for suf in ("ing", "edly", "ed", "ies", "es", "s"):
        if len(w) > len(suf) + 2 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def tokenize(text: str) -> list[str]:
    return [stem(t) for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOP]


@dataclass
class Chunk:
    id: str
    doc: str
    title: str
    section: str
    text: str


def load_chunks(docs_dir: Path = config.DOCS_DIR) -> list[Chunk]:
    chunks = []
    for path in sorted(docs_dir.glob("*.md")):
        raw = path.read_text()
        title = (re.search(r"^# (.+)$", raw, re.M) or [None, path.stem])[1]
        for m in re.finditer(r"^## (.+?)\n(.*?)(?=^## |\Z)", raw, re.M | re.S):
            section, body = m.group(1).strip(), m.group(2).strip()
            slug = re.sub(r"[^a-z0-9]+", "-", section.lower()).strip("-")
            chunks.append(Chunk(f"{path.stem}#{slug}", path.stem, title, section, body))
    return chunks


class HashEmbedder:
    """Feature hashing over word unigrams, bigrams and character trigrams. 512-d, L2-normalised."""

    dim = 512

    def embed(self, text: str) -> list[float]:
        toks = tokenize(text)
        feats = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:])]
        for t in toks:
            p = f"#{t}#"
            feats += [p[i : i + 3] for i in range(len(p) - 2)]
        v = [0.0] * self.dim
        for f in feats:
            h = int(hashlib.md5(f.encode()).hexdigest(), 16)
            v[h % self.dim] += 1.0 if (h >> 9) & 1 else -1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.4, b: float = 0.75):
        self.docs, self.k1, self.b = docs, k1, b
        self.avg = sum(map(len, docs)) / max(1, len(docs))
        df = Counter(t for d in docs for t in set(d))
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.tf = [Counter(d) for d in docs]

    def scores(self, q: list[str]) -> list[float]:
        out = []
        for d, tf in zip(self.docs, self.tf):
            s = 0.0
            for t in q:
                if t in tf:
                    f = tf[t]
                    s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * len(d) / self.avg))
            out.append(s)
        return out


class QdrantStore:
    """Tiny Qdrant REST client (avoids an extra dependency)."""

    def __init__(self, url: str, collection: str = "storeops_kb", dim: int = 512):
        self.url, self.col, self.dim = url.rstrip("/"), collection, dim

    def upsert(self, chunks: list[Chunk], vecs: list[list[float]]) -> None:
        with httpx.Client(timeout=10) as c:
            c.delete(f"{self.url}/collections/{self.col}")
            c.put(f"{self.url}/collections/{self.col}", json={"vectors": {"size": self.dim, "distance": "Cosine"}}).raise_for_status()
            pts = [{"id": i, "vector": v, "payload": {"chunk_id": ch.id}} for i, (ch, v) in enumerate(zip(chunks, vecs))]
            c.put(f"{self.url}/collections/{self.col}/points?wait=true", json={"points": pts}).raise_for_status()

    def search(self, vec: list[float], k: int) -> dict[int, float]:
        with httpx.Client(timeout=5) as c:
            r = c.post(f"{self.url}/collections/{self.col}/points/search", json={"vector": vec, "limit": k})
            r.raise_for_status()
            return {p["id"]: p["score"] for p in r.json()["result"]}


class KnowledgeIndex:
    def __init__(self, docs_dir: Path = config.DOCS_DIR, alpha: float = 0.6):
        self.alpha = alpha  # weight of BM25 vs dense
        self.chunks = load_chunks(docs_dir)
        self.embedder = HashEmbedder()
        texts = [f"{c.title} {c.section} {c.section} {c.text}" for c in self.chunks]
        self.bm25 = BM25([tokenize(t) for t in texts])
        self.vecs = [self.embedder.embed(t) for t in texts]
        self.qdrant = None
        if config.QDRANT_URL:
            try:
                self.qdrant = QdrantStore(config.QDRANT_URL)
                self.qdrant.upsert(self.chunks, self.vecs)
                log.info("indexed %d chunks into Qdrant", len(self.chunks))
            except Exception as e:  # fall back to in-memory vectors
                log.warning("Qdrant unavailable (%s); using in-memory vectors", e)
                self.qdrant = None

    def _dense(self, qv: list[float]) -> list[float]:
        if self.qdrant:
            try:
                hits = self.qdrant.search(qv, len(self.chunks))
                return [hits.get(i, 0.0) for i in range(len(self.chunks))]
            except Exception:
                pass
        return [sum(a * b for a, b in zip(qv, v)) for v in self.vecs]

    def search(self, query: str, k: int = 5) -> list[dict]:
        bm = self.bm25.scores(tokenize(query))
        mx = max(bm) or 1.0
        dense = self._dense(self.embedder.embed(query))
        scored = [
            (self.alpha * (b / mx) + (1 - self.alpha) * max(0.0, d), c) for b, d, c in zip(bm, dense, self.chunks)
        ]
        scored.sort(key=lambda x: -x[0])
        return [
            {"id": c.id, "doc": c.doc, "title": c.title, "section": c.section, "text": c.text, "score": round(s, 4)}
            for s, c in scored[:k]
        ]
