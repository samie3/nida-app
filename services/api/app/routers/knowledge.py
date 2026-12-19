"""Knowledge documents: upload, extract text, chunk, embed (pgvector) and search."""

import os
import re
import uuid
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Query, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from app.audit import audit
from app.config import get_settings
from app.db import SessionLocal
from app.deps import CanAdmin, CanView, TenantContext
from app.models import KnowledgeChunk, KnowledgeDoc
from app.schemas import ORM, clean
from app.services import embeddings
from app.services.extract import SUPPORTED, chunk_text, extract_text
from app.tenancy import scope_session

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


class DocOut(ORM):
    id: uuid.UUID
    title: str
    filename: str
    content_type: str
    size_bytes: int
    status: str
    text_chars: int
    error: str | None
    created_at: datetime
    chunks: int = 0
    embedded: int = 0


class ChunkOut(ORM):
    idx: int
    content: str


class NoteIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    text: str = Field(min_length=1, max_length=200_000)


def _safe_name(name: str) -> str:
    base = os.path.basename(name or "file")
    return re.sub(r"[^\w.\-]+", "_", base)[:120] or "file"


def _store_chunks(ctx: TenantContext, doc: KnowledgeDoc, text: str) -> None:
    text = text.strip()
    doc.text_chars = len(text)
    if not text:
        doc.status, doc.error = "failed", "no_text_found"
        return
    for i, chunk in enumerate(chunk_text(text)):
        ctx.db.add(KnowledgeChunk(doc_id=doc.id, idx=i, content=chunk))
    doc.status = "extracted"


def _with_counts(ctx: TenantContext, docs: list[KnowledgeDoc]) -> list[DocOut]:
    from sqlalchemy import func

    rows = ctx.db.execute(
        select(KnowledgeChunk.doc_id, func.count(), func.count(KnowledgeChunk.embedding)).group_by(
            KnowledgeChunk.doc_id
        )
    ).all()
    counts = {doc_id: (total, embedded) for doc_id, total, embedded in rows}
    return [
        DocOut(
            **DocOut.model_validate(d).model_dump(exclude={"chunks", "embedded"}),
            chunks=counts.get(d.id, (0, 0))[0],
            embedded=counts.get(d.id, (0, 0))[1],
        )
        for d in docs
    ]


def index_in_background(org_id: uuid.UUID, doc_id: uuid.UUID | None) -> None:
    """Embed new chunks after the response is sent. A missing key just leaves them for later."""
    with scope_session(SessionLocal(), org_id) as db:
        embeddings.index_missing(db, doc_id)


@router.get("", response_model=list[DocOut])
def list_docs(ctx: TenantContext = CanView):
    docs = ctx.db.execute(select(KnowledgeDoc).order_by(KnowledgeDoc.created_at.desc())).scalars().all()
    return _with_counts(ctx, list(docs))


@router.post("", response_model=DocOut, status_code=201)
async def upload_doc(
    background: BackgroundTasks,
    file: UploadFile = File(...),
    title: str = Form(""),
    ctx: TenantContext = CanAdmin,
):
    s = get_settings()
    data = await file.read(s.max_upload_mb * 1024 * 1024 + 1)
    if len(data) > s.max_upload_mb * 1024 * 1024:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "file_too_large")
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "empty_file")
    filename = _safe_name(file.filename or "file")
    doc = KnowledgeDoc(
        id=uuid.uuid4(),
        title=clean(title) or os.path.splitext(filename)[0],
        filename=filename,
        content_type=(file.content_type or "")[:120],
        size_bytes=len(data),
    )
    # Files are stored per org; the name on disk never comes from the user.
    folder = os.path.join(s.upload_dir, str(ctx.org_id), "knowledge")
    os.makedirs(folder, exist_ok=True)
    doc.storage_path = os.path.join(folder, f"{doc.id}{os.path.splitext(filename)[1].lower()[:10]}")
    with open(doc.storage_path, "wb") as fh:
        fh.write(data)
    ctx.db.add(doc)
    ctx.db.flush()
    ext = os.path.splitext(filename)[1].lower()
    if ext not in SUPPORTED:
        doc.status = "unsupported"  # kept, but not searchable yet
    else:
        try:
            _store_chunks(ctx, doc, extract_text(filename, data))
        except Exception as exc:  # noqa: BLE001 - a bad file must not break the upload
            doc.status, doc.error = "failed", type(exc).__name__
    audit(ctx.db, ctx, "knowledge.uploaded", "knowledge_doc", doc.id, status=doc.status)
    ctx.db.commit()
    if doc.status == "extracted":
        background.add_task(index_in_background, ctx.org_id, doc.id)
    return _with_counts(ctx, [doc])[0]


@router.post("/note", response_model=DocOut, status_code=201)
def add_note(body: NoteIn, background: BackgroundTasks, ctx: TenantContext = CanAdmin):
    """Paste text directly (FAQ, policy, script notes)."""
    doc = KnowledgeDoc(
        title=clean(body.title) or "Note",
        filename="",
        content_type="text/plain",
        size_bytes=len(body.text.encode()),
    )
    ctx.db.add(doc)
    ctx.db.flush()
    _store_chunks(ctx, doc, body.text)
    audit(ctx.db, ctx, "knowledge.note_added", "knowledge_doc", doc.id)
    ctx.db.commit()
    background.add_task(index_in_background, ctx.org_id, doc.id)
    return _with_counts(ctx, [doc])[0]


@router.get("/search")
def search(
    q: str = Query(min_length=1, max_length=500), k: int = Query(5, ge=1, le=10), ctx: TenantContext = CanView
):
    """What the agent would find for a question (vector search, keyword fallback)."""
    found = embeddings.search(ctx.db, q, k=k)
    return {
        "mode": found["mode"],
        "results": [
            {"doc_id": r["doc_id"], "title": r["title"], "snippet": r["content"][:400], "score": r["score"]}
            for r in found["results"]
        ],
    }


@router.post("/reindex")
def reindex(ctx: TenantContext = CanAdmin) -> dict:
    """Embed every chunk that has no embedding yet (e.g. after adding the first AI key)."""
    result = embeddings.index_missing(ctx.db)
    audit(ctx.db, ctx, "knowledge.reindexed", "knowledge_doc", None, embedded=result["embedded"])
    ctx.db.commit()
    return result


@router.get("/{doc_id}/chunks", response_model=list[ChunkOut])
def doc_chunks(doc_id: uuid.UUID, ctx: TenantContext = CanView):
    if ctx.db.get(KnowledgeDoc, doc_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return (
        ctx.db.execute(
            select(KnowledgeChunk).where(KnowledgeChunk.doc_id == doc_id).order_by(KnowledgeChunk.idx)
        )
        .scalars()
        .all()
    )


@router.delete("/{doc_id}", status_code=204)
def delete_doc(doc_id: uuid.UUID, ctx: TenantContext = CanAdmin):
    doc = ctx.db.get(KnowledgeDoc, doc_id)
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    ctx.db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.doc_id == doc_id))
    path = doc.storage_path
    ctx.db.delete(doc)
    audit(ctx.db, ctx, "knowledge.deleted", "knowledge_doc", doc_id)
    ctx.db.commit()
    if path and os.path.isfile(path):
        os.remove(path)
    return Response(status_code=204)
