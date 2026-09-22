"""Iter88: /api/reports/source-conversion — Website vs Meta vs Ozonetel + UTM breakdown.

Verifies: schema, math (rate = round(converted/leads*100,1)), date filter, UTM population
via webhook + PATCH to lead_stage=Converted, and caller-scoped counts.
Cleans up any TEST_ leads it creates by direct Mongo delete.
"""
import os
import time
import uuid
import pytest
import requests
from datetime import datetime, timedelta
from pymongo import MongoClient

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "homeivf_crm")

ADMIN = {"email": "admin@homeivf.com", "password": "HomeIVF@2026"}
CALLER = {"email": "caller16@homeivf.com", "password": "TestPass@2026"}


def _login(creds):
    r = requests.post(f"{BASE}/api/auth/login", json=creds, timeout=30)
    assert r.status_code == 200, f"login failed {r.status_code} {r.text}"
    j = r.json()
    return j.get("access_token") or j.get("token")


@pytest.fixture(scope="module")
def admin_token():
    return _login(ADMIN)


@pytest.fixture(scope="module")
def caller_token():
    return _login(CALLER)


@pytest.fixture(scope="module")
def admin_h(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


@pytest.fixture(scope="module")
def caller_h(caller_token):
    return {"Authorization": f"Bearer {caller_token}"}


@pytest.fixture(scope="module")
def mongo():
    c = MongoClient(MONGO_URL)
    yield c[DB_NAME]
    c.close()


def _validate_rows(rows):
    for r in rows:
        assert set(["name", "leads", "converted", "rate"]).issubset(r.keys()), r
        assert isinstance(r["leads"], int)
        assert isinstance(r["converted"], int)
        assert r["converted"] <= r["leads"], f"converted>leads: {r}"
        expected = round(r["converted"] / r["leads"] * 100, 1) if r["leads"] else 0.0
        assert r["rate"] == expected, f"bad rate {r}"


# ---------- 1) schema + math ----------
def test_source_conversion_admin_schema_and_math(admin_h):
    r = requests.get(f"{BASE}/api/reports/source-conversion", headers=admin_h, timeout=30)
    assert r.status_code == 200, r.text
    j = r.json()
    for k in ("by_source", "by_utm_source", "by_utm_campaign"):
        assert k in j, f"missing key {k}"
        assert isinstance(j[k], list)
        _validate_rows(j[k])
    # by_source should have Website row (per main agent context)
    names = [x["name"] for x in j["by_source"]]
    assert any(n for n in names), "by_source empty"


# ---------- 2) date range scoping ----------
def test_source_conversion_date_range_scoped(admin_h):
    # narrow range = fewer leads
    today = datetime.utcnow().date()
    d_from = (today - timedelta(days=7)).isoformat()
    d_to = today.isoformat()
    r_narrow = requests.get(
        f"{BASE}/api/reports/source-conversion",
        params={"date_from": d_from, "date_to": d_to},
        headers=admin_h, timeout=30,
    )
    assert r_narrow.status_code == 200, r_narrow.text
    r_all = requests.get(f"{BASE}/api/reports/source-conversion", headers=admin_h, timeout=30)
    narrow_total = sum(x["leads"] for x in r_narrow.json()["by_source"])
    all_total = sum(x["leads"] for x in r_all.json()["by_source"])
    assert narrow_total <= all_total, f"narrow={narrow_total} all={all_total}"


# ---------- 3) UTM populate via webhook + Convert one ----------
@pytest.fixture(scope="module")
def webhook_token(admin_h):
    r = requests.get(f"{BASE}/api/webhooks", headers=admin_h, timeout=30)
    assert r.status_code == 200, r.text
    hooks = r.json()
    assert hooks and hooks[0].get("token"), f"no webhooks: {hooks}"
    return hooks[0]["token"]


@pytest.fixture(scope="module")
def created_test_leads(webhook_token, admin_h, mongo):
    utm_campaign = f"TESTdiwali_{uuid.uuid4().hex[:6]}"
    utm_source = f"TESTmeta_{uuid.uuid4().hex[:6]}"
    created_ids = []
    for i in range(3):
        phone = f"9{int(time.time())%10000000:07d}{i}"
        payload = {
            "name": f"TEST_iter88_{i}_{uuid.uuid4().hex[:6]}",
            "phone": phone,
            "email": f"test_iter88_{i}@example.com",
            "utm_source": utm_source,
            "utm_campaign": utm_campaign,
        }
        r = requests.post(f"{BASE}/api/webhook/lead/{webhook_token}", json=payload, timeout=30)
        assert r.status_code in (200, 201), f"webhook post {r.status_code} {r.text}"
        # find the lead via mongo
        lead = mongo.leads.find_one({"name": payload["name"]})
        assert lead, f"lead not found for {payload['name']}"
        created_ids.append(lead["id"])
    # Convert the first
    convert_id = created_ids[0]
    r = requests.patch(
        f"{BASE}/api/leads/{convert_id}",
        json={"updates": {"lead_stage": "Converted"}},
        headers=admin_h, timeout=30,
    )
    assert r.status_code in (200, 204), f"patch {r.status_code} {r.text}"

    yield {"ids": created_ids, "utm_source": utm_source, "utm_campaign": utm_campaign}

    # Cleanup
    mongo.leads.delete_many({"id": {"$in": created_ids}})
    mongo.messages.delete_many({"lead_id": {"$in": created_ids}})


def test_utm_breakdown_populates_and_converted_counted(admin_h, created_test_leads):
    utm_s = created_test_leads["utm_source"]
    utm_c = created_test_leads["utm_campaign"]
    # Use a wide unique-ish date range to bypass 45s cache (cache key includes date range)
    today = datetime.utcnow().date().isoformat()
    d_from = "2000-01-01"
    r = requests.get(
        f"{BASE}/api/reports/source-conversion",
        params={"date_from": d_from, "date_to": today},
        headers=admin_h, timeout=30,
    )
    assert r.status_code == 200, r.text
    j = r.json()
    by_us = {x["name"]: x for x in j["by_utm_source"]}
    by_uc = {x["name"]: x for x in j["by_utm_campaign"]}
    assert utm_s in by_us, f"UTM source {utm_s} not in {list(by_us)[:10]}"
    assert utm_c in by_uc, f"UTM campaign {utm_c} not in {list(by_uc)[:10]}"
    assert by_us[utm_s]["leads"] >= 3, by_us[utm_s]
    assert by_us[utm_s]["converted"] >= 1, by_us[utm_s]
    assert by_uc[utm_c]["converted"] >= 1, by_uc[utm_c]
    # rate math check
    row = by_us[utm_s]
    assert row["rate"] == round(row["converted"] / row["leads"] * 100, 1)


# ---------- 4) caller scope ----------
def test_source_conversion_caller_scope_is_smaller(admin_h, caller_h):
    # unique range to bypass cache
    today = datetime.utcnow().date().isoformat()
    d_from = "2000-01-02"
    admin_r = requests.get(
        f"{BASE}/api/reports/source-conversion",
        params={"date_from": d_from, "date_to": today},
        headers=admin_h, timeout=30,
    ).json()
    caller_r = requests.get(
        f"{BASE}/api/reports/source-conversion",
        params={"date_from": d_from, "date_to": today},
        headers=caller_h, timeout=30,
    ).json()
    admin_total = sum(x["leads"] for x in admin_r["by_source"])
    caller_total = sum(x["leads"] for x in caller_r["by_source"])
    assert caller_total < admin_total, f"caller_total={caller_total} admin_total={admin_total}"
    # Also validate schema for caller
    for k in ("by_source", "by_utm_source", "by_utm_campaign"):
        _validate_rows(caller_r[k])


# ---------- 5) auth required ----------
def test_source_conversion_requires_auth():
    r = requests.get(f"{BASE}/api/reports/source-conversion", timeout=30)
    assert r.status_code in (401, 403), r.status_code
