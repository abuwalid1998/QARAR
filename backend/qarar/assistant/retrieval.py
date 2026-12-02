"""RAG over the client's circulars and policies (BR-AST-03, B6 step 2).

Documents are chunked by article / section with metadata (issuer, number, date, status). v1.0.0
production adds pgvector dense retrieval + a multilingual reranker; this module provides the BM25
half of the hybrid search, which needs no model and works for Arabic and English.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

CORPUS_DIR = Path(__file__).parent / "corpus"
_AR_DIACRITICS = re.compile(r"[ً-ْـ]")
_TOKEN = re.compile(r"[\w؀-ۿ]+", re.UNICODE)
STOP = {"the", "a", "an", "of", "and", "or", "to", "in", "on", "for", "is", "are", "be", "shall", "any", "by", "with", "what",
        "how", "does", "do", "which", "at", "from", "this", "that", "في", "من", "على", "إلى", "عن", "أن", "ما", "هل", "التي", "الذي"}


def normalise(text: str) -> str:
    t = _AR_DIACRITICS.sub("", text.lower())
    return t.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه").replace("ى", "ي")


def tokens(text: str) -> list[str]:
    out = []
    for tok in _TOKEN.findall(normalise(text)):
        if tok in STOP or len(tok) < 2:
            continue
        if tok.startswith("ال") and len(tok) > 4:  # light Arabic stemming: strip the definite article
            tok = tok[2:]
        out.append(tok)
    return out


@dataclass
class Chunk:
    id: str
    doc: str
    meta: dict[str, str]
    section: str
    text: str
    toks: list[str] = field(default_factory=list)

    def cite(self) -> dict[str, Any]:
        return {"chunk_id": self.id, "document": self.meta.get("title"), "number": self.meta.get("number"),
                "issuer": self.meta.get("issuer"), "date": self.meta.get("date"), "status": self.meta.get("status"),
                "section": self.section}


def _parse(path: Path) -> list[Chunk]:
    raw = path.read_text(encoding="utf-8")
    meta: dict[str, str] = {}
    body = raw
    if raw.startswith("---"):
        _, fm, body = raw.split("---", 2)
        for line in fm.strip().splitlines():
            k, _, v = line.partition(":")
            meta[k.strip()] = v.strip()
    chunks = []
    for i, part in enumerate(re.split(r"^## ", body, flags=re.M)[1:]):
        head, _, text = part.partition("\n")
        cid = f"{meta.get('number', path.stem)}#{i + 1}"
        c = Chunk(cid, path.stem, meta, head.strip(), text.strip())
        c.toks = tokens(head + " " + text + " " + meta.get("title", ""))
        chunks.append(c)
    return chunks


class BM25Index:
    def __init__(self, chunks: list[Chunk], k1: float = 1.4, b: float = 0.75):
        self.chunks, self.k1, self.b = chunks, k1, b
        self.avgdl = sum(len(c.toks) for c in chunks) / max(1, len(chunks))
        df: Counter[str] = Counter()
        for c in chunks:
            df.update(set(c.toks))
        n = len(chunks)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.tf = [Counter(c.toks) for c in chunks]

    def search(self, query: str, k: int = 3, include_repealed: bool = False) -> list[tuple[Chunk, float]]:
        q = tokens(query)
        scored = []
        for c, tf in zip(self.chunks, self.tf):
            if not include_repealed and c.meta.get("status") == "repealed":
                continue
            s = 0.0
            dl = len(c.toks)
            for t in q:
                if t in tf:
                    s += self.idf[t] * tf[t] * (self.k1 + 1) / (tf[t] + self.k1 * (1 - self.b + self.b * dl / self.avgdl))
            if s > 0:
                scored.append((c, s))
        scored.sort(key=lambda x: -x[1])
        return scored[:k]


@lru_cache(maxsize=1)
def index() -> BM25Index:
    chunks: list[Chunk] = []
    for p in sorted(CORPUS_DIR.glob("*.md")):
        chunks.extend(_parse(p))
    return BM25Index(chunks)


def chunk_by_id(cid: str) -> Chunk | None:
    return next((c for c in index().chunks if c.id == cid), None)
