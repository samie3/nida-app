"""Official platform APIs for social DMs and comment replies: Instagram (Meta Graph), X (API v2), TikTok.

Every call goes through `get_client()`. With SOCIAL_CLIENT=fake (or MESSAGING_TRANSPORT=fake) a
`FakeSocial` answers instead (tests, demos without keys). Nothing here launches a browser.

What each official API allows (Dec 2026):
* Instagram (professional account linked to a Facebook page): read + send DMs (24 h window), read
  comments, reply to comments. Webhooks push new DMs and comments.
* X: send/read DMs and reply to posts with OAuth 2.0 user tokens. DMs and reading mentions need an
  X developer plan that includes them; the API answers 403 otherwise ("x_access_level").
* TikTok: Login Kit connects the account. TikTok's public API offers no DMs and no comment replies
  for regular accounts, so those actions are reported as unsupported instead of being faked.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import threading
import uuid
from dataclasses import dataclass, field
from urllib.parse import urlencode

import httpx

from app.config import get_settings

GRAPH = "https://graph.facebook.com/v21.0"
META_DIALOG = "https://www.facebook.com/v21.0/dialog/oauth"
META_SCOPES = (
    "instagram_basic",
    "instagram_manage_messages",
    "instagram_manage_comments",
    "pages_show_list",
    "pages_manage_metadata",
    "pages_read_engagement",
    "business_management",
)
X_AUTH = "https://x.com/i/oauth2/authorize"
X_API = "https://api.x.com/2"
X_SCOPES = ("tweet.read", "tweet.write", "users.read", "dm.read", "dm.write", "offline.access")
TIKTOK_AUTH = "https://www.tiktok.com/v2/auth/authorize/"
TIKTOK_API = "https://open.tiktokapis.com/v2"
TIKTOK_SCOPES = ("user.info.basic",)

# What the official API lets Nida do on each platform.
CAPABILITIES: dict[str, dict[str, bool]] = {
    "instagram": {"dm": True, "comments": True},
    "x": {"dm": True, "comments": True},
    "tiktok": {"dm": False, "comments": False},
    "whatsapp": {"dm": True, "comments": False},
}


class SocialError(Exception):
    """A platform refused or failed. `code` is a short reason the web app translates."""

    def __init__(self, code: str, status: int = 0):
        super().__init__(code)
        self.code = code
        self.status = status


@dataclass
class Connected:
    access_token: str
    external_id: str
    handle: str
    page_id: str = ""
    refresh_token: str = ""
    expires_in: int = 0


@dataclass
class Incoming:
    """A DM or a comment read from a platform (poll) or pushed by a webhook."""

    kind: str  # dm | comment
    id: str
    author_id: str
    author_handle: str
    text: str
    post_id: str = ""


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return verifier, challenge


def authorize_url(platform: str, app_id: str, redirect: str, state: str, challenge: str = "") -> str:
    if platform == "instagram":
        q = {
            "client_id": app_id,
            "redirect_uri": redirect,
            "state": state,
            "response_type": "code",
            "scope": ",".join(META_SCOPES),
        }
        return f"{META_DIALOG}?{urlencode(q)}"
    if platform == "x":
        q = {
            "response_type": "code",
            "client_id": app_id,
            "redirect_uri": redirect,
            "scope": " ".join(X_SCOPES),
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        return f"{X_AUTH}?{urlencode(q)}"
    if platform == "tiktok":
        q = {
            "client_key": app_id,
            "redirect_uri": redirect,
            "state": state,
            "response_type": "code",
            "scope": ",".join(TIKTOK_SCOPES),
        }
        return f"{TIKTOK_AUTH}?{urlencode(q)}"
    raise SocialError("unknown_platform")


# ------------------------------------------------------------------------------------------- HTTP
def _graph_code(r: httpx.Response) -> int:
    """Meta reports an expired / revoked token as HTTP 400 with error code 190."""
    try:
        return int(((r.json() or {}).get("error") or {}).get("code") or 0)
    except (ValueError, TypeError, AttributeError):
        return 0


class HttpSocial:
    def __init__(self, timeout: float = 15):
        self.timeout = timeout

    def _req(self, method: str, url: str, **kw) -> dict:
        try:
            with httpx.Client(timeout=self.timeout, trust_env=False) as c:
                r = c.request(method, url, **kw)
        except httpx.TimeoutException as exc:
            raise SocialError("timeout") from exc
        except httpx.HTTPError as exc:
            raise SocialError("unreachable") from exc
        if r.status_code == 429:
            raise SocialError("rate_limited", 429)
        if r.status_code == 401 or (r.status_code == 400 and _graph_code(r) == 190):
            raise SocialError("reconnect_needed", r.status_code)
        if r.status_code == 403:
            raise SocialError("x_access_level" if "api.x.com" in url else "no_permission", 403)
        if r.status_code >= 400:
            raise SocialError("platform_error", r.status_code)
        try:
            return r.json()
        except ValueError:
            return {}

    # ---- connect
    def exchange(
        self, platform: str, app_id: str, secret: str, code: str, redirect: str, verifier: str
    ) -> Connected:
        if platform == "instagram":
            tok = self._req(
                "GET",
                f"{GRAPH}/oauth/access_token",
                params={"client_id": app_id, "client_secret": secret, "redirect_uri": redirect, "code": code},
            )
            long = self._req(
                "GET",
                f"{GRAPH}/oauth/access_token",
                params={
                    "grant_type": "fb_exchange_token",
                    "client_id": app_id,
                    "client_secret": secret,
                    "fb_exchange_token": tok.get("access_token", ""),
                },
            )
            pages = self._req(
                "GET",
                f"{GRAPH}/me/accounts",
                params={
                    "fields": "id,name,access_token,instagram_business_account{id,username}",
                    "access_token": long.get("access_token", ""),
                },
            )
            for p in pages.get("data") or []:
                ig = p.get("instagram_business_account") or {}
                if ig.get("id"):
                    try:  # ask Meta to push DMs to our webhook (best effort; the app dashboard can do it too)
                        self._req(
                            "POST",
                            f"{GRAPH}/{p['id']}/subscribed_apps",
                            params={
                                "subscribed_fields": "messages,feed",
                                "access_token": p.get("access_token"),
                            },
                        )
                    except SocialError:
                        pass
                    return Connected(
                        access_token=p.get("access_token", ""),
                        external_id=str(ig["id"]),
                        handle=ig.get("username", ""),
                        page_id=str(p["id"]),
                    )
            raise SocialError("no_instagram_business_account")
        if platform == "x":
            tok = self._req(
                "POST",
                f"{X_API}/oauth2/token",
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect,
                    "code_verifier": verifier,
                    "client_id": app_id,
                },
                auth=(app_id, secret),
            )
            me = self._req(
                "GET", f"{X_API}/users/me", headers={"Authorization": f"Bearer {tok['access_token']}"}
            )
            d = me.get("data") or {}
            return Connected(
                access_token=tok["access_token"],
                refresh_token=tok.get("refresh_token", ""),
                expires_in=int(tok.get("expires_in") or 0),
                external_id=str(d.get("id", "")),
                handle=d.get("username", ""),
            )
        if platform == "tiktok":
            tok = self._req(
                "POST",
                f"{TIKTOK_API}/oauth/token/",
                data={
                    "client_key": app_id,
                    "client_secret": secret,
                    "code": code,
                    "grant_type": "authorization_code",
                    "redirect_uri": redirect,
                },
            )
            info = self._req(
                "GET",
                f"{TIKTOK_API}/user/info/",
                params={"fields": "open_id,display_name"},
                headers={"Authorization": f"Bearer {tok.get('access_token', '')}"},
            )
            u = (info.get("data") or {}).get("user") or {}
            return Connected(
                access_token=tok.get("access_token", ""),
                refresh_token=tok.get("refresh_token", ""),
                expires_in=int(tok.get("expires_in") or 0),
                external_id=str(tok.get("open_id") or u.get("open_id", "")),
                handle=u.get("display_name", ""),
            )
        raise SocialError("unknown_platform")

    # ---- actions
    def send_dm(
        self, platform: str, token: str, account_id: str, to_id: str, text: str, page_id: str = ""
    ) -> str:
        if platform == "instagram":
            r = self._req(
                "POST",
                f"{GRAPH}/{page_id or 'me'}/messages",
                params={"access_token": token},
                json={"recipient": {"id": to_id}, "message": {"text": text}},
            )
            return str(r.get("message_id", ""))
        if platform == "x":
            r = self._req(
                "POST",
                f"{X_API}/dm_conversations/with/{to_id}/messages",
                headers={"Authorization": f"Bearer {token}"},
                json={"text": text},
            )
            return str((r.get("data") or {}).get("dm_event_id", ""))
        raise SocialError("unsupported")

    def reply_comment(self, platform: str, token: str, comment_id: str, text: str) -> str:
        if platform == "instagram":
            r = self._req(
                "POST", f"{GRAPH}/{comment_id}/replies", params={"access_token": token, "message": text}
            )
            return str(r.get("id", ""))
        if platform == "x":
            r = self._req(
                "POST",
                f"{X_API}/tweets",
                headers={"Authorization": f"Bearer {token}"},
                json={"text": text, "reply": {"in_reply_to_tweet_id": comment_id}},
            )
            return str((r.get("data") or {}).get("id", ""))
        raise SocialError("unsupported")

    def poll(self, platform: str, token: str, account_id: str, since: dict) -> list[Incoming]:
        """X has no free push: read new mentions (comments) and DMs since the last ids."""
        if platform != "x":
            return []
        auth = {"Authorization": f"Bearer {token}"}
        out: list[Incoming] = []
        params = {"expansions": "author_id", "user.fields": "username", "max_results": 20}
        if since.get("mention"):
            params["since_id"] = since["mention"]
        m = self._req("GET", f"{X_API}/users/{account_id}/mentions", headers=auth, params=params)
        users = {u["id"]: u.get("username", "") for u in (m.get("includes") or {}).get("users", [])}
        for t in m.get("data") or []:
            out.append(
                Incoming(
                    "comment",
                    t["id"],
                    t.get("author_id", ""),
                    users.get(t.get("author_id"), ""),
                    t.get("text", ""),
                    t.get("conversation_id", ""),
                )
            )
        d = self._req(
            "GET",
            f"{X_API}/dm_events",
            headers=auth,
            params={"dm_event.fields": "sender_id,text", "event_types": "MessageCreate", "max_results": 20},
        )
        for e in d.get("data") or []:
            if e.get("sender_id") == account_id or (
                str(since.get("dm") or "").isdigit()
                and str(e["id"]).isdigit()
                and int(e["id"]) <= int(since["dm"])
            ):
                continue
            out.append(Incoming("dm", e["id"], e.get("sender_id", ""), "", e.get("text", "")))
        return out


# ------------------------------------------------------------------------------------------- fake
@dataclass
class FakeSocial:
    sent: list[dict] = field(default_factory=list)
    inbox: list[Incoming] = field(default_factory=list)  # what the next poll returns
    fail_next: list[SocialError] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def _maybe_fail(self) -> None:
        if self.fail_next:
            raise self.fail_next.pop(0)

    def exchange(self, platform, app_id, secret, code, redirect, verifier) -> Connected:
        self._maybe_fail()
        return Connected(
            access_token=f"fake-token-{platform}",
            refresh_token="fake-refresh" if platform != "instagram" else "",
            expires_in=7200 if platform != "instagram" else 0,
            external_id=f"{platform}-acct-1",
            handle=f"demo_{platform}",
            page_id="page-1" if platform == "instagram" else "",
        )

    def send_dm(self, platform, token, account_id, to_id, text, page_id="") -> str:
        if not CAPABILITIES[platform]["dm"]:
            raise SocialError("unsupported")
        with self._lock:
            self._maybe_fail()
            self.sent.append({"kind": "dm", "platform": platform, "to": to_id, "text": text})
        return f"fake-dm-{uuid.uuid4().hex[:10]}"

    def reply_comment(self, platform, token, comment_id, text) -> str:
        if not CAPABILITIES[platform]["comments"]:
            raise SocialError("unsupported")
        with self._lock:
            self._maybe_fail()
            self.sent.append({"kind": "comment", "platform": platform, "to": comment_id, "text": text})
        return f"fake-reply-{uuid.uuid4().hex[:10]}"

    def poll(self, platform, token, account_id, since) -> list[Incoming]:
        with self._lock:
            out, self.inbox = list(self.inbox), []
        return out

    def clear(self) -> None:
        with self._lock:
            self.sent.clear()
            self.inbox.clear()
            self.fail_next.clear()


FAKE_SOCIAL = FakeSocial()


def get_client():
    s = get_settings()
    if s.social_client == "fake" or s.messaging_transport == "fake":
        return FAKE_SOCIAL
    return HttpSocial()
