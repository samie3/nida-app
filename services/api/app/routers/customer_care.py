"""Customer Care & Automated CRM Suite router for Nida AI."""

import os

from fastapi import APIRouter

from app.addon_scope import OrgEngines
from app.customer_care import CareStore

router = APIRouter(prefix="/api/v1/customer-care", tags=["customer-care"])
# One store per company; settings (they hold API keys) saved encrypted in Postgres, see app/addon_scope.py.
_CARE = OrgEngines(
    "customer_care",
    os.environ.get("CUSTOMER_CARE_DIR", "/tmp/nida_customer_care"),
    CareStore,
    files=("customer_care_settings.json",),
    secret=True,
)


@router.get("/settings")
def get_care_settings():
    return _CARE.get_settings(masked=True)


@router.post("/settings")
def update_care_settings(body: dict):
    return _CARE.update_settings(body or {})


@router.post("/availability")
def check_care_availability(body: dict):
    return _CARE.check_availability(body.get("start_iso", ""), int(body.get("duration_minutes", 30)))


@router.post("/book")
def book_care_appointment(body: dict):
    return _CARE.book_appointment(
        body.get("lead_name", ""),
        body.get("lead_phone", ""),
        body.get("lead_email", ""),
        body.get("start_iso", ""),
        int(body.get("duration_minutes", 30)),
        body.get("title", "اجتماع تعريفي"),
    )


@router.post("/followup")
def schedule_care_followup(body: dict):
    return _CARE.schedule_gentle_followup(
        body.get("lead_name", ""),
        body.get("lead_phone", ""),
        body.get("lead_email", ""),
        body.get("tag", "interested"),
        body.get("context_note", ""),
    ) or {"scheduled": False}


@router.post("/quote")
def prepare_care_quote(body: dict):
    return _CARE.prepare_profile_and_quote_bundle(
        body.get("lead_name", ""),
        body.get("lead_phone", ""),
        body.get("lead_email", ""),
        body.get("requirements_text", ""),
    )


@router.get("/queue")
def get_care_queue():
    return _CARE.get_queue()
