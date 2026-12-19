"""CRM screens (6.1): pipeline board (kanban), deals with names and totals, companies with counts.

The plain CRUD endpoints stay in `routers/crm.py`; this module adds the read models the screens need
in one request each, plus a "move" endpoint so dragging a card is one call with a timeline entry.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app.audit import audit
from app.deps import CanEdit, CanView, TenantContext
from app.models import Company, Contact, Deal, PipelineStage
from app.routers.crm import ContactRow, StageOut, _rows, add_event
from app.schemas import clean

router = APIRouter(prefix="/crm", tags=["crm"])


# ------------------------------------------------------------------ pipeline board
class BoardColumn(BaseModel):
    stage: StageOut | None  # None = leads without a stage
    count: int
    items: list[ContactRow]


class Board(BaseModel):
    columns: list[BoardColumn]
    total: int


def _search(stmt, q: str):
    q = q.strip()
    if not q:
        return stmt
    like = f"%{q}%"
    digits = "".join(ch for ch in q if ch.isdigit())
    conds = [Contact.full_name.ilike(like), Contact.email.ilike(like), Contact.city.ilike(like)]
    if digits:
        conds.append(Contact.phone.ilike(f"%{digits.lstrip('0')}%"))
    return stmt.where(or_(*conds))


@router.get("/board", response_model=Board)
def board(
    ctx: TenantContext = CanView,
    q: str = Query("", max_length=100),
    per_stage: int = Query(50, ge=1, le=200),
):
    """Leads grouped by pipeline stage (most recently contacted / newest first in each column)."""
    stages = ctx.db.execute(select(PipelineStage).order_by(PipelineStage.position, PipelineStage.created_at))
    stages = list(stages.scalars())
    counts = dict(
        ctx.db.execute(_search(select(Contact.stage_id, func.count()), q).group_by(Contact.stage_id)).all()
    )
    columns: list[BoardColumn] = []
    order = (Contact.last_contacted_at.desc().nulls_last(), Contact.created_at.desc(), Contact.id)
    for st in [*stages, None]:
        n = counts.get(st.id if st else None, 0)
        if st is None and n == 0:
            continue  # no "no stage" column unless someone is in it
        cond = Contact.stage_id == st.id if st else Contact.stage_id.is_(None)
        rows = ctx.db.execute(_search(select(Contact).where(cond), q).order_by(*order).limit(per_stage))
        columns.append(
            BoardColumn(
                stage=StageOut.model_validate(st) if st else None,
                count=n,
                items=_rows(ctx, list(rows.scalars())),
            )
        )
    return Board(columns=columns, total=sum(counts.values()))


class MoveIn(BaseModel):
    stage_id: uuid.UUID | None


@router.post("/contacts/{contact_id}/move", response_model=ContactRow)
def move_contact(contact_id: uuid.UUID, body: MoveIn, ctx: TenantContext = CanEdit):
    """Drag-and-drop on the board: change a lead's stage (timeline entry + audit)."""
    c = ctx.db.get(Contact, contact_id)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    stage = ctx.db.get(PipelineStage, body.stage_id) if body.stage_id else None
    if body.stage_id and stage is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_reference")
    if c.stage_id != body.stage_id:
        c.stage_id = body.stage_id
        add_event(ctx, c.id, "stage_changed", stage.name if stage else "")
        audit(ctx.db, ctx, "contact.moved", "contact", c.id, stage=stage.key if stage else None)
        ctx.db.commit()
    return _rows(ctx, [c])[0]


class StageOrderIn(BaseModel):
    stage_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)


@router.put("/stages/order", response_model=list[StageOut])
def reorder_stages(body: StageOrderIn, ctx: TenantContext = CanEdit):
    """Save the column order after dragging stages (admins and agents)."""
    stages = {s.id: s for s in ctx.db.execute(select(PipelineStage)).scalars()}
    if set(body.stage_ids) != set(stages) or len(body.stage_ids) != len(stages):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "stage_list_mismatch")
    for pos, sid in enumerate(body.stage_ids):
        stages[sid].position = pos
    audit(ctx.db, ctx, "pipeline.reordered", "pipeline_stages")
    ctx.db.commit()
    return [StageOut.model_validate(stages[s]) for s in body.stage_ids]


# ------------------------------------------------------------------ deals
class DealView(BaseModel):
    id: uuid.UUID
    title: str
    status: str
    value_sar: Decimal | None
    stage_id: uuid.UUID | None
    contact_id: uuid.UUID | None
    contact_name: str | None = None
    company_id: uuid.UUID | None = None
    company_name: str | None = None
    created_at: datetime
    updated_at: datetime


class DealTotals(BaseModel):
    count: int
    open_count: int
    open_value: Decimal
    won_count: int
    won_value: Decimal
    lost_count: int


class DealList(BaseModel):
    items: list[DealView]
    totals: DealTotals


def _deal_views(ctx: TenantContext, deals: list[Deal]) -> list[DealView]:
    contact_ids = {d.contact_id for d in deals if d.contact_id}
    contacts = (
        {c.id: c for c in ctx.db.execute(select(Contact).where(Contact.id.in_(contact_ids))).scalars()}
        if contact_ids
        else {}
    )
    company_ids = {c.company_id for c in contacts.values() if c.company_id}
    companies = (
        dict(ctx.db.execute(select(Company.id, Company.name).where(Company.id.in_(company_ids))).all())
        if company_ids
        else {}
    )
    out = []
    for d in deals:
        c = contacts.get(d.contact_id)
        out.append(
            DealView(
                id=d.id,
                title=d.title,
                status=d.status,
                value_sar=d.value_sar,
                stage_id=d.stage_id,
                contact_id=d.contact_id,
                contact_name=(c.full_name or c.phone or c.email) if c else None,
                company_id=c.company_id if c else None,
                company_name=companies.get(c.company_id) if c and c.company_id else None,
                created_at=d.created_at,
                updated_at=d.updated_at,
            )
        )
    return out


@router.get("/deals", response_model=DealList)
def list_deals(
    ctx: TenantContext = CanView,
    q: str = Query("", max_length=100),
    status_: Literal["open", "won", "lost"] | None = Query(None, alias="status"),
    stage_id: uuid.UUID | None = None,
    contact_id: uuid.UUID | None = None,
    company_id: uuid.UUID | None = None,
):
    stmt = select(Deal)
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Deal.title.ilike(like),
                Deal.contact_id.in_(select(Contact.id).where(Contact.full_name.ilike(like))),
            )
        )
    if status_:
        stmt = stmt.where(Deal.status == status_)
    if stage_id:
        stmt = stmt.where(Deal.stage_id == stage_id)
    if contact_id:
        stmt = stmt.where(Deal.contact_id == contact_id)
    if company_id:
        stmt = stmt.where(Deal.contact_id.in_(select(Contact.id).where(Contact.company_id == company_id)))
    deals = list(ctx.db.execute(stmt.order_by(Deal.updated_at.desc(), Deal.id).limit(500)).scalars())
    zero = Decimal("0")
    totals = DealTotals(
        count=len(deals),
        open_count=sum(1 for d in deals if d.status == "open"),
        open_value=sum((d.value_sar or zero for d in deals if d.status == "open"), zero),
        won_count=sum(1 for d in deals if d.status == "won"),
        won_value=sum((d.value_sar or zero for d in deals if d.status == "won"), zero),
        lost_count=sum(1 for d in deals if d.status == "lost"),
    )
    return DealList(items=_deal_views(ctx, deals), totals=totals)


class DealMoveIn(BaseModel):
    stage_id: uuid.UUID | None


@router.post("/deals/{deal_id}/move", response_model=DealView)
def move_deal(deal_id: uuid.UUID, body: DealMoveIn, ctx: TenantContext = CanEdit):
    """Drag a deal to another stage. A won/lost stage also marks the deal won/lost (and back)."""
    d = ctx.db.get(Deal, deal_id)
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    stage = ctx.db.get(PipelineStage, body.stage_id) if body.stage_id else None
    if body.stage_id and stage is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_reference")
    d.stage_id = body.stage_id
    if stage and stage.is_won:
        d.status = "won"
    elif stage and stage.is_lost:
        d.status = "lost"
    elif d.status != "open":
        d.status = "open"
    if d.contact_id:
        add_event(ctx, d.contact_id, "deal_moved", d.title, stage=stage.name if stage else "")
    audit(ctx.db, ctx, "deal.moved", "deal", d.id, status=d.status)
    ctx.db.commit()
    ctx.db.refresh(d)
    return _deal_views(ctx, [d])[0]


# ------------------------------------------------------------------ companies
class CompanyView(BaseModel):
    id: uuid.UUID
    name: str
    website: str
    industry: str
    phone: str
    contacts: int = 0
    open_deals: int = 0
    open_value: Decimal = Decimal("0")
    created_at: datetime


class CompanyDetail(CompanyView):
    people: list[ContactRow] = []
    deals: list[DealView] = []


def _company_views(ctx: TenantContext, companies: list[Company]) -> list[CompanyView]:
    ids = [c.id for c in companies]
    if not ids:
        return []
    people = dict(
        ctx.db.execute(
            select(Contact.company_id, func.count())
            .where(Contact.company_id.in_(ids))
            .group_by(Contact.company_id)
        ).all()
    )
    deal_rows = ctx.db.execute(
        select(Contact.company_id, func.count(Deal.id), func.coalesce(func.sum(Deal.value_sar), 0))
        .join(Contact, Contact.id == Deal.contact_id)
        .where(Contact.company_id.in_(ids), Deal.status == "open")
        .group_by(Contact.company_id)
    ).all()
    deals = {cid: (n, Decimal(str(v))) for cid, n, v in deal_rows}
    return [
        CompanyView(
            id=c.id,
            name=c.name,
            website=c.website,
            industry=c.industry,
            phone=c.phone,
            contacts=people.get(c.id, 0),
            open_deals=deals.get(c.id, (0, Decimal("0")))[0],
            open_value=deals.get(c.id, (0, Decimal("0")))[1],
            created_at=c.created_at,
        )
        for c in companies
    ]


@router.get("/companies", response_model=list[CompanyView])
def list_companies(ctx: TenantContext = CanView, q: str = Query("", max_length=100)):
    stmt = select(Company)
    if q.strip():
        like = f"%{clean(q.strip())}%"
        stmt = stmt.where(
            or_(Company.name.ilike(like), Company.industry.ilike(like), Company.website.ilike(like))
        )
    rows = list(ctx.db.execute(stmt.order_by(Company.name).limit(500)).scalars())
    return _company_views(ctx, rows)


@router.get("/companies/{company_id}", response_model=CompanyDetail)
def get_company(company_id: uuid.UUID, ctx: TenantContext = CanView):
    c = ctx.db.get(Company, company_id)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    view = _company_views(ctx, [c])[0]
    people = list(
        ctx.db.execute(
            select(Contact).where(Contact.company_id == c.id).order_by(Contact.full_name).limit(200)
        ).scalars()
    )
    deals = list(
        ctx.db.execute(
            select(Deal)
            .where(Deal.contact_id.in_(select(Contact.id).where(Contact.company_id == c.id)))
            .order_by(Deal.updated_at.desc())
            .limit(200)
        ).scalars()
    )
    return CompanyDetail(**view.model_dump(), people=_rows(ctx, people), deals=_deal_views(ctx, deals))
