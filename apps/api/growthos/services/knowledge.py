"""Approved business knowledge and agent memory, with hybrid (vector + full-text) retrieval."""
import hashlib
import math
import re
import uuid
from typing import Any

from sqlalchemy import func, literal_column, select
from sqlalchemy.orm import Session

from growthos.config import get_settings
from growthos.core.db import now, org_of
from growthos.core.http import request_json
from growthos.models import EMBED_DIM, Knowledge
from growthos.services.common import charge

TOKEN = re.compile(r"[^\s.,;:!?()\[\]\"'/|₹%-]+")
STOP = set("the a an is are was of to in for and or on with we you your our do does can how what when it i my me be at by from this that".split())


def tokens(text: str) -> list[str]:
    out = []
    for t in TOKEN.findall(text.lower()):
        if t not in STOP:
            out.append(re.sub(r"(ing|ed|es|s)$", "", t) if t.isascii() and len(t) > 4 else t)
    return out


def hash_embed(text: str) -> list[float]:
    """Feature hashing: needs no API and works in any language, but matches words rather than meaning."""
    vec = [0.0] * EMBED_DIM
    toks = tokens(text)
    for t in [*toks, *(f"{a}_{b}" for a, b in zip(toks, toks[1:], strict=False))]:
        h = int.from_bytes(hashlib.blake2b(t.encode(), digest_size=8).digest())
        vec[h % EMBED_DIM] += 1.0 if (h >> 32) & 1 else -1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def embed(db: Session, text: str, kind: str) -> tuple[list[float], str]:
    from growthos.adapters.registry import org_mode

    s = get_settings()
    if s.voyage_api_key and org_mode(db) == "live":
        from decimal import Decimal

        charge(db, "voyage", "embedding", Decimal("0.01"), simulated=False)
        res = request_json("Voyage", "POST", "https://api.voyageai.com/v1/embeddings", headers={"Authorization": f"Bearer {s.voyage_api_key}"},
                           json={"input": [text[:20000]], "model": "voyage-4", "input_type": kind, "output_dimension": EMBED_DIM})
        return res["data"][0]["embedding"], "voyage-4"
    return hash_embed(text), "hash-v1"


def save(db: Session, *, kind: str, title: str, content: str, status: str = "approved", source: str = "owner", source_url: str | None = None,
         run_id: uuid.UUID | None = None) -> Knowledge:
    vec, name = embed(db, f"{title}\n{content}", "document")
    row = db.scalar(select(Knowledge).where(Knowledge.kind == kind, Knowledge.title == title))
    if row is None:
        row = Knowledge(org_id=org_of(db), kind=kind, title=title[:300], created_at=now(db))
        db.add(row)
    row.content, row.status, row.source, row.source_url, row.embedding, row.embedder, row.run_id = content, status, source, source_url, vec, name, run_id
    db.flush()
    return row


def search(db: Session, query: str, *, kinds: tuple[str, ...] = ("fact", "faq", "document"), limit: int = 5) -> list[dict[str, Any]]:
    vec, name = embed(db, query, "query")
    distance = Knowledge.embedding.cosine_distance(vec)
    words = [w for w in re.findall(r"\w+", query.lower()) if w not in STOP and len(w) > 2]
    doc = func.to_tsvector(literal_column("'simple'"), Knowledge.title + " " + Knowledge.content)
    text_rank = func.ts_rank(doc, func.to_tsquery(literal_column("'simple'"), " | ".join(words) or "zzzz"))
    score = (1 - distance) + 1.5 * text_rank
    rows = db.execute(select(Knowledge, score.label("s")).where(
        Knowledge.status == "approved", Knowledge.kind.in_(kinds), Knowledge.embedder == name).order_by(score.desc()).limit(limit)).all()
    return [{"id": str(k.id), "title": k.title, "content": k.content, "kind": k.kind, "source": k.source, "relevance": round(float(s), 3)}
            for k, s in rows if s > 0.08]
