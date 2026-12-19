"""Default price list, copied into the `plans` table the first time it is empty.

These are starting values only: the platform owner edits prices and limits in the owner console,
and nothing else in the code assumes them. Money is in halalas (SAR x 100), excluding VAT.
"""

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import Plan

DEFAULT_PLANS: list[dict] = [
    {
        "code": "trial",
        "name_ar": "تجربة مجانية",
        "name_en": "Free trial",
        "price_monthly": 0,
        "price_yearly": 0,
        "minutes": 60,
        "lines": 1,
        "seats": 3,
        "trial_days": 14,
        "is_public": False,
        "sort": 0,
        "features": ["ai_calls", "crm", "followups"],
    },
    {
        "code": "starter",
        "name_ar": "البداية",
        "name_en": "Starter",
        "description_ar": "لعيادة أو متجر صغير يبدأ مع موظف مبيعات ذكي واحد.",
        "description_en": "For a small clinic or shop starting with one AI rep.",
        "price_monthly": 29900,
        "price_yearly": 299000,
        "minutes": 300,
        "lines": 1,
        "seats": 3,
        "sort": 1,
        "features": ["ai_calls", "crm", "followups", "sms_email"],
    },
    {
        "code": "growth",
        "name_ar": "النمو",
        "name_en": "Growth",
        "description_ar": "لفرق المبيعات التي تتصل يوميًا وتتابع على كل القنوات.",
        "description_en": "For sales teams calling daily and following up on every channel.",
        "price_monthly": 79900,
        "price_yearly": 799000,
        "minutes": 1500,
        "lines": 4,
        "seats": 10,
        "is_featured": True,
        "sort": 2,
        "features": ["ai_calls", "crm", "followups", "sms_email", "whatsapp", "reports", "live_listen"],
    },
    {
        "code": "scale",
        "name_ar": "التوسع",
        "name_en": "Scale",
        "description_ar": "لعدة فروع وحملات كبيرة مع دعم أولوية.",
        "description_en": "For multi-branch teams and large campaigns, with priority support.",
        "price_monthly": 199900,
        "price_yearly": 1999000,
        "minutes": 5000,
        "lines": 12,
        "seats": 30,
        "sort": 3,
        "features": [
            "ai_calls",
            "crm",
            "followups",
            "sms_email",
            "whatsapp",
            "reports",
            "live_listen",
            "api",
            "priority_support",
        ],
    },
    {
        "code": "enterprise",
        "name_ar": "المؤسسات",
        "name_en": "Enterprise",
        "description_ar": "للمستشفيات والجامعات: استضافة داخل المملكة، حدود مخصصة، اتفاقية خدمة.",
        "description_en": "Hospitals and universities: in-Kingdom hosting, custom limits, SLA.",
        "price_monthly": None,
        "price_yearly": None,
        "minutes": None,
        "lines": None,
        "seats": None,
        "sort": 4,
        "features": [
            "ai_calls",
            "crm",
            "followups",
            "sms_email",
            "whatsapp",
            "reports",
            "live_listen",
            "api",
            "priority_support",
            "sla",
            "dedicated_hosting",
        ],
    },
]


def ensure_plans(db: Session) -> None:
    """Seed the default price list once (idempotent; never overwrites edits)."""
    if db.execute(select(Plan.id).limit(1)).first() is not None:
        return
    # Two first requests at once must not both insert the list (transaction-scoped lock).
    db.execute(text("SELECT pg_advisory_xact_lock(727005)"))
    if db.execute(select(Plan.id).limit(1)).first() is not None:
        return
    for row in DEFAULT_PLANS:
        db.add(Plan(**row))
    db.flush()


def get_plan(db: Session, code: str) -> Plan | None:
    ensure_plans(db)
    return db.execute(select(Plan).where(Plan.code == code)).scalar_one_or_none()


def public_plans(db: Session) -> list[Plan]:
    ensure_plans(db)
    q = select(Plan).where(Plan.is_public.is_(True), Plan.is_active.is_(True)).order_by(Plan.sort)
    return list(db.execute(q).scalars())
