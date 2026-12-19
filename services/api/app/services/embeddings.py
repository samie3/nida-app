"""Knowledge embeddings (pgvector) + search.

* Embeddings are made through the KeyManager ("embedding" capability), so keys rotate and fall back
  like every other provider call. Each chunk stores the model label that produced it
  (e.g. "gemini:gemini-embedding-001@768"); search only compares vectors from the same model.
* If no embedding provider works (no key yet, all cooling down), search falls back to a simple
  keyword match so the agent still gets useful context. It never fails the call.
"""

import re
import uuid
from collections.abc import Callable

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.key_manager import AllProvidersFailed, CallResult, KeyManager, ProviderError
from app.key_manager import calls as provider_calls
from app.models import KnowledgeChunk, KnowledgeDoc

BATCH = 32
MAX_CHUNK_CHARS = 2000

# provider -> fn(provider, api_key, config, texts, task) -> (model_label, vectors). Tests replace entries.
EMBED_CALLS: dict[str, Callable] = {
    "gemini": provider_calls.embed,
    "openai": provider_calls.embed,
}


def embed_texts(db: Session, texts: list[str], task: str = "document") -> tuple[str, list[list[float]]]:
    """Embed texts with the org's embedding fallback order. Raises AllProvidersFailed."""

    def call(provider: str, key: str, config: dict) -> CallResult:
        fn = EMBED_CALLS.get(provider)
        if fn is None:
            raise ProviderError("unsupported", f"{provider} has no embeddings")
        model, vectors = fn(provider, key, config, texts, task)
        return CallResult(
            value=(model, vectors), units=sum(len(t) for t in texts), unit_type="chars", cost_usd=0
        )

    result = KeyManager(db).run("embedding", call, operation=f"embed_{task}")
    return result.value  # type: ignore[return-value]


def index_missing(db: Session, doc_id: uuid.UUID | None = None, limit: int = 2000) -> dict:
    """Embed chunks that have no embedding yet (for one doc or the whole org). Never raises."""
    stmt = select(KnowledgeChunk).where(KnowledgeChunk.embedding.is_(None)).order_by(KnowledgeChunk.idx)
    if doc_id is not None:
        stmt = stmt.where(KnowledgeChunk.doc_id == doc_id)
    chunks = list(db.execute(stmt.limit(limit)).scalars())
    done = 0
    for i in range(0, len(chunks), BATCH):
        batch = chunks[i : i + BATCH]
        try:
            model, vectors = embed_texts(db, [c.content[:MAX_CHUNK_CHARS] for c in batch])
        except (AllProvidersFailed, ProviderError) as exc:
            return {"embedded": done, "pending": len(chunks) - done, "error": type(exc).__name__}
        for chunk, vec in zip(batch, vectors, strict=True):
            chunk.embedding = vec
            chunk.embedding_model = model
        db.commit()
        done += len(batch)
    return {"embedded": done, "pending": 0, "error": None}


_WORD = re.compile(r"[\w\u0600-\u06FF]{2,}", re.UNICODE)
_AR_PREFIX = re.compile(r"^(ال|وال|بال|كال|فال|لل)")


def _terms(text: str) -> list[str]:
    out = []
    for w in _WORD.findall(text.lower()):
        w = _AR_PREFIX.sub("", w) if len(w) > 4 else w  # "الأسعار" also matches "أسعار"
        if len(w) >= 2:
            out.append(w)
    return list(dict.fromkeys(out))[:12]


def search(
    db: Session, query: str, k: int = 4, doc_ids: list[uuid.UUID] | None = None, use_embeddings: bool = True
) -> dict:
    """Top-k chunks for `query`. Returns {"mode": "vector"|"keyword"|"none", "results": [...]}."""
    query = (query or "").strip()
    if not query:
        return {"mode": "none", "results": []}
    base = select(KnowledgeChunk, KnowledgeDoc.title).join(
        KnowledgeDoc, KnowledgeDoc.id == KnowledgeChunk.doc_id
    )
    if doc_ids:
        base = base.where(KnowledgeChunk.doc_id.in_(doc_ids))

    if use_embeddings:
        has_vectors = db.execute(base.where(KnowledgeChunk.embedding.is_not(None)).limit(1)).first()
        if has_vectors:
            try:
                model, (vec,) = embed_texts(db, [query[:MAX_CHUNK_CHARS]], task="query")
            except (AllProvidersFailed, ProviderError):
                model, vec = None, None
            if vec is not None:
                dist = KnowledgeChunk.embedding.cosine_distance(vec)
                rows = db.execute(
                    base.add_columns(dist.label("distance"))
                    .where(KnowledgeChunk.embedding_model == model)
                    .order_by(dist)
                    .limit(k)
                ).all()
                if rows:
                    return {
                        "mode": "vector",
                        "results": [
                            {
                                "doc_id": str(c.doc_id),
                                "title": title,
                                "idx": c.idx,
                                "content": c.content,
                                "score": round(1 - float(d), 4),
                            }
                            for c, title, d in rows
                        ],
                    }

    terms = _terms(query)
    if not terms:
        return {"mode": "none", "results": []}
    content = func.lower(KnowledgeChunk.content)
    rows = db.execute(
        base.where(or_(*[content.contains(t, autoescape=True) for t in terms])).limit(200)
    ).all()
    scored = []
    for c, title in rows:
        low = c.content.lower()
        score = sum(low.count(t) for t in terms) + 2 * sum(1 for t in terms if t in low)
        scored.append((score, c, title))
    scored.sort(key=lambda x: (-x[0], x[1].idx))
    return {
        "mode": "keyword",
        "results": [
            {"doc_id": str(c.doc_id), "title": title, "idx": c.idx, "content": c.content, "score": float(s)}
            for s, c, title in scored[:k]
        ],
    }
