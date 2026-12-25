"""Shared Customer-Care & Automated CRM Suite for all 5 AI Caller systems.

Zero external dependencies (stdlib only). Safe, toggleable, idempotent.
No hardcoded 'AI call' or 'call is recorded' disclosures anywhere.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.net_guard import UnsafeURL, safe_urlopen

AST_TZ = dt.timezone(dt.timedelta(hours=3))

SECRET_FIELDS = (
    "calcom_api_key",
    "google_access_token",
    "google_refresh_token",
    "apps_script_webhook_token",
)

# Empty = the company's own products/services (Business Workspace -> Services), see app/addon_brand.py.
# A price list typed into this add-on still wins.
DEFAULT_PRODUCT_KB: list[dict[str, Any]] = []


def _brand() -> dict[str, str]:
    """The company's own name/website (workspace profile, then brand config); empty outside the API."""
    try:
        from app.addon_brand import current_brand

        return current_brand()
    except Exception:
        return {"name": "", "name_en": "", "website": "", "domain": ""}


def _kit() -> dict[str, Any]:
    """The company's own products/profile; neutral (no products) outside the API."""
    try:
        from app.addon_brand import safe_kit

        return safe_kit()
    except Exception:
        return {"products": [], "has_products": False, "setup_href": "/workspace"}


def _own_catalog(value: Any) -> list[dict[str, Any]]:
    """The price list the company typed into this add-on ([] when empty or old sample list)."""
    if not isinstance(value, list) or not value:
        return []
    try:
        from app.addon_brand import is_legacy_sample

        if is_legacy_sample(value):
            return []
    except Exception:  # pragma: no cover
        pass
    return [x for x in value if isinstance(x, dict)]


def product_catalog(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """Price list used for quotes: typed in this add-on, else the company's own products, else none."""
    return _own_catalog(cfg.get("product_kb")) or list(_kit().get("products") or [])


DEFAULT_CARE_SETTINGS: dict[str, Any] = {
    "calendar_real_availability_check": True,
    "calendar_provider": "google",  # google | calcom | both
    "google_calendar_id": "primary",
    "google_access_token": "",
    "calcom_base_url": "https://api.cal.com",
    "calcom_api_key": "",
    "calcom_event_type_id": "",
    "auto_google_meet_link": True,
    "appointment_reminder_15m": True,
    "appointment_reminder_minutes": 15,
    "gentle_followup_reminders": True,
    "followup_interval_days": 3,  # 3 or 5
    "followup_send_mode": "approve_first",  # approve_first | auto_send
    "google_sheets_sync": False,
    "google_sheet_id": "",
    "google_contacts_sync": False,
    "apps_script_webhook": False,
    "apps_script_webhook_url": "",
    "apps_script_webhook_token": "",
    "auto_send_profile_and_quote": False,
    "quote_channels": ["whatsapp", "email"],
    "quote_send_mode": "approve_first",  # approve_first | auto_send
    "quote_language": "auto",  # auto (follow the client's language) | ar | en
    "company_profile_pdf_path": "",
    "company_name": "",  # empty = the company's own name from its workspace profile
    "company_website": "",  # empty = the company's own website
    "product_kb": DEFAULT_PRODUCT_KB,
    "saudi_pronunciation_norm": True,
    "voice_priority": [
        "gemini_live:Sulafat",
        "groq_orpheus:lulwa",
        "cartesia:Alia",
        "offline:nabra7m",
    ],
    "disabled_voices": [
        "edge-tts",
        "ar-SA-ZariyahNeural",
        "ar-SA-HamedNeural",
        "ar-AE-Hala",
        "polly",
        "chirp3",
        "nabra82m",
    ],
}


def _now_ast() -> dt.datetime:
    return dt.datetime.now(AST_TZ)


def _parse_iso(val: str) -> dt.datetime:
    s = val.strip().replace("Z", "+00:00")
    d = dt.datetime.fromisoformat(s)
    if d.tzinfo is None:
        d = d.replace(tzinfo=AST_TZ)
    return d.astimezone(AST_TZ)


def _default_http(
    method: str,
    url: str,
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
    timeout: int = 12,
) -> dict[str, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = {"User-Agent": "Nida-CustomerCare/1.0"}
    if body is not None:
        hdrs["Content-Type"] = "application/json"
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method.upper())
    try:
        # Typed-in URLs (booking API, Apps Script webhook): public http(s) only, no redirects.
        with safe_urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
            try:
                parsed = json.loads(raw) if raw else {}
            except Exception:
                parsed = {"raw": raw}
            return {"ok": 200 <= resp.status < 300, "status": resp.status, "data": parsed}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="ignore") if e.fp else str(e)
        return {"ok": False, "status": e.code, "error": raw[:400]}
    except UnsafeURL as e:
        return {"ok": False, "status": 0, "error": f"blocked_url:{e}"}
    except Exception as e:
        return {"ok": False, "status": 0, "error": str(e)[:400]}


def _mask_settings(cfg: dict[str, Any]) -> dict[str, Any]:
    out = dict(cfg)
    for k in SECRET_FIELDS:
        v = str(out.get(k) or "")
        out[k + "_set"] = bool(v)
        out[k] = ("****" + v[-4:]) if len(v) >= 6 else ("****" if v else "")
    return out


class CareStore:
    """Thread-safe JSON persistence for customer-care settings, reminders, and follow-ups."""

    def __init__(self, data_dir: str | Path):
        self.dir = Path(data_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.settings_path = self.dir / "customer_care_settings.json"
        self.queue_path = self.dir / "customer_care_queue.json"
        self.quotes_dir = self.dir / "quotations"
        self.quotes_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        if not self.settings_path.exists():
            self._write_json(self.settings_path, DEFAULT_CARE_SETTINGS)
        if not self.queue_path.exists():
            self._write_json(self.queue_path, {"reminders": [], "followups": [], "sync_log": []})

    def _read_json(self, p: Path, default: Any) -> Any:
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return default

    def _write_json(self, p: Path, data: Any) -> None:
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, p)

    def get_settings(self, masked: bool = False) -> dict[str, Any]:
        with self._lock:
            saved = self._read_json(self.settings_path, {})
            merged = dict(DEFAULT_CARE_SETTINGS)
            merged.update(saved)
            merged["product_kb"] = _own_catalog(merged.get("product_kb"))
            if not masked:
                return merged
            out = _mask_settings(merged)
            kit = _kit()
            # What quotes use while the price list above is empty, and where to add products.
            out["company_products"] = list(kit.get("products") or [])
            out["has_products"] = bool(out["product_kb"] or kit.get("has_products"))
            out["setup_href"] = kit.get("setup_href") or "/workspace"
            return out

    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            cur = self.get_settings(masked=False)
            for k, v in (patch or {}).items():
                if k in SECRET_FIELDS and isinstance(v, str) and v.startswith("****"):
                    continue  # preserve existing secret if masked value echoed back
                if k == "followup_interval_days":
                    try:
                        iv = int(v)
                        v = 5 if iv >= 5 else 3
                    except Exception:
                        v = 3
                if k == "appointment_reminder_minutes":
                    try:
                        v = max(5, min(120, int(v)))
                    except Exception:
                        v = 15
                if k == "quote_language":
                    v = v if v in ("auto", "ar", "en") else "auto"
                if k in DEFAULT_CARE_SETTINGS or k in SECRET_FIELDS:
                    cur[k] = v
            for k in ("company_products", "has_products", "setup_href"):
                cur.pop(k, None)  # read-only, derived from the company's own data
            self._write_json(self.settings_path, cur)
        return self.get_settings(masked=True)

    def get_queue(self) -> dict[str, Any]:
        with self._lock:
            return self._read_json(self.queue_path, {"reminders": [], "followups": [], "sync_log": []})

    def _save_queue(self, q: dict[str, Any]) -> None:
        with self._lock:
            self._write_json(self.queue_path, q)

    # ------------------------------------------------------------------ Availability & Booking
    def check_availability(
        self,
        start_iso: str,
        duration_minutes: int = 30,
        http_fn: Callable = _default_http,
    ) -> dict[str, Any]:
        cfg = self.get_settings(masked=False)
        start_dt = _parse_iso(start_iso)
        end_dt = start_dt + dt.timedelta(minutes=duration_minutes)

        if not cfg.get("calendar_real_availability_check", True):
            return {
                "checked": False,
                "available": True,
                "provider": "bypassed",
                "slot_start": start_dt.isoformat(),
                "slot_end": end_dt.isoformat(),
                "suggested_slots": [],
            }

        provider = (cfg.get("calendar_provider") or "google").lower()
        busy_windows: list[tuple[dt.datetime, dt.datetime]] = []
        checked_providers: list[str] = []

        # Google Calendar FreeBusy
        if provider in ("google", "both") and cfg.get("google_access_token"):
            cal_id = cfg.get("google_calendar_id") or "primary"
            day_end = start_dt + dt.timedelta(hours=8)
            resp = http_fn(
                "POST",
                "https://www.googleapis.com/calendar/v3/freeBusy",
                headers={"Authorization": f"Bearer {cfg['google_access_token']}"},
                body={
                    "timeMin": start_dt.isoformat(),
                    "timeMax": day_end.isoformat(),
                    "timeZone": "Asia/Riyadh",
                    "items": [{"id": cal_id}],
                },
            )
            if resp.get("ok"):
                checked_providers.append("google")
                cals = (resp.get("data") or {}).get("calendars", {})
                for item in (cals.get(cal_id) or {}).get("busy", []):
                    busy_windows.append((_parse_iso(item["start"]), _parse_iso(item["end"])))

        # Cal.com Slots API
        if provider in ("calcom", "both") and cfg.get("calcom_api_key") and cfg.get("calcom_event_type_id"):
            base = (cfg.get("calcom_base_url") or "https://api.cal.com").rstrip("/")
            qs = urllib.parse.urlencode(
                {
                    "eventTypeId": str(cfg["calcom_event_type_id"]),
                    "startTime": start_dt.isoformat(),
                    "endTime": (start_dt + dt.timedelta(hours=8)).isoformat(),
                    "timeZone": "Asia/Riyadh",
                }
            )
            resp = http_fn(
                "GET",
                f"{base}/v2/slots/available?{qs}",
                headers={
                    "Authorization": f"Bearer {cfg['calcom_api_key']}",
                    "cal-api-version": "2024-09-04",
                },
            )
            if resp.get("ok"):
                checked_providers.append("calcom")
                slots_map = (
                    ((resp.get("data") or {}).get("data") or {}).get("slots")
                    or (resp.get("data") or {}).get("slots")
                    or {}
                )
                cal_slots: list[dt.datetime] = []
                for day_list in slots_map.values() if isinstance(slots_map, dict) else []:
                    for s in day_list:
                        t = s.get("time") if isinstance(s, dict) else s
                        if t:
                            cal_slots.append(_parse_iso(t))
                exact = any(abs((s - start_dt).total_seconds()) < 120 for s in cal_slots)
                if not exact:
                    return {
                        "checked": True,
                        "available": False,
                        "provider": "+".join(checked_providers),
                        "slot_start": start_dt.isoformat(),
                        "slot_end": end_dt.isoformat(),
                        "suggested_slots": [s.isoformat() for s in cal_slots[:3]],
                    }

        if not checked_providers:
            return {
                "checked": False,
                "available": False,
                "reason": "calendar_not_connected",
                "provider": provider,
                "slot_start": start_dt.isoformat(),
                "slot_end": end_dt.isoformat(),
                "suggested_slots": [],
            }

        def overlaps(a0: dt.datetime, a1: dt.datetime) -> bool:
            return any(a0 < b1 and a1 > b0 for b0, b1 in busy_windows)

        if not overlaps(start_dt, end_dt):
            return {
                "checked": True,
                "available": True,
                "provider": "+".join(checked_providers),
                "slot_start": start_dt.isoformat(),
                "slot_end": end_dt.isoformat(),
                "suggested_slots": [],
            }

        # Suggest next 3 free slots in 30-min increments
        suggestions: list[str] = []
        probe = start_dt + dt.timedelta(minutes=30)
        for _ in range(16):
            p_end = probe + dt.timedelta(minutes=duration_minutes)
            if not overlaps(probe, p_end):
                suggestions.append(probe.isoformat())
                if len(suggestions) >= 3:
                    break
            probe += dt.timedelta(minutes=30)

        return {
            "checked": True,
            "available": False,
            "provider": "+".join(checked_providers),
            "slot_start": start_dt.isoformat(),
            "slot_end": end_dt.isoformat(),
            "suggested_slots": suggestions,
        }

    def book_appointment(
        self,
        lead_name: str,
        lead_phone: str,
        lead_email: str,
        start_iso: str,
        duration_minutes: int = 30,
        title: str = "اجتماع تعريفي",
        http_fn: Callable = _default_http,
    ) -> dict[str, Any]:
        cfg = self.get_settings(masked=False)
        avail = self.check_availability(start_iso, duration_minutes, http_fn=http_fn)
        if not avail.get("available"):
            return {"ok": False, "reason": avail.get("reason", "slot_busy"), "availability": avail}

        start_dt = _parse_iso(start_iso)
        end_dt = start_dt + dt.timedelta(minutes=duration_minutes)
        meet_link = ""
        event_id = "local-" + uuid.uuid4().hex[:10]
        provider = (cfg.get("calendar_provider") or "google").lower()

        if provider in ("google", "both") and cfg.get("google_access_token"):
            cal_id = urllib.parse.quote(cfg.get("google_calendar_id") or "primary", safe="")
            body: dict[str, Any] = {
                "summary": f"{title} - {lead_name}",
                "start": {"dateTime": start_dt.isoformat(), "timeZone": "Asia/Riyadh"},
                "end": {"dateTime": end_dt.isoformat(), "timeZone": "Asia/Riyadh"},
            }
            if lead_email:
                body["attendees"] = [{"email": lead_email}]
            if cfg.get("auto_google_meet_link", True):
                body["conferenceData"] = {
                    "createRequest": {
                        "requestId": uuid.uuid4().hex,
                        "conferenceSolutionKey": {"type": "hangoutsMeet"},
                    }
                }
            url = f"https://www.googleapis.com/calendar/v3/calendars/{cal_id}/events?conferenceDataVersion=1"
            resp = http_fn(
                "POST",
                url,
                headers={"Authorization": f"Bearer {cfg['google_access_token']}"},
                body=body,
            )
            if resp.get("ok"):
                data = resp.get("data") or {}
                event_id = data.get("id", event_id)
                meet_link = data.get("hangoutLink") or ""
                if not meet_link:
                    for ep in (data.get("conferenceData") or {}).get("entryPoints", []):
                        if ep.get("entryPointType") == "video" and ep.get("uri"):
                            meet_link = ep["uri"]
                            break

        elif provider == "calcom" and cfg.get("calcom_api_key") and cfg.get("calcom_event_type_id"):
            base = (cfg.get("calcom_base_url") or "https://api.cal.com").rstrip("/")
            resp = http_fn(
                "POST",
                f"{base}/v2/bookings",
                headers={
                    "Authorization": f"Bearer {cfg['calcom_api_key']}",
                    "cal-api-version": "2024-08-13",
                },
                body={
                    "eventTypeId": int(cfg["calcom_event_type_id"])
                    if str(cfg["calcom_event_type_id"]).isdigit()
                    else cfg["calcom_event_type_id"],
                    "start": start_dt.isoformat(),
                    "attendee": {
                        "name": lead_name or "عميل",
                        "email": lead_email or f"client@{_brand()['domain'] or 'example.com'}",
                        "timeZone": "Asia/Riyadh",
                    },
                },
            )
            if resp.get("ok"):
                data = (resp.get("data") or {}).get("data") or (resp.get("data") or {})
                event_id = str(data.get("uid") or data.get("id") or event_id)
                meet_link = data.get("meetingUrl") or (data.get("metadata") or {}).get("videoCallUrl") or ""

        reminder = None
        if cfg.get("appointment_reminder_15m", True):
            reminder = self.schedule_appointment_reminder(
                event_id=event_id,
                lead_name=lead_name,
                lead_phone=lead_phone,
                lead_email=lead_email,
                start_iso=start_dt.isoformat(),
                meet_link=meet_link,
            )

        time_str = start_dt.strftime("%I:%M %p")
        confirm_msg = f"حياك الله يا {lead_name or 'غالي'}، تم تأكيد موعدنا الساعة {time_str} بتوقيت الرياض."
        if meet_link:
            confirm_msg += f" هذا رابط الاجتماع: {meet_link}"

        return {
            "ok": True,
            "event_id": event_id,
            "slot_start": start_dt.isoformat(),
            "slot_end": end_dt.isoformat(),
            "meet_link": meet_link,
            "confirmation_message": confirm_msg,
            "reminder": reminder,
        }

    # ------------------------------------------------------------------ 15-min Appointment Reminders
    def schedule_appointment_reminder(
        self,
        event_id: str,
        lead_name: str,
        lead_phone: str,
        lead_email: str,
        start_iso: str,
        meet_link: str = "",
    ) -> dict[str, Any]:
        cfg = self.get_settings(masked=False)
        mins = int(cfg.get("appointment_reminder_minutes", 15))
        start_dt = _parse_iso(start_iso)
        send_at = start_dt - dt.timedelta(minutes=mins)
        msg = f"تذكير لطيف يا {lead_name or 'غالي'}، موعدنا بعد {mins} دقيقة بإذن الله."
        if meet_link:
            msg += f" رابط الدخول: {meet_link}"
        item = {
            "id": "rem-" + uuid.uuid4().hex[:10],
            "event_id": event_id,
            "lead_name": lead_name,
            "lead_phone": lead_phone,
            "lead_email": lead_email,
            "start_at": start_dt.isoformat(),
            "send_at": send_at.isoformat(),
            "minutes_before": mins,
            "meet_link": meet_link,
            "message": msg,
            "status": "scheduled",
        }
        q = self.get_queue()
        q.setdefault("reminders", []).append(item)
        self._save_queue(q)
        return item

    def due_reminders(self, now_iso: str | None = None) -> list[dict[str, Any]]:
        now = _parse_iso(now_iso) if now_iso else _now_ast()
        q = self.get_queue()
        return [
            r
            for r in q.get("reminders", [])
            if r.get("status") == "scheduled" and _parse_iso(r["send_at"]) <= now
        ]

    # ------------------------------------------------------------------ Gentle 3/5-Day Follow-ups
    def schedule_gentle_followup(
        self,
        lead_name: str,
        lead_phone: str,
        lead_email: str,
        tag: str,
        context_note: str = "",
        now_iso: str | None = None,
    ) -> dict[str, Any] | None:
        cfg = self.get_settings(masked=False)
        if not cfg.get("gentle_followup_reminders", True):
            return None
        tag_norm = (tag or "").strip().lower()
        if tag_norm not in ("interested", "callback", "ready_to_pay"):
            return None

        days = 5 if int(cfg.get("followup_interval_days", 3)) >= 5 else 3
        now = _parse_iso(now_iso) if now_iso else _now_ast()
        send_at = now + dt.timedelta(days=days)
        name = (lead_name or "").strip()
        greet = f"حياك الله يا {name}" if name else "حياك الله"

        if tag_norm == "callback":
            msg = f"{greet}، بس حبيت أتطمن عليك مثل ما اتفقنا. متى ما ناسبك وقت قصير نكمل كلامنا أنا حاضر وعلى راحتك."
        elif tag_norm == "ready_to_pay":
            msg = f"{greet}، بس حبيت أذكرك بلطف بخصوص الباقة اللي اخترتها. لو لسه حاب نبدأ أو عندك أي استفسار قبلها أنا موجود بأي وقت يناسبك."
        else:
            msg = f"{greet}، بس حبيت أتطمن عليك بخصوص تواصلنا قبل كم يوم. إذا لسه الموضوع يهمك أو تفضل نأجله لوقت ثاني، أبد براحتك."

        mode = cfg.get("followup_send_mode", "approve_first")
        item = {
            "id": "fu-" + uuid.uuid4().hex[:10],
            "lead_name": name,
            "lead_phone": lead_phone,
            "lead_email": lead_email,
            "tag": tag_norm,
            "interval_days": days,
            "send_mode": mode,
            "send_at": send_at.isoformat(),
            "message": msg,
            "context_note": context_note[:200],
            "status": "pending_approval" if mode == "approve_first" else "scheduled",
        }
        q = self.get_queue()
        q.setdefault("followups", []).append(item)
        self._save_queue(q)
        return item

    def due_followups(self, now_iso: str | None = None) -> list[dict[str, Any]]:
        now = _parse_iso(now_iso) if now_iso else _now_ast()
        q = self.get_queue()
        return [
            f
            for f in q.get("followups", [])
            if f.get("status") in ("scheduled", "pending_approval") and _parse_iso(f["send_at"]) <= now
        ]

    # ------------------------------------------------------------------ Google Sheets / Contacts / Apps Script Sync
    def sync_lead_to_google(
        self,
        lead: dict[str, Any],
        http_fn: Callable = _default_http,
    ) -> dict[str, Any]:
        cfg = self.get_settings(masked=False)
        out: dict[str, Any] = {"apps_script": "off", "sheets": "off", "contacts": "off"}

        if cfg.get("apps_script_webhook") and cfg.get("apps_script_webhook_url"):
            payload = dict(lead)
            if cfg.get("apps_script_webhook_token"):
                payload["token"] = cfg["apps_script_webhook_token"]
            r = http_fn("POST", cfg["apps_script_webhook_url"], body=payload)
            out["apps_script"] = "ok" if r.get("ok") else f"err:{r.get('status')}"

        if cfg.get("google_sheets_sync") and cfg.get("google_sheet_id") and cfg.get("google_access_token"):
            sid = urllib.parse.quote(cfg["google_sheet_id"], safe="")
            row = [
                _now_ast().isoformat(),
                lead.get("name", ""),
                lead.get("phone", ""),
                lead.get("email", ""),
                lead.get("stage", ""),
                lead.get("summary", ""),
                lead.get("appointment_at", ""),
            ]
            url = f"https://sheets.googleapis.com/v4/spreadsheets/{sid}/values/A1:append?valueInputOption=USER_ENTERED"
            r = http_fn(
                "POST",
                url,
                headers={"Authorization": f"Bearer {cfg['google_access_token']}"},
                body={"values": [row]},
            )
            out["sheets"] = "ok" if r.get("ok") else f"err:{r.get('status')}"

        if cfg.get("google_contacts_sync") and cfg.get("google_access_token"):
            r = http_fn(
                "POST",
                "https://people.googleapis.com/v1/people:createContact",
                headers={"Authorization": f"Bearer {cfg['google_access_token']}"},
                body={
                    "names": [{"givenName": lead.get("name") or "Lead"}],
                    "phoneNumbers": [{"value": lead.get("phone", "")}] if lead.get("phone") else [],
                    "emailAddresses": [{"value": lead.get("email", "")}] if lead.get("email") else [],
                },
            )
            out["contacts"] = "ok" if r.get("ok") else f"err:{r.get('status')}"

        return out

    # ------------------------------------------------------------------ Custom Quotation PDF + Company Profile
    def _select_items(self, requirements_text: str, cfg: dict[str, Any]) -> list[dict[str, Any]]:
        kb = product_catalog(cfg)
        if not kb:
            return []  # no products yet: the quote waits for the company's price list
        req_l = (requirements_text or "").lower()
        scored = []
        for item in kb:
            kws = [str(k).lower() for k in item.get("keywords", [])]
            score = sum(1 for kw in kws if kw in req_l)
            if score > 0:
                scored.append((score, item))
        if not scored:
            return [kb[0]]
        scored.sort(key=lambda pair: (pair[0], float(pair[1].get("price_sar", 0))), reverse=True)
        return [scored[0][1]]

    def generate_quotation_pdf(
        self,
        lead_name: str,
        lead_phone: str,
        requirements_text: str,
        custom_items: list[dict[str, Any]] | None = None,
        lang: str = "auto",
    ) -> dict[str, Any]:
        cfg = self.get_settings(masked=False)
        items = custom_items if custom_items else self._select_items(requirements_text, cfg)
        subtotal = sum(float(it.get("price_sar", 0)) * int(it.get("qty", 1)) for it in items)
        vat = round(subtotal * 0.15, 2)
        total = round(subtotal + vat, 2)
        quote_no = "Q-" + _now_ast().strftime("%Y%m%d") + "-" + uuid.uuid4().hex[:4].upper()
        pdf_path = self.quotes_dir / f"{quote_no}.pdf"

        if lang not in ("ar", "en"):  # the company's own quote language comes first
            lang = cfg.get("quote_language") or "auto"
        if lang not in ("ar", "en"):  # auto: Arabic when the client wrote in Arabic
            lang = "ar" if any(_is_rtl_char(ch) for ch in f"{lead_name}{requirements_text}") else "en"
        company = cfg.get("company_name") or _brand()["name_en"]
        site = cfg.get("company_website") or _brand()["website"] or "-"
        when = _now_ast().strftime("%Y-%m-%d %H:%M")
        rule = "----------------------------------------------------------------"
        if lang == "ar":
            lines = [
                f"عرض سعر  {quote_no}",
                f"من: {company}  ({site})",
                f"التاريخ: {when} بتوقيت الرياض",
                f"العميل: {lead_name or 'عميلنا العزيز'}   الجوال: {lead_phone or '-'}",
                rule,
                "البنود:",
            ]
            for idx, it in enumerate(items, 1):
                qty = int(it.get("qty", 1))
                price = float(it.get("price_sar", 0))
                nm = it.get("name", it.get("sku", f"ITEM-{idx}"))
                lines.append(f"{idx}) {nm} × {qty}  =  {price * qty:.2f} ريال")
            lines += [
                rule,
                f"المجموع قبل الضريبة: {subtotal:.2f} ريال",
                f"ضريبة القيمة المضافة 15٪: {vat:.2f} ريال",
                f"الإجمالي: {total:.2f} ريال",
                "العرض صالح 14 يوم. شكرًا لثقتك.",
            ]
        else:
            lines = [
                f"QUOTATION  {quote_no}",
                f"From: {company}  ({site})",
                f"Date: {when} AST",
                f"Client: {lead_name or 'Valued Client'}   Phone: {lead_phone or '-'}",
                rule,
                "Items:",
            ]
            for idx, it in enumerate(items, 1):
                qty = int(it.get("qty", 1))
                price = float(it.get("price_sar", 0))
                sku = it.get("sku", f"ITEM-{idx}")
                nm = it.get("name", sku)
                lines.append(f"  {idx}. [{sku}] {nm} x{qty}  =  {price * qty:.2f} SAR")
            lines += [
                rule,
                f"Subtotal: {subtotal:.2f} SAR",
                f"VAT (15%): {vat:.2f} SAR",
                f"TOTAL: {total:.2f} SAR",
                "Valid for 14 days. Thank you for your trust.",
            ]

        pdf = render_quote_pdf(lines, rtl=lang == "ar")
        pdf_path.write_bytes(pdf)

        return {
            "quote_no": quote_no,
            "pdf_path": str(pdf_path),
            "bytes": len(pdf),
            "subtotal_sar": subtotal,
            "vat_sar": vat,
            "total_sar": total,
            "items": items,
            "lang": lang,
            "lines": lines,
        }

    def prepare_profile_and_quote_bundle(
        self,
        lead_name: str,
        lead_phone: str,
        lead_email: str,
        requirements_text: str,
    ) -> dict[str, Any]:
        cfg = self.get_settings(masked=False)
        quote = self.generate_quotation_pdf(lead_name, lead_phone, requirements_text)
        attachments = [quote["pdf_path"]]
        prof = (cfg.get("company_profile_pdf_path") or "").strip()
        if prof and os.path.exists(prof):
            attachments.append(prof)
        mode = cfg.get("quote_send_mode", "approve_first")
        return {
            "enabled": bool(cfg.get("auto_send_profile_and_quote", False)),
            "send_mode": mode,
            "channels": cfg.get("quote_channels", ["whatsapp", "email"]),
            "recipient": {"name": lead_name, "phone": lead_phone, "email": lead_email},
            "quote": quote,
            "attachments": attachments,
            "message_ar": (
                f"حياك الله يا {lead_name or 'غالي'}، مرفق لك عرض السعر المخصص حسب طلبك ({quote['quote_no']} - الإجمالي {quote['total_sar']:.0f} ريال شامل الضريبة) مع البروفايل التعريفي. لأي استفسار حنا حاضرين."
                if quote["items"]
                else f"حياك الله يا {lead_name or 'غالي'}، مرفق لك البروفايل التعريفي، وبنرسل لك عرض السعر أول ما نعرف احتياجك بالضبط. لأي استفسار حنا حاضرين."
            ),
            "needs_products": not quote["items"],
            "setup_href": _kit().get("setup_href") or "/workspace",
            "status": "ready_for_approval" if mode == "approve_first" else "ready_to_send",
        }


# ---------------------------------------------------------------------- quote PDF rendering
_FONT_PATH = Path(__file__).parent / "fonts" / "DejaVuSans.ttf"  # Arabic + Latin glyphs, permissive license
_FONT_NAME = "NidaSans"


def _is_rtl_char(ch: str) -> bool:
    o = ord(ch)
    return 0x0590 <= o <= 0x08FF or 0xFB1D <= o <= 0xFDFF or 0xFE70 <= o <= 0xFEFF


def _rtl_base(text: str) -> bool:
    """A line is right-to-left when its first letter is Arabic."""
    for ch in text:
        if _is_rtl_char(ch):
            return True
        if ch.isalpha():
            return False
    return False


def visual_line(text: str) -> str:
    """Shape Arabic letters and put a line in left-to-right drawing order.

    Arabic is joined with arabic-reshaper. A line that starts in Arabic is drawn right-to-left with runs
    of Latin letters and digits kept in their own order; a line that starts in English stays
    left-to-right and only its Arabic words are turned (enough for names, items, prices and dates).
    """
    if not any(_is_rtl_char(c) for c in text):
        return text
    import arabic_reshaper

    shaped = arabic_reshaper.reshape(text)
    if not _rtl_base(text):
        import re

        return re.sub(
            r"[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufeff][\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufeff ]*",
            lambda m: m.group(0).rstrip()[::-1] + m.group(0)[len(m.group(0).rstrip()) :],
            shaped,
        )
    runs: list[list[str]] = []  # [kind, text]; kind "r" (Arabic/neutral) or "l" (Latin/digits)
    for ch in shaped:
        kind = (
            "l"
            if (ch.isascii() and ch.isalnum()) or (ch in ".,:/%-+" and runs and runs[-1][0] == "l")
            else "r"
        )
        if runs and runs[-1][0] == kind:
            runs[-1][1] += ch
        else:
            runs.append([kind, ch])
    mirror = str.maketrans("()[]{}<>", ")(][}{><")
    out = []
    for kind, chunk in reversed(runs):
        out.append(chunk if kind == "l" else chunk[::-1].translate(mirror))
    return "".join(out)


def render_quote_pdf(lines: list[str], rtl: bool = False) -> bytes:
    """One-page A4-ish PDF with an embedded font, so Arabic and English both print."""
    import io

    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    if _FONT_NAME not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(_FONT_NAME, str(_FONT_PATH)))
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792), invariant=1)
    y = 760
    for i, ln in enumerate(lines):
        size = 16 if i == 0 else 11
        c.setFont(_FONT_NAME, size)
        if rtl or _rtl_base(ln):
            c.drawRightString(562, y, visual_line(ln))
        else:
            c.drawString(50, y, visual_line(ln))
        y -= 24 if i == 0 else 18
        if y < 50:
            c.showPage()
            y = 760
    c.save()
    return buf.getvalue()
