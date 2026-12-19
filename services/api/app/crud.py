"""Small generic CRUD router for simple tenant-owned tables.

All queries run on the tenant-scoped session, so org isolation is automatic.
Reads need `viewer`, writes need `write_role` (default: admin).
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy import select

from app.audit import audit
from app.deps import TenantContext, require_role
from app.models import Role


def crud_router(
    *,
    prefix: str,
    model,
    schema_in: type[BaseModel],
    schema_out: type[BaseModel],
    schema_patch: type[BaseModel],
    order_by,
    tag: str,
    write_role: Role = Role.admin,
    refs: dict | None = None,
) -> APIRouter:
    """`refs` maps a foreign-key field to its model; ids must exist in the caller's org."""
    router = APIRouter(prefix=prefix, tags=[tag])
    can_read = Depends(require_role(Role.viewer))
    can_write = Depends(require_role(write_role))
    entity = model.__tablename__

    def _check_refs(ctx: TenantContext, data: dict) -> None:
        for field, ref_model in (refs or {}).items():
            if data.get(field) is not None and ctx.db.get(ref_model, data[field]) is None:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_reference")

    def _get(ctx: TenantContext, item_id: uuid.UUID):
        obj = ctx.db.get(model, item_id)
        if obj is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
        return obj

    @router.get("", response_model=list[schema_out])
    def list_items(ctx: TenantContext = can_read):
        return ctx.db.execute(select(model).order_by(*order_by)).scalars().all()

    @router.post("", response_model=schema_out, status_code=201)
    def create_item(body: schema_in, ctx: TenantContext = can_write):  # type: ignore[valid-type]
        data = body.model_dump()
        _check_refs(ctx, data)
        obj = model(**data)
        ctx.db.add(obj)
        ctx.db.flush()
        audit(ctx.db, ctx, f"{entity}.created", entity, obj.id)
        ctx.db.commit()
        ctx.db.refresh(obj)  # return values exactly as stored (e.g. rounded prices)
        return obj

    @router.patch("/{item_id}", response_model=schema_out)
    def update_item(item_id: uuid.UUID, body: schema_patch, ctx: TenantContext = can_write):  # type: ignore[valid-type]
        obj = _get(ctx, item_id)
        changes = body.model_dump(exclude_unset=True)
        _check_refs(ctx, changes)
        for k, v in changes.items():
            setattr(obj, k, v)
        audit(ctx.db, ctx, f"{entity}.updated", entity, obj.id, fields=sorted(changes))
        ctx.db.commit()
        ctx.db.refresh(obj)
        return obj

    @router.delete("/{item_id}", status_code=204)
    def delete_item(item_id: uuid.UUID, ctx: TenantContext = can_write):
        obj = _get(ctx, item_id)
        ctx.db.delete(obj)
        audit(ctx.db, ctx, f"{entity}.deleted", entity, item_id)
        ctx.db.commit()
        return Response(status_code=204)

    return router
