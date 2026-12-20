"""Two-way sync between two Nida copies (app/sync): export, last-write-wins upserts, tombstones,
parents before children, unique clashes, paging, the full PC-side run, the peer endpoints and the
standby copy stepping aside while the PC is around."""

import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.config import get_settings
from app.db import SessionLocal, get_engine
from app.models import Base, Contact
from app.sync import engine as se
from app.sync import runner
from app.tenancy import scope_session
from tests.helpers import make_org

TOKEN = "sync-token-for-tests-0123456789abcdef"
HDR = {"X-Sync-Token": TOKEN}


@pytest.fixture(scope="module")
def peer_engine(migrated_db):
    """A second, empty database with the same schema: the 'other copy'."""
    main = get_engine()
    url = make_url(str(main.url.render_as_string(hide_password=False)))
    peer_name = f"{url.database}_peer"
    main.dispose()
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{peer_name}"'))
        c.execute(text(f'CREATE DATABASE "{peer_name}" TEMPLATE "{url.database}"'))
    peer = create_engine(url.set(database=peer_name), future=True)
    yield peer
    peer.dispose()
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{peer_name}" WITH (FORCE)'))
    admin.dispose()


@pytest.fixture
def peer(peer_engine):
    names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with peer_engine.begin() as c:
        c.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    return peer_engine


@pytest.fixture
def sync_on(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "sync_token", TOKEN)
    monkeypatch.setattr(s, "sync_peer_url", "https://online.example")
    return s


def add_contact(org_id, name, phone=None) -> uuid.UUID:
    with SessionLocal() as db:
        scope_session(db, org_id)
        c = Contact(full_name=name, phone=phone)
        db.add(c)
        db.commit()
        return c.id


def copy_all(src, dst, limit=1000, secrets=True) -> dict:
    """Move every change from src to dst, page by page. Returns the summed stats."""
    total = se.ApplyStats()
    cursor: dict = {}
    for _ in range(200):
        with src.begin() as c:
            page = se.export_changes(c, cursor, limit, include_secrets=secrets)
        with dst.begin() as c:
            total.add(se.apply_changes(c, page["rows"], page["tombstones"], secrets))
        cursor = page["cursor"]
        if not page["more"]:
            return total.as_dict()
    raise AssertionError("paging never ended")


def count(engine, table, where="TRUE", **params) -> int:
    with engine.begin() as c:
        return c.execute(text(f'SELECT count(*) FROM "{table}" WHERE {where}'), params).scalar()  # noqa: S608


def name_of(engine, cid) -> str | None:
    with engine.begin() as c:
        return c.execute(text("SELECT full_name FROM contacts WHERE id = :i"), {"i": cid}).scalar()


# ----------------------------------------------------------------------------- registry


def test_synced_tables_skip_bookkeeping_and_mark_secret_tables():
    tables = se.table_map()
    assert "contacts" in tables and "orgs" in tables and "users" in tables
    assert not {"sync_tombstones", "sync_state", "email_tokens"} & set(tables)
    assert tables["notification_reads"].stamp == "read_at"
    assert tables["api_keys"].secret and tables["google_connections"].secret
    assert not tables["contacts"].secret
    assert tables["orgs"].order < tables["users"].order < tables["contacts"].order


def test_every_synced_table_has_the_delete_trigger():
    with get_engine().begin() as c:
        se.ensure_triggers(c)
        have = {
            r[0]
            for r in c.execute(
                text("SELECT event_object_table FROM information_schema.triggers WHERE trigger_name = :n"),
                {"n": se.TRIGGER},
            )
        }
        assert se.ensure_triggers(c) == 0  # idempotent
    assert set(se.table_map()) <= have


# ----------------------------------------------------------------------------- copy + last write wins


def test_a_whole_company_copies_to_the_other_side_and_back_is_a_no_op(peer):
    org_id, user_id = make_org("Sync Co", "owner@sync.test")
    cid = add_contact(org_id, "أحمد", "+966500000001")
    stats = copy_all(get_engine(), peer)
    assert stats["applied"] > 3 and stats["errors"] == 0 and stats["conflicts"] == 0
    assert count(peer, "orgs", "id = :i", i=org_id) == 1
    assert count(peer, "users", "email = :e", e="owner@sync.test") == 1
    assert name_of(peer, cid) == "أحمد"
    back = copy_all(peer, get_engine())  # echo: everything is already there
    assert back["applied"] == 0 and back["unchanged"] > 0


def test_last_write_wins_by_updated_at(peer):
    org_id, _ = make_org("LWW Co", "lww@sync.test")
    cid = add_contact(org_id, "first")
    copy_all(get_engine(), peer)
    later = datetime.now(UTC) + timedelta(minutes=5)
    with peer.begin() as c:  # newer edit on the other side
        c.execute(
            text("UPDATE contacts SET full_name='peer edit', updated_at=:t WHERE id=:i"),
            {"t": later, "i": cid},
        )
    with get_engine().begin() as c:  # older edit here
        c.execute(
            text("UPDATE contacts SET full_name='old edit', updated_at=:t WHERE id=:i"),
            {"t": later - timedelta(minutes=1), "i": cid},
        )
    copy_all(get_engine(), peer)
    assert name_of(peer, cid) == "peer edit"  # the older edit did not overwrite
    copy_all(peer, get_engine())
    assert name_of(get_engine(), cid) == "peer edit"  # both sides agree


# ----------------------------------------------------------------------------- deletes


def test_a_delete_travels_as_a_tombstone_and_blocks_stale_copies(peer):
    org_id, _ = make_org("Del Co", "del@sync.test")
    cid = add_contact(org_id, "to delete")
    copy_all(get_engine(), peer)
    with get_engine().begin() as c:
        c.execute(text("DELETE FROM contacts WHERE id = :i"), {"i": cid})
    assert count(get_engine(), "sync_tombstones", "row_id = :i", i=cid) == 1
    stats = copy_all(get_engine(), peer)
    assert stats["deleted"] == 1 and name_of(peer, cid) is None
    # An old copy of the row arriving later does not bring it back.
    stale = {
        "id": str(cid),
        "org_id": str(org_id),
        "full_name": "zombie",
        "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00",
    }
    with peer.begin() as c:
        res = se.apply_changes(c, {"contacts": [stale]}, [])
    assert res["applied"] == 0 and name_of(peer, cid) is None
    # Applying the delete did not create a new echo tombstone with a newer time on the peer.
    with peer.begin() as c:
        at = c.execute(text("SELECT deleted_at FROM sync_tombstones WHERE row_id=:i"), {"i": cid}).scalar()
    with get_engine().begin() as c:
        mine = c.execute(text("SELECT deleted_at FROM sync_tombstones WHERE row_id=:i"), {"i": cid}).scalar()
    assert at == mine


def test_an_edit_made_after_the_delete_wins(peer):
    org_id, _ = make_org("Keep Co", "keep@sync.test")
    cid = add_contact(org_id, "keep me")
    copy_all(get_engine(), peer)
    with get_engine().begin() as c:
        c.execute(text("DELETE FROM contacts WHERE id = :i"), {"i": cid})
    with peer.begin() as c:
        c.execute(
            text("UPDATE contacts SET full_name='edited later', updated_at=:t WHERE id=:i"),
            {"t": datetime.now(UTC) + timedelta(minutes=1), "i": cid},
        )
    copy_all(get_engine(), peer)
    assert name_of(peer, cid) == "edited later"
    copy_all(peer, get_engine())  # and it comes back to this side
    assert name_of(get_engine(), cid) == "edited later"


def test_cascaded_deletes_are_tombstoned_too():
    org_id, user_id = make_org("Cascade Co", "cascade@sync.test")
    add_contact(org_id, "child")
    with get_engine().begin() as c:
        c.execute(text("DELETE FROM orgs WHERE id = :i"), {"i": org_id})
    assert count(get_engine(), "sync_tombstones", "table_name='users' AND row_id=:i", i=user_id) == 1
    assert count(get_engine(), "sync_tombstones", "table_name='contacts'") == 1


# ----------------------------------------------------------------------------- order, clashes, paging


def test_children_before_parents_in_a_page_are_retried(peer):
    org_id, _ = make_org("Order Co", "order@sync.test")
    cid = add_contact(org_id, "child first")
    with get_engine().begin() as c:
        page = se.export_changes(c, {}, 1000)
    rows = {"contacts": page["rows"]["contacts"], "orgs": page["rows"]["orgs"]}
    with peer.begin() as c:
        # Feed the contact alone first (parent missing), then a page with both in the wrong order.
        alone = se.apply_changes(c, {"contacts": rows["contacts"]}, [])
    assert alone["missing_parent"] == 1 and name_of(peer, cid) is None
    with peer.begin() as c:
        both = se.apply_changes(c, dict(reversed(list(rows.items()))), [])
    assert both["missing_parent"] == 0 and name_of(peer, cid) == "child first"


def test_same_email_on_two_different_users_is_a_counted_clash(peer):
    make_org("Here Co", "same@sync.test")
    with peer.begin():
        pass
    # The peer already has its own company and user with the same e-mail (different ids).
    other_org, other_user = uuid.uuid4(), uuid.uuid4()
    with get_engine().begin() as c:
        users = se.export_changes(c, {}, 1000)["rows"]
    org_row = dict(users["orgs"][0], id=str(other_org), slug="other-co")
    user_row = dict(users["users"][0], id=str(other_user), org_id=str(other_org))
    with peer.begin() as c:
        se.apply_changes(c, {"orgs": [org_row], "users": [user_row]}, [])
    stats = copy_all(get_engine(), peer)
    assert stats["conflicts"] >= 1 and stats["errors"] == 0


def test_small_pages_still_copy_everything(peer):
    org_id, _ = make_org("Page Co", "page@sync.test")
    ids = [add_contact(org_id, f"c{i}", f"+9665000001{i:02d}") for i in range(23)]
    copy_all(get_engine(), peer, limit=4)
    assert count(peer, "contacts", "org_id = :o", o=org_id) == len(ids)


def test_secret_tables_wait_for_the_same_encryption_key(peer):
    org_id, _ = make_org("Key Co", "key@sync.test")
    from app.models import ApiKey

    with SessionLocal() as db:
        scope_session(db, org_id)
        db.add(ApiKey(provider="groq", label="main", encrypted_key="x"))
        db.commit()
    copy_all(get_engine(), peer, secrets=False)
    assert count(peer, "api_keys") == 0 and count(peer, "orgs", "id=:o", o=org_id) == 1
    copy_all(get_engine(), peer, secrets=True)
    assert count(peer, "api_keys") == 1


def test_rewind_steps_back_and_keeps_new_tables_from_the_start():
    cur = {"contacts": ["2026-12-20T10:00:00+00:00", str(uuid.uuid4())], "bad": "x"}
    out = se.rewind(cur, 300)
    assert out == {"contacts": ["2026-12-20T09:55:00+00:00", se.NIL]}


def test_peer_checks():
    me = {"schema": "a", "orgs": ["1"]}
    assert se.check_peer(me, {"schema": "b", "orgs": ["1"]}) == "schema_mismatch"
    assert se.check_peer(me, {"schema": "a", "orgs": ["2"]}) == "first_copy_needed"
    assert se.check_peer(me, {"schema": "a", "orgs": []}) is None
    assert se.check_peer(me, {"schema": "a", "orgs": ["1", "2"]}) is None
    assert se.key_fingerprint("k1") != se.key_fingerprint("k2") and len(se.key_fingerprint("k")) == 16


# ----------------------------------------------------------------------------- full run (PC side)


def fake_peer(engine, key_fp: str, seen: list):
    """The online copy, answering /api/sync/* from its own database (what app/routers/sync.py does)."""

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.headers["X-Sync-Token"] == TOKEN
        body = json.loads(request.content or b"{}")
        path = request.url.path
        with engine.begin() as c:
            if path == "/api/sync/hello":
                return httpx.Response(200, json={**se.identity(c, ""), "key_fp": key_fp})
            if path == "/api/sync/changes":
                return httpx.Response(
                    200, json=se.export_changes(c, body["cursor"], body["limit"], body["include_secrets"])
                )
            if path == "/api/sync/apply":
                stats = se.apply_changes(c, body["rows"], body["tombstones"], body["include_secrets"])
                return httpx.Response(200, json={"ok": True, "stats": stats})
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_full_run_pulls_and_pushes_and_saves_cursors(peer, sync_on):
    org_id, _ = make_org("Both Co", "both@sync.test")
    copy_all(get_engine(), peer)  # the first copy (what scripts/migrate-db.sh does)
    here = add_contact(org_id, "made at home")
    there = uuid.uuid4()
    with get_engine().begin() as c:
        tmpl = next(r for r in se.export_changes(c, {}, 1000)["rows"]["contacts"] if r["id"] == str(here))
    with peer.begin() as c:  # a contact added on the online copy
        se.apply_changes(
            c, {"contacts": [dict(tmpl, id=str(there), full_name="made online", phone=None)]}, []
        )
    seen: list = []
    fp = se.key_fingerprint(get_settings().encryption_key)
    with runner.make_client(sync_on, fake_peer(peer, fp, seen)) as client:
        res = runner.run_sync(get_engine(), sync_on, client)
    assert res["ok"] and res["secrets_synced"]
    assert str(seen[0].url) == "https://online.example/api/sync/hello"
    assert name_of(peer, here) == "made at home" and name_of(get_engine(), there) == "made online"
    with get_engine().begin() as c:
        st = se.load_state(c, runner.PEER)
    assert st["last_ok_at"] and "contacts" in st["push_cursor"] and "contacts" in st["pull_cursor"]
    # A second run moves nothing new.
    with runner.make_client(sync_on, fake_peer(peer, fp, [])) as client:
        res2 = runner.run_sync(get_engine(), sync_on, client)
    assert res2["pulled"]["applied"] == 0 and res2["pushed"]["applied"] == 0


def test_run_refuses_two_unrelated_databases(peer, sync_on):
    make_org("Home Co", "home@sync.test")
    with get_engine().begin() as c:
        org = se.export_changes(c, {}, 1000)["rows"]["orgs"][0]
    with peer.begin() as c:  # the online copy was set up on its own: a different company
        se.apply_changes(c, {"orgs": [dict(org, id=str(uuid.uuid4()), slug="online-co")]}, [])
    with runner.make_client(sync_on, fake_peer(peer, "x", [])) as client:
        with pytest.raises(runner.SyncFailed) as err:
            runner.run_sync(get_engine(), sync_on, client)
    assert err.value.code == "first_copy_needed"


def test_run_reports_an_unreachable_or_wrong_peer(sync_on):
    def down(request):
        raise httpx.ConnectError("asleep")

    with runner.make_client(sync_on, httpx.MockTransport(down)) as client:
        with pytest.raises(runner.SyncFailed) as err:
            runner.run_sync(get_engine(), sync_on, client)
    assert err.value.code == "peer_unreachable"
    with runner.make_client(sync_on, httpx.MockTransport(lambda r: httpx.Response(401))) as client:
        with pytest.raises(runner.SyncFailed) as err:
            runner.run_sync(get_engine(), sync_on, client)
    assert err.value.code == "bad_token"


def test_peer_base_url():
    assert runner.peer_base("https://x.onrender.com/") == "https://x.onrender.com/api"
    assert runner.peer_base("https://x.onrender.com/api") == "https://x.onrender.com/api"


# ----------------------------------------------------------------------------- endpoints


def test_sync_endpoints_are_hidden_without_a_token(client):
    assert client.post("/sync/hello", json={}).status_code == 404


def test_sync_endpoints_need_the_right_token(client, sync_on):
    assert client.post("/sync/hello", json={}, headers={"X-Sync-Token": "nope"}).status_code == 401
    r = client.post("/sync/hello", json={}, headers=HDR)
    assert r.status_code == 200 and r.json()["schema"] and len(r.json()["key_fp"]) == 16


def test_sync_endpoints_export_and_apply(client, sync_on):
    org_id, _ = make_org("Api Co", "api@sync.test")
    cid = add_contact(org_id, "via api")
    r = client.post("/sync/changes", json={"cursor": {}, "limit": 100}, headers=HDR)
    assert r.status_code == 200
    row = next(x for x in r.json()["rows"]["contacts"] if x["id"] == str(cid))
    row.update(full_name="changed online", updated_at=(datetime.now(UTC) + timedelta(seconds=30)).isoformat())
    r = client.post("/sync/apply", json={"rows": {"contacts": [row]}, "tombstones": []}, headers=HDR)
    assert r.status_code == 200 and r.json()["stats"]["applied"] == 1
    assert name_of(get_engine(), cid) == "changed online"


def test_internal_run_skips_when_not_configured(client, internal_token):
    from tests.calls_helpers import INTERNAL

    assert client.post("/internal/sync/run", headers=INTERNAL).json() == {"skipped": "sync_not_configured"}
    st = client.get("/internal/sync/status", headers=INTERNAL).json()
    assert st["enabled"] is False and st["role"] == "primary"


def test_internal_run_records_the_error(client, internal_token, sync_on, monkeypatch):
    from tests.calls_helpers import INTERNAL

    def asleep(request):
        raise httpx.ConnectError("asleep")

    real = runner.make_client
    monkeypatch.setattr(runner, "make_client", lambda s: real(s, httpx.MockTransport(asleep)))
    assert client.post("/internal/sync/run", headers=INTERNAL).json() == {
        "ok": False,
        "error": "peer_unreachable",
    }
    assert client.get("/internal/sync/status", headers=INTERNAL).json()["last_error"] == "peer_unreachable"


def test_standby_copy_steps_aside_while_the_pc_is_around(client, internal_token, sync_on, monkeypatch):
    from app.routers.sync import is_leader
    from tests.calls_helpers import INTERNAL

    assert client.get("/internal/sync/leader", headers=INTERNAL).json()["active"] is True  # primary
    monkeypatch.setattr(sync_on, "sync_role", "standby")
    assert is_leader()["active"] is True  # never heard from the PC
    client.post("/sync/hello", json={}, headers=HDR)  # the PC syncs
    assert client.get("/internal/sync/leader", headers=INTERNAL).json()["active"] is False
    later = datetime.now(UTC) + timedelta(minutes=sync_on.sync_standby_after_minutes + 1)
    assert is_leader(later)["active"] is True  # the PC went quiet: the online copy takes over


# ----------------------------------------------------------------------------- owner card


def _owner_client():
    from tests.helpers import login, make_org

    make_org("Platform", "root-sync@nida.sa", platform_owner=True)
    return login("root-sync@nida.sa")


def test_owner_sync_card_needs_the_platform_owner(client):
    from tests.helpers import login, make_org

    make_org("Shop", "shop-sync@nida.sa")
    assert login("shop-sync@nida.sa").get("/platform/sync").status_code == 403


def test_owner_sync_card_reports_counts_and_problems(sync_on, monkeypatch):
    from app.routers import sync as sync_router

    monkeypatch.setattr(sync_router, "_probe_online", lambda url: False)
    with get_engine().begin() as conn:
        se.save_state(
            conn,
            runner.PEER,
            last_ok_at=datetime.now(UTC),
            last_error="",
            last_result={"pulled": {"applied": 3, "conflicts": 1}, "pushed": {"applied": 2}, "seconds": 1.5},
        )
    c = _owner_client()
    st = c.get("/platform/sync").json()
    assert st["pulled"]["applied"] == 3 and st["pushed"]["applied"] == 2 and st["can_run"] is True
    codes = [p["code"] for p in st["problems"]]
    assert "rows_pull" in codes and "online_asleep" in codes
    assert st["online_url"] == "https://online.example"
    runner.record_failure(get_engine(), "bad_token")
    st = c.get("/platform/sync").json()
    assert st["problems"][0]["code"] == "bad_token" and st["problems"][0]["at"]


def test_owner_sync_now_runs_in_the_background(sync_on, monkeypatch):
    from app.routers import sync as sync_router

    ran = []
    monkeypatch.setattr(sync_router, "run", lambda: ran.append(1))
    c = _owner_client()
    assert c.post("/platform/sync/run").status_code == 202 and ran == [1]
    monkeypatch.setattr(sync_on, "sync_role", "standby")
    r = c.post("/platform/sync/run")
    assert r.status_code == 409 and r.json()["detail"] == "sync_runs_on_pc"
    monkeypatch.setattr(sync_router, "_probe_online", lambda url: None)
    st = c.get("/platform/sync").json()
    assert st["can_run"] is False and [p["code"] for p in st["problems"]] == ["pc_quiet"]


def test_owner_sync_card_when_sync_is_off(client):
    c = _owner_client()
    st = c.get("/platform/sync").json()
    assert [p["code"] for p in st["problems"]] == ["sync_off"] and st["can_run"] is False
