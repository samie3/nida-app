"""Per-company Google OAuth: minimal scopes per feature, signed state, encrypted tokens, auto refresh."""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from app import clock
from app.config import get_settings
from app.crypto import CryptoError, decrypt, encrypt
from app.google.client import AUTH_URL, GoogleAuthError, GoogleError, get_client
from app.models import GoogleConnection, PlatformSetting

FEATURES = ("calendar", "gmail", "contacts", "sheets", "drive")
BASE_SCOPES = ("openid", "https://www.googleapis.com/auth/userinfo.email")
# Smallest scopes that do the job. drive.file = only files Nida itself created (never the whole Drive).
FEATURE_SCOPES: dict[str, tuple[str, ...]] = {
    "calendar": (
        "https://www.googleapis.com/auth/calendar.events",
        "https://www.googleapis.com/auth/calendar.freebusy",
    ),
    "gmail": (
        "https://www.googleapis.com/auth/gmail.send",
        "https://www.googleapis.com/auth/gmail.readonly",
    ),
    "contacts": ("https://www.googleapis.com/auth/contacts.readonly",),
    # drive.file lets Nida create (and later update) ITS OWN report spreadsheets (8.4 export); it never
    # sees the company's other files. Import needs only spreadsheets.readonly (see FEATURE_REQUIRED).
    "sheets": (
        "https://www.googleapis.com/auth/spreadsheets.readonly",
        "https://www.googleapis.com/auth/drive.file",
    ),
    "drive": ("https://www.googleapis.com/auth/drive.file",),
}
DRIVE_FILE = "https://www.googleapis.com/auth/drive.file"
# Scopes a feature cannot work without (default: all of FEATURE_SCOPES). Sheets import stays on when the
# owner unticks the "create files" box; only the report export then asks to reconnect.
FEATURE_REQUIRED: dict[str, tuple[str, ...]] = {
    "sheets": ("https://www.googleapis.com/auth/spreadsheets.readonly",),
}
STATE_PURPOSE = "google_oauth"
STATE_MINUTES = 15


class GoogleUnavailable(Exception):
    """Google can't be used right now. `code` is shown to the user (translated in the web app)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def scopes_for(features: list[str]) -> list[str]:
    out = list(BASE_SCOPES)
    for f in FEATURES:
        if f in features:
            out += [s for s in FEATURE_SCOPES[f] if s not in out]
    return out


def redirect_uri() -> str:
    s = get_settings()
    return (s.google_redirect_base or s.app_url).rstrip("/") + "/api/google/oauth/callback"


def redirect_uris() -> list[str]:
    """Every redirect URI the platform owner must register on the Google OAuth client."""
    s = get_settings()
    out = [redirect_uri()]
    # The site can be opened on APP_URL while Google returns to GOOGLE_REDIRECT_BASE: list both.
    alt = s.app_url.rstrip("/") + "/api/google/oauth/callback"
    if alt not in out:
        out.append(alt)
    return out


def get_connection(db: Session) -> GoogleConnection | None:
    """The current company's connection (the session is tenant-scoped)."""
    return db.execute(select(GoogleConnection)).scalar_one_or_none()


# ------------------------------------------------------------------------- platform-wide client
PLATFORM_KEY = "google_oauth"


def _platform_row(db: Session | None) -> PlatformSetting | None:
    if db is None:
        return None
    return db.execute(select(PlatformSetting).where(PlatformSetting.key == PLATFORM_KEY)).scalar_one_or_none()


def platform_client(db: Session | None) -> tuple[str, str, str]:
    """(client_id, client_secret, source) of the one Google client every company uses.

    Set by the platform owner in the console (stored encrypted, wins) or by GOOGLE_CLIENT_ID /
    GOOGLE_CLIENT_SECRET in the environment. source is "console", "env" or "" (not set).
    """
    row = _platform_row(db)
    if row is not None and (row.value or {}).get("client_id") and row.encrypted_secret:
        try:
            return row.value["client_id"], decrypt(row.encrypted_secret), "console"
        except CryptoError:
            pass
    s = get_settings()
    if s.google_client_id and s.google_client_secret:
        return s.google_client_id, s.google_client_secret, "env"
    return "", "", ""


def has_own_client(conn: GoogleConnection | None) -> bool:
    return bool(conn is not None and conn.client_id and conn.encrypted_client_secret)


def client_credentials(conn: GoogleConnection, db: Session | None = None) -> tuple[str, str]:
    """The company's own client (advanced fallback) when it set one, else the platform client."""
    if has_own_client(conn):
        return conn.client_id, decrypt(conn.encrypted_client_secret)
    cid, secret, _ = platform_client(db or object_session(conn))
    return cid, secret


def has_client(conn: GoogleConnection | None, db: Session | None = None) -> bool:
    if has_own_client(conn):
        return True
    if db is None and conn is not None:
        db = object_session(conn)
    return bool(platform_client(db)[2])


# ------------------------------------------------------------------------------------------ state
def make_state(org_id: uuid.UUID, user_id: uuid.UUID, features: list[str], locale: str) -> str:
    now = datetime.now(UTC)
    claims = {
        "purpose": STATE_PURPOSE,
        "org": str(org_id),
        "sub": str(user_id),
        "features": [f for f in features if f in FEATURES],
        "locale": locale if locale in ("ar", "en") else "ar",
        "nonce": secrets.token_urlsafe(12),
        "iat": now,
        "exp": now + timedelta(minutes=STATE_MINUTES),
    }
    return jwt.encode(claims, get_settings().secret_key, algorithm="HS256")


def read_state(state: str) -> dict | None:
    try:
        claims = jwt.decode(state, get_settings().secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    return claims if claims.get("purpose") == STATE_PURPOSE else None


def authorize_url(conn: GoogleConnection, state: str, features: list[str]) -> str:
    client_id, _ = client_credentials(conn)
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri(),
        "response_type": "code",
        "scope": " ".join(scopes_for(features)),
        "access_type": "offline",  # we need a refresh token for nightly jobs
        "prompt": "consent",  # always return a refresh token, also on reconnect
        "include_granted_scopes": "true",
        "state": state,
    }
    return f"{AUTH_URL}?{urlencode(params)}"


# ------------------------------------------------------------------------------------------ tokens
def finish_connect(db: Session, conn: GoogleConnection, code: str, features: list[str], user_id) -> None:
    """Exchange the one-time code for tokens and store them encrypted."""
    client = get_client()
    client_id, client_secret = client_credentials(conn)
    tokens = client.exchange_code(client_id, client_secret, code, redirect_uri())
    granted = tokens.scope.split() if tokens.scope else scopes_for(features)
    if not tokens.refresh_token and not conn.encrypted_refresh_token:
        raise GoogleError(400, "no_refresh_token")
    if tokens.refresh_token:
        conn.encrypted_refresh_token = encrypt(tokens.refresh_token)
    conn.encrypted_access_token = encrypt(tokens.access_token)
    conn.access_expires_at = clock.now() + timedelta(seconds=max(60, tokens.expires_in))
    try:
        conn.account_email = (client.userinfo(tokens.access_token).get("email") or "")[:320]
    except GoogleError:
        conn.account_email = conn.account_email or ""
    conn.scopes = granted
    # A feature is only "on" if Google really granted all its scopes (the owner may untick boxes).
    conn.features = [
        f for f in features if all(s in granted for s in FEATURE_REQUIRED.get(f, FEATURE_SCOPES[f]))
    ]
    conn.status = "connected"
    conn.last_error = None
    conn.connected_at = clock.now()
    conn.connected_by = user_id


def access_token(db: Session, conn: GoogleConnection) -> str:
    """A valid access token, refreshed when it has less than a minute left.

    If Google refuses the refresh token (revoked, password change, 6 months unused, app in "testing"
    for more than 7 days) the connection is marked `error` and GoogleUnavailable("google_reconnect_needed")
    is raised: the owner must press Connect again.
    """
    if conn.status != "connected" or not conn.encrypted_refresh_token:
        raise GoogleUnavailable("google_not_connected")
    now = clock.now()
    if (
        conn.encrypted_access_token
        and conn.access_expires_at
        and conn.access_expires_at > now + timedelta(seconds=60)
    ):
        try:
            return decrypt(conn.encrypted_access_token)
        except CryptoError:
            pass
    client_id, client_secret = client_credentials(conn)
    try:
        tokens = get_client().refresh(client_id, client_secret, decrypt(conn.encrypted_refresh_token))
    except (GoogleAuthError, CryptoError) as exc:
        conn.status = "error"
        conn.last_error = "reconnect_needed"
        conn.encrypted_access_token = ""
        db.commit()
        raise GoogleUnavailable("google_reconnect_needed") from exc
    conn.encrypted_access_token = encrypt(tokens.access_token)
    conn.access_expires_at = now + timedelta(seconds=max(60, tokens.expires_in))
    if tokens.refresh_token:  # Google sometimes rotates it
        conn.encrypted_refresh_token = encrypt(tokens.refresh_token)
    db.flush()
    return tokens.access_token


def require(db: Session, feature: str) -> tuple[GoogleConnection, str]:
    """Connection + access token for a feature, or GoogleUnavailable with a clear code."""
    conn = get_connection(db)
    if conn is None or conn.status == "not_connected":
        raise GoogleUnavailable("google_not_connected")
    if conn.status == "error":
        raise GoogleUnavailable("google_reconnect_needed")
    if feature not in (conn.features or []):
        raise GoogleUnavailable("google_feature_off")
    return conn, access_token(db, conn)


def require_sheet_export(db: Session) -> tuple[GoogleConnection, str]:
    """Connection + token for writing report spreadsheets: Sheets switched on and drive.file granted.

    Connections made before the export existed have only spreadsheets.readonly: they keep importing,
    and the export answers `google_reconnect_for_export` (press Connect again, Sheets ticked).
    """
    conn = get_connection(db)
    if conn is None or conn.status == "not_connected":
        raise GoogleUnavailable("google_not_connected")
    if conn.status == "error":
        raise GoogleUnavailable("google_reconnect_needed")
    if "sheets" not in (conn.features or []):
        raise GoogleUnavailable("google_feature_off")
    if DRIVE_FILE not in (conn.scopes or []):
        raise GoogleUnavailable("google_reconnect_for_export")
    return conn, access_token(db, conn)


def disconnect(db: Session, conn: GoogleConnection) -> None:
    """Revoke at Google (best effort) and forget every token. Client id/secret stay for reconnecting."""
    client = get_client()
    for enc in (conn.encrypted_refresh_token, conn.encrypted_access_token):
        if enc:
            try:
                client.revoke(decrypt(enc))
            except (GoogleError, CryptoError):
                pass
    conn.encrypted_refresh_token = ""
    conn.encrypted_access_token = ""
    conn.access_expires_at = None
    conn.status = "not_connected"
    conn.scopes = []
    conn.features = []
    conn.account_email = ""
    conn.last_error = None
    conn.connected_at = None
    cal = dict(conn.calendar or {})
    cal.pop("sync_token", None)
    conn.calendar = cal
