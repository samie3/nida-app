"""Service-to-service usage metering (Phase 5): plan-limit checks and call-minute reports.

Same shared token as every other `/internal/*` endpoint (`require_internal` in `internal.py`).
Never reachable from a browser: the web proxy refuses `/api/internal/*`.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.billing import limits
from app.db import SessionLocal
from app.models import Metric, Org
from app.routers.internal import require_internal

router = APIRouter(
    prefix="/internal", tags=["internal"], include_in_schema=False, dependencies=[Depends(require_internal)]
)


class UsageIn(BaseModel):
    org_id: uuid.UUID
    metric: Metric
    quantity: int = Field(ge=1, le=100_000)
    source: str = Field(default="", max_length=40)
    ref: str | None = Field(default=None, max_length=120)


class CheckIn(BaseModel):
    org_id: uuid.UUID
    metric: Metric
    adding: int = Field(default=1, ge=0, le=100_000)


@router.post("/usage/check")
def usage_check(body: CheckIn) -> dict:
    with SessionLocal() as db:
        if db.get(Org, body.org_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
        try:
            limits.check(db, body.org_id, body.metric.value, body.adding)
        except limits.SubscriptionInactive as exc:
            return {"allowed": False, "reason": "subscription_inactive", "status": exc.status}
        except limits.LimitExceeded as exc:
            return {"allowed": False, "reason": "plan_limit_reached", "limit": exc.limit, "used": exc.used}
        return {"allowed": True}


@router.post("/usage", status_code=201)
def usage_record(body: UsageIn) -> dict:
    with SessionLocal() as db:
        if db.get(Org, body.org_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
        row = limits.record_usage(db, body.org_id, body.metric.value, body.quantity, body.source, body.ref)
        db.commit()
        return {"id": str(row.id), "usage": limits.usage_for(db, body.org_id)}
