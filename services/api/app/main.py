"""FastAPI application factory."""

import logging

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.billing.limits import LimitExceeded, SubscriptionInactive
from app.config import get_settings
from app.routers import health
from app.tenancy import TenantViolation


def create_app() -> FastAPI:
    s = get_settings()
    weak = s.secret_key.startswith("change-me") or len(s.secret_key) < 32  # noqa: S105
    if s.is_production and (weak or not s.encryption_key or s.encryption_key.startswith("change-me")):
        raise RuntimeError(
            "Set a strong SECRET_KEY (32+ chars) and ENCRYPTION_KEY before running in production"
        )
    if s.is_production and s.billing_provider == "fake":
        logging.getLogger("nida").warning("BILLING_PROVIDER=fake in production: payments are disabled.")
    if weak:
        logging.getLogger("nida").warning("SECRET_KEY is a placeholder. Change it in .env before real use.")
    app = FastAPI(
        title="Nida AI API",
        version="0.1.0",
        docs_url=None if s.is_production else "/docs",
        redoc_url=None,
        openapi_url=None if s.is_production else "/openapi.json",
    )
    # Strict CORS: only the configured web origins, with cookies.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-Requested-With"],
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(LimitExceeded)
    async def limit_exceeded(_: Request, exc: LimitExceeded):
        detail = {"code": "plan_limit_reached", "metric": exc.metric, "limit": exc.limit, "used": exc.used}
        return JSONResponse({"detail": detail}, status_code=402)

    @app.exception_handler(SubscriptionInactive)
    async def subscription_inactive(_: Request, exc: SubscriptionInactive):
        return JSONResponse(
            {"detail": {"code": "subscription_inactive", "status": exc.status}}, status_code=402
        )

    @app.exception_handler(TenantViolation)
    async def tenant_violation(_: Request, __: TenantViolation):
        return JSONResponse({"detail": "not_found"}, status_code=404)

    app.include_router(health.router)
    # 2026-12-22 add-on routers. Their handlers take no auth context, so the guard is applied here:
    # every route needs a signed-in user; reads need viewer, changes need admin (call rules: agent,
    # matching who may edit them on the Calls screen).
    from app.addon_scope import org_guard
    from app.models import Role
    from app.routers import ab_hormozi as _ab_router
    from app.routers import addons as _addons_router
    from app.routers import call_controls as _lcc_router
    from app.routers import call_intelligence as _ci_router
    from app.routers import customer_care as _cc_router
    from app.routers import smart_keys as _smart_keys_router
    from app.routers import smart_ops as _smart_ops_router
    from app.routers import social_outreach as _so_router
    from app.routers import unified_inbox as _ui_router

    # org_guard = require_role_by_method + binds the company, so each add-on uses that company's settings.
    admin_guard = [Depends(org_guard(Role.admin))]
    for addon in (
        _so_router,
        _cc_router,
        _smart_ops_router,
        _ui_router,
        _ab_router,
        _lcc_router,
        _addons_router,
        _smart_keys_router,
    ):
        app.include_router(addon.router, dependencies=admin_guard)
    app.include_router(_ci_router.router, dependencies=[Depends(org_guard(Role.agent))])
    for router in _feature_routers():  # every feature router enforces auth + tenant scope itself
        app.include_router(router)
    return app


def _feature_routers():
    from app.routers import (
        agents,
        auth,
        billing,
        calls,
        campaigns,
        compliance,
        crm,
        dashboard,
        google,
        imports,
        inbox,
        integrations,
        internal,
        internal_calls,
        internal_google,
        internal_phase3,
        internal_smart,
        internal_usage,
        knowledge,
        lines,
        onboarding,
        platform,
        public,
        reports,
        settings,
        signup,
        smart,
        supervise,
        users,
        voice,
        webhooks,
        workspace,
    )
    from app.routers import automations as automations_router
    from app.routers import calendar as calendar_router

    modules = [
        auth,
        platform,
        users,
        settings,
        workspace,
        knowledge,
        crm,
        imports,
        dashboard,
        integrations,
        agents,
        voice,
        internal,
    ]
    # Phase 2: phone lines, campaigns, calls, call rules, and service-to-service endpoints.
    modules += [lines, campaigns, calls, compliance, internal_calls]
    # SIM Box pairing + live setup checklist (Connect SIM Box wizard).
    from app.routers import simbox

    modules += [simbox]
    # Phase 5: sign-up, onboarding, billing, public landing data, service-to-service usage.
    modules += [signup, onboarding, billing, public, internal_usage]
    # Platform: CRM screens (board, deals, companies) and PDPL / sensitive-mode tools.
    from app.routers import crm_views, privacy

    modules += [crm_views, privacy]
    # Phase 3: messaging + inbox, automations, calendar, reports, live supervision, webhooks.
    modules += [inbox, automations_router, calendar_router, reports, supervise, webhooks, internal_phase3]
    # Google Workspace: per-company OAuth, Calendar, Gmail, Contacts, Sheets, Drive backup.
    modules += [google, internal_google]
    # Phase 4: smart upgrades (best time, A/B, reactivation, research, sparring, coaching, shadow, meters).
    modules += [smart, internal_smart]
    # WhatsApp linked by QR (wa-bridge sidecar): user endpoints + bridge -> API callbacks.
    # Two-way sync between the PC copy and the online copy.
    from app.routers import sync, whatsapp_qr

    modules += [sync]
    # Social DMs & auto-commenting (Instagram, X, TikTok; WhatsApp through the messaging channel).
    from app.routers import social

    modules += [social]
    return [m.router for m in modules] + [sync.owner, whatsapp_qr.router, whatsapp_qr.internal]


app = create_app()
