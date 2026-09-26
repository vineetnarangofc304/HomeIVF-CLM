"""Iter89: WhatsApp templates sync — POST /api/admin/whatsapp/templates/sync.

Verifies: sync returns ok+counts; idempotent (2nd call created:0); imported records are
listed on GET /api/templates/whatsapp with wa_template_name/lang/category/status/channel;
non-clobber (existing template's name/body/active untouched); regression on 'Fetch templates'.

Cleans up its own TEST_ record by direct Mongo delete.
"""
import os
import uuid
import pytest
import requests
from pymongo import MongoClient

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "homeivf_crm")

ADMIN = {"email": "admin@homeivf.com", "password": "HomeIVF@2026"}


def _login(creds):
    r = requests.post(f"{BASE}/api/auth/login", json=creds, timeout=30)
    assert r.status_code == 200, f"login failed {r.status_code} {r.text}"
    j = r.json()
    return j.get("access_token") or j.get("token")


@pytest.fixture(scope="module")
def admin_headers():
    tok = _login(ADMIN)
    return {"Authorization": f"Bearer {tok}"}


@pytest.fixture(scope="module")
def mongo():
    c = MongoClient(MONGO_URL)
    yield c[DB_NAME]
    c.close()


# ---- 1. Fetch (regression) + sync returns counts ----
def test_fetch_templates_still_works(admin_headers):
    r = requests.post(f"{BASE}/api/admin/whatsapp/templates", headers=admin_headers, timeout=60)
    assert r.status_code == 200, r.text
    j = r.json()
    assert "data" in j and isinstance(j["data"], list) and len(j["data"]) > 0
    # count approved
    approved = [t for t in j["data"] if (t.get("status") or "").upper() == "APPROVED"]
    pytest.fetch_approved_count = len(approved)
    pytest.fetch_approved_sample = approved[0] if approved else None


def test_sync_returns_counts(admin_headers):
    r = requests.post(f"{BASE}/api/admin/whatsapp/templates/sync", headers=admin_headers, timeout=60)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j.get("ok") is True
    assert "created" in j and "updated" in j and "total_approved" in j
    assert isinstance(j["created"], int) and isinstance(j["updated"], int)
    assert j["total_approved"] > 0
    # total_approved should equal what fetch reported
    assert j["total_approved"] == pytest.fetch_approved_count, \
        f"sync total_approved={j['total_approved']} vs fetch approved={pytest.fetch_approved_count}"
    pytest.sync1 = j


# ---- 2. Idempotency: 2nd call created==0 ----
def test_sync_idempotent(admin_headers):
    r = requests.post(f"{BASE}/api/admin/whatsapp/templates/sync", headers=admin_headers, timeout=60)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["created"] == 0, f"expected created:0 on 2nd call, got {j}"
    assert j["updated"] == j["total_approved"], f"expected updated==total_approved, got {j}"


def test_no_duplicate_wa_name_lang(admin_headers):
    r = requests.get(f"{BASE}/api/templates/whatsapp", headers=admin_headers, timeout=30)
    assert r.status_code == 200
    items = r.json()
    keys = [(t.get("wa_template_name"), t.get("lang")) for t in items if t.get("wa_template_name")]
    dupes = [k for k in set(keys) if keys.count(k) > 1]
    assert not dupes, f"duplicates found: {dupes}"


# ---- 3. Imported records are usable ----
def test_imported_records_usable(admin_headers):
    r = requests.get(f"{BASE}/api/templates/whatsapp", headers=admin_headers, timeout=30)
    assert r.status_code == 200
    items = r.json()
    synced = [t for t in items if t.get("source") == "meta_sync"]
    assert len(synced) > 0, "no meta_sync records present"
    # required fields on each
    for t in synced:
        assert t.get("wa_template_name"), f"missing wa_template_name: {t}"
        assert t.get("lang"), f"missing lang: {t}"
        assert t.get("status") == "APPROVED", f"status not APPROVED: {t}"
        assert t.get("channel") == "whatsapp"
    # most should have a non-empty body
    with_body = [t for t in synced if (t.get("body") or "").strip()]
    assert len(with_body) >= max(1, int(0.6 * len(synced))), \
        f"only {len(with_body)}/{len(synced)} synced templates have body"
    # categories are populated for most
    with_cat = [t for t in synced if t.get("category")]
    assert len(with_cat) >= max(1, int(0.6 * len(synced)))


# ---- 4. Non-clobber ----
def test_non_clobber(admin_headers, mongo):
    # Pick a real approved Meta template
    r = requests.post(f"{BASE}/api/admin/whatsapp/templates", headers=admin_headers, timeout=60)
    approved = [t for t in r.json()["data"] if (t.get("status") or "").upper() == "APPROVED"]
    assert approved
    meta = approved[0]
    meta_name = meta["name"]
    meta_lang = meta.get("language") or "en"

    # First delete any existing template with this (wa_template_name, lang) so our
    # POST creates a fresh record we can own and clean up.
    ids_to_delete = [d["id"] for d in mongo.templates_whatsapp.find(
        {"wa_template_name": meta_name, "lang": meta_lang}, {"id": 1})]
    for tid in ids_to_delete:
        mongo.templates_whatsapp.delete_one({"id": tid})

    custom_name = f"TEST_iter89_{uuid.uuid4().hex[:8]}"
    custom_body = "MY_CUSTOM_BODY_DO_NOT_OVERWRITE ✅"
    payload = {
        "name": custom_name,
        "body": custom_body,
        "wa_template_name": meta_name,
        "lang": meta_lang,
        "template_type": "whatsapp",
        "status": "APPROVED",
    }
    cr = requests.post(f"{BASE}/api/templates/whatsapp", headers=admin_headers, json=payload, timeout=30)
    assert cr.status_code == 200, cr.text
    created = cr.json()
    tid = created["id"]
    assert created["active"] is True

    try:
        # Run sync
        sr = requests.post(f"{BASE}/api/admin/whatsapp/templates/sync", headers=admin_headers, timeout=60)
        assert sr.status_code == 200

        # Fetch back — name/body/active must be unchanged
        gr = requests.get(f"{BASE}/api/templates/whatsapp/{tid}", headers=admin_headers, timeout=30)
        assert gr.status_code == 200
        after = gr.json()
        assert after["name"] == custom_name, f"name clobbered: {after['name']}"
        assert after["body"] == custom_body, f"body clobbered: {after['body']!r}"
        assert after["active"] is True, f"active clobbered: {after['active']}"
        # But Meta-linked metadata should be refreshed
        assert after["wa_template_name"] == meta_name
        assert after["lang"] == meta_lang
        assert after["status"] == "APPROVED"
        assert after["channel"] == "whatsapp"
    finally:
        # cleanup our custom record
        mongo.templates_whatsapp.delete_one({"id": tid})
        # Re-run sync so the deleted meta record gets re-created (harmless)
        requests.post(f"{BASE}/api/admin/whatsapp/templates/sync", headers=admin_headers, timeout=60)


# ---- 5. Auth guard ----
def test_sync_requires_admin():
    r = requests.post(f"{BASE}/api/admin/whatsapp/templates/sync", timeout=15)
    assert r.status_code in (401, 403)
