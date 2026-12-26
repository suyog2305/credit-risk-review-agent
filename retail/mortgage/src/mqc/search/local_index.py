"""Local page search: a simple stand-in for Azure AI Search.

Scores each page by how many of the query's words it contains (rarer words count more),
and returns the best pages with a short snippet. Same input and output shape as the
Azure AI Search version will have, so the tool doesn't change.
"""
from __future__ import annotations

import math
import re

_WORD = re.compile(r"[a-z0-9]+")


def _words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def search(pages: list[dict], query: str, top: int = 3) -> list[dict]:
    q = set(_words(query))
    if not q or not pages:
        return []
    docs = [set(_words(p["text"])) for p in pages]
    n = len(pages)
    idf = {w: math.log(1 + n / (1 + sum(w in d for d in docs))) for w in q}
    scored = []
    for p, d in zip(pages, docs):
        s = sum(idf[w] for w in q if w in d)
        if s > 0:
            line = next((ln for ln in p["text"].splitlines() if q & set(_words(ln))), "")
            scored.append({"doc_id": p["doc_id"], "page": p["page"], "score": round(s, 3), "snippet": line.strip()})
    return sorted(scored, key=lambda h: -h["score"])[:top]
