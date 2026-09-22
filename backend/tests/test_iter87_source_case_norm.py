"""Iter87 — Source case-insensitive filter + webhook canonical casing + migration idempotency."""
import os
import re
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")

ADMIN_EMAIL = "admin@homeivf.com"
ADMIN_PASSWORD = "HomeIVF@2026"


@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(f"{BASE_URL}/api/auth/login",
                      json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}, timeout=15)
    assert r.status_code == 200, r.text
    return r.json().get("token") or r.json().get("access_token")


@pytest.fixture(scope="module")
def admin_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}", "Content-Type": "application/json"}


# ---------- source_lead case-insensitive filter ----------
def test_source_filter_case_insensitive_lower(admin_headers):
    r_lo = requests.get(f"{BASE_URL}/api/leads",
                        params={"source_lead": "website", "active": "all", "scope": "all", "limit": 50},
                        headers=admin_headers, timeout=30)
    r_hi = requests.get(f"{BASE_URL}/api/leads",
                        params={"source_lead": "Website", "active": "all", "scope": "all", "limit": 50},
                        headers=admin_headers, timeout=30)
    assert r_lo.status_code == 200, r_lo.text
    assert r_hi.status_code == 200, r_hi.text
    lo_ids = {i["id"] for i in r_lo.json().get("items", [])}
    hi_ids = {i["id"] for i in r_hi.json().get("items", [])}
    # Both dropdowns should return identical results (case-insensitive)
    assert lo_ids == hi_ids, f"lower vs Title differ: {lo_ids ^ hi_ids}"
    # And should return some website leads
    assert len(lo_ids) > 0, "no leads returned for Website source"
    # Every returned lead's stored source should be exactly 'Website' (canonical)
    for it in r_lo.json().get("items", []):
        assert (it.get("source_lead") or "").lower() == "website"
        assert it.get("source_lead") == "Website", f"non-canonical: {it.get('source_lead')}"


# ---------- Migration outcome: no lowercase 'website' in distinct ----------
def test_migration_distinct_sources_canonical(admin_headers):
    r = requests.get(f"{BASE_URL}/api/leads/group_counts",
                     params={"group_by": "source_lead", "active": "all", "scope": "all"},
                     headers=admin_headers, timeout=30)
    assert r.status_code == 200, r.text
    keys = [row.get("key") for row in r.json()]
    assert "website" not in keys, f"lowercase 'website' still present in leads: {keys}"
    # Canonical 'Website' should be present
    assert "Website" in keys, f"canonical 'Website' missing: {keys}"


# ---------- Webhook normalizes source to catalog canonical ----------
@pytest.fixture(scope="module")
def webhook_token(admin_headers):
    r = requests.get(f"{BASE_URL}/api/webhooks", headers=admin_headers, timeout=15)
    assert r.status_code == 200, r.text
    hooks = r.json()
    assert len(hooks) > 0, "no webhooks configured"
    return hooks[0]["token"]


@pytest.mark.parametrize("src_input", ["website", "WEBSITE", "Website"])
def test_webhook_stores_canonical_casing(admin_headers, webhook_token, src_input):
    unique_name = f"TEST_iter87_{src_input}_{int(time.time()*1000)}"
    phone = "9" + str(int(time.time() * 1000))[-9:]  # unique-ish phone
    payload = {"name": unique_name, "phone": phone, "source": src_input}
    r = requests.post(f"{BASE_URL}/api/webhook/lead/{webhook_token}", json=payload, timeout=20)
    assert r.status_code == 200, r.text
    body = r.json()
    lid = body.get("lead_id")
    assert lid, body
    # Fetch and verify stored source_lead = 'Website'
    time.sleep(0.5)
    g = requests.get(f"{BASE_URL}/api/leads/{lid}", headers=admin_headers, timeout=15)
    assert g.status_code == 200, g.text
    stored = g.json().get("source_lead")
    assert stored == "Website", f"expected canonical 'Website', got {stored!r} for input {src_input!r}"


# ---------- Migration idempotency: settings flag guard ----------
def test_migration_guard_flag_set(admin_headers):
    # No direct settings API; verify indirectly: repeated startup wouldn't re-normalize because
    # 'website' has already been merged. We validate the invariant instead: no case-variant
    # duplicates exist in distinct sources (i.e. no two entries that lower() to the same key).
    r = requests.get(f"{BASE_URL}/api/leads/group_counts",
                     params={"group_by": "source_lead", "active": "all", "scope": "all"},
                     headers=admin_headers, timeout=30)
    assert r.status_code == 200
    lower_seen = {}
    for row in r.json():
        k = row.get("key")
        if not k:
            continue
        low = str(k).lower()
        lower_seen.setdefault(low, []).append(k)
    dups = {k: v for k, v in lower_seen.items() if len(v) > 1}
    assert not dups, f"case-variant duplicate sources still present: {dups}"


# ---------- Regression: other sources still filterable ----------
@pytest.mark.parametrize("src", ["Meta Lead Ads", "Ozonetel Missed Call", "chatbot", "landing_page", "App"])
def test_other_sources_still_work(admin_headers, src):
    r = requests.get(f"{BASE_URL}/api/leads",
                     params={"source_lead": src, "active": "all", "scope": "all", "limit": 5},
                     headers=admin_headers, timeout=30)
    assert r.status_code == 200, r.text
    # Not asserting count>0 (some may be empty); just that filter is accepted and returns matching casing
    for it in r.json().get("items", []):
        assert (it.get("source_lead") or "").lower() == src.lower()


# ---------- Regression: UTM fields still work (iter85/86) ----------
def test_utm_filter_regression(admin_headers):
    r = requests.get(f"{BASE_URL}/api/leads",
                     params={"utm_source": "meta", "active": "all", "scope": "all", "limit": 5},
                     headers=admin_headers, timeout=30)
    assert r.status_code == 200, r.text
