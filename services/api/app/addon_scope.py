"""Per-company add-on engines.

The 2026-12-22 add-ons (call intelligence, call controls, inbox, A/B, care, social, EC25 add-ons, smart ops,
smart keys) were written as one global engine with JSON/SQLite files in one folder, so every company shared
the same settings. This module keeps those engines as written and makes them per company:

* `bind_org` (the add-on routers' guard) puts the signed-in user's org id in a context variable.
* `OrgEngines(...)` stands in for the old global engine. Every attribute is looked up on that company's
  own engine, built on first use in its own folder `<base>/org_<org id>`.
* The add-on's settings files (`files=`) are kept in Postgres (`org_addon_settings`): written into the
  company folder before its engine is built, and saved back after every engine call that changed them.
  Add-ons holding passwords or API keys (`secret=True`) are stored encrypted.

A company with no saved row starts from the engine's own defaults, so defaults are unchanged.
"""

from __future__ import annotations

import contextvars
import hashlib
import json
import logging
import os
import threading
import uuid
from collections.abc import Callable
from typing import Any

from fastapi import Depends

from app.deps import TenantContext, require_role_by_method
from app.models import Role

log = logging.getLogger(__name__)

_current_org: contextvars.ContextVar[uuid.UUID | None] = contextvars.ContextVar(
    "nida_addon_org", default=None
)


class NoCompany(RuntimeError):
    """An add-on engine was used outside a signed-in request (no company to pick)."""


def current_org_id() -> uuid.UUID:
    org_id = _current_org.get()
    if org_id is None:
        raise NoCompany("add-on used without a company")
    return org_id


def set_current_org(org_id: uuid.UUID | None) -> contextvars.Token:
    return _current_org.set(org_id)


def org_guard(write_minimum: Role, read_minimum: Role = Role.viewer):
    """Router guard: same roles as `require_role_by_method`, and binds the company for the add-on engines.

    It is async on purpose: a value set here is copied into the thread the (sync) endpoint runs in."""

    async def bind_org(
        ctx: TenantContext = Depends(require_role_by_method(write_minimum, read_minimum)),
    ) -> TenantContext:
        _current_org.set(ctx.org_id)
        return ctx

    return bind_org


# ---------------- Postgres store ----------------
def load_addon_data(db, org_id: uuid.UUID, addon: str) -> dict | None:
    """Saved files of one add-on for one company, or None when the company never changed it."""
    from sqlalchemy import select

    from app.models import OrgAddonSettings

    row = db.execute(
        select(OrgAddonSettings).where(OrgAddonSettings.org_id == org_id, OrgAddonSettings.addon == addon)
    ).scalar_one_or_none()
    if row is None:
        return None
    return _decode(row.data)


def save_addon_data(db, org_id: uuid.UUID, addon: str, files: dict, secret: bool = False) -> None:
    from sqlalchemy import select

    from app.models import OrgAddonSettings

    data = _encode(files, secret)
    row = db.execute(
        select(OrgAddonSettings).where(OrgAddonSettings.org_id == org_id, OrgAddonSettings.addon == addon)
    ).scalar_one_or_none()
    if row is None:
        db.add(OrgAddonSettings(org_id=org_id, addon=addon, data=data))
    else:
        row.data = data
    db.commit()


def _encode(files: dict, secret: bool) -> dict:
    if not secret:
        return {"files": files}
    from app.crypto import encrypt

    return {"enc": encrypt(json.dumps(files, ensure_ascii=False))}


def _decode(data: dict | None) -> dict:
    if not isinstance(data, dict):
        return {}
    if "enc" in data:
        from app.crypto import decrypt

        try:
            out = json.loads(decrypt(str(data["enc"])))
        except Exception:  # noqa: BLE001 (wrong key: start from defaults rather than crash)
            log.warning("add-on settings could not be decrypted; using defaults")
            return {}
        return out if isinstance(out, dict) else {}
    files = data.get("files")
    return files if isinstance(files, dict) else {}


def _session_for(org_id: uuid.UUID):
    from app.db import SessionLocal
    from app.tenancy import scope_session

    return scope_session(SessionLocal(), org_id)


# ---------------- per-company engines ----------------
class OrgEngines:
    """Proxy standing in for a former global add-on engine; resolves to the current company's engine."""

    def __init__(
        self,
        addon: str,
        base_dir: str | Callable[[], str],
        factory: Callable[[str], Any],
        files: tuple[str, ...] = (),
        secret: bool = False,
    ) -> None:
        object.__setattr__(self, "_addon", addon)
        object.__setattr__(self, "_base_dir", base_dir)
        object.__setattr__(self, "_factory", factory)
        object.__setattr__(self, "_files", tuple(files))
        object.__setattr__(self, "_secret", secret)
        object.__setattr__(self, "_engines", {})
        object.__setattr__(self, "_digests", {})
        object.__setattr__(self, "_lock", threading.RLock())

    # -- folders --
    def base(self) -> str:
        b = self._base_dir
        return b() if callable(b) else b

    def dir_for(self, org_id: uuid.UUID) -> str:
        return os.path.join(self.base(), f"org_{org_id}")

    def current_dir(self) -> str:
        d = self.dir_for(current_org_id())
        os.makedirs(d, exist_ok=True)
        return d

    # -- engines --
    def engine_for(self, org_id: uuid.UUID) -> Any:
        with self._lock:
            eng = self._engines.get(org_id)
            if eng is None:
                d = self.dir_for(org_id)
                os.makedirs(d, exist_ok=True)
                self._hydrate(org_id, d)
                eng = self._factory(d)
                self._engines[org_id] = eng
                self._digests[org_id] = self._digest(d)
            return eng

    def current(self) -> Any:
        return self.engine_for(current_org_id())

    def reset(self) -> None:
        """Forget every cached engine (tests; or after settings changed on another server)."""
        with self._lock:
            self._engines.clear()
            self._digests.clear()

    def _hydrate(self, org_id: uuid.UUID, d: str) -> None:
        if not self._files:
            return
        try:
            with _session_for(org_id) as db:
                saved = load_addon_data(db, org_id, self._addon)
        except Exception:  # noqa: BLE001 (no DB: keep whatever is in the company folder)
            log.warning("add-on %s: could not read saved settings", self._addon, exc_info=True)
            return
        if not saved:
            return
        for name in self._files:
            if name in saved:
                tmp = os.path.join(d, name + ".hydrate.tmp")
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(saved[name], fh, ensure_ascii=False, indent=2)
                os.replace(tmp, os.path.join(d, name))

    def _read_files(self, d: str) -> dict:
        out: dict = {}
        for name in self._files:
            p = os.path.join(d, name)
            if os.path.isfile(p):
                try:
                    with open(p, encoding="utf-8") as fh:
                        out[name] = json.load(fh)
                except (OSError, ValueError):
                    continue
        return out

    def _digest(self, d: str) -> str:
        return hashlib.sha256(json.dumps(self._read_files(d), sort_keys=True).encode()).hexdigest()

    def persist(self, org_id: uuid.UUID) -> bool:
        """Save the company's settings files to Postgres when they changed. Returns True when saved."""
        if not self._files:
            return False
        d = self.dir_for(org_id)
        with self._lock:
            files = self._read_files(d)
            digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
            if not files or digest == self._digests.get(org_id):
                return False
            with _session_for(org_id) as db:
                save_addon_data(db, org_id, self._addon, files, self._secret)
            self._digests[org_id] = digest
            return True

    # -- proxying --
    def __getattr__(self, name: str) -> Any:
        org_id = current_org_id()
        target = getattr(self.engine_for(org_id), name)
        if not callable(target):
            return target
        proxy = self

        def call(*args: Any, **kwargs: Any) -> Any:
            try:
                return target(*args, **kwargs)
            finally:
                try:
                    proxy.persist(org_id)
                except Exception:  # noqa: BLE001 (the engine call itself worked; log the save)
                    log.warning("add-on %s: could not save settings", proxy._addon, exc_info=True)

        return call

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(self.current(), name, value)
