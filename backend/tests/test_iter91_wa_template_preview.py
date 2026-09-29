"""Iter91 — Verify WhatsApp template structure capture (wa_header_format, wa_body_var_count,
variables seeding), preview endpoint payload correctness + admin-only auth, variable mapping
persistence via PATCH, and header_media_url override. NO real WhatsApp sends triggered."""
import os
import pytest
import requests

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
ADMIN = ("admin@homeivf.com", "HomeIVF@2026")
CALLER = ("caller16@homeivf.com", "TestPass@2026")


def _login(email: str, password: str) -> str:
    r = requests.post(f"{BASE}/api/auth/login", json={"email": email, "password": password}, timeout=20)
    assert r.status_code == 200, f"login failed {r.status_code} {r.text}"
    return r.json()["access_token"]


@pytest.fixture(scope="module")
def admin_token():
    return _login(*ADMIN)


@pytest.fixture(scope="module")
def caller_token():
    return _login(*CALLER)


@pytest.fixture(scope="module")
def admin_h(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


# --- Template structure capture ---
class TestTemplateStructure:
    def test_239_fund_issue_users(self, admin_h):
        r = requests.get(f"{BASE}/api/templates/whatsapp/239", headers=admin_h, timeout=20)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d.get("wa_header_format") == "IMAGE", d
        assert int(d.get("wa_body_var_count") or 0) == 0, d

    def test_106_appointment_booking_2(self, admin_h):
        r = requests.get(f"{BASE}/api/templates/whatsapp/106", headers=admin_h, timeout=20)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d.get("wa_header_format") == "IMAGE", d
        assert int(d.get("wa_body_var_count") or 0) == 3, d
        assert isinstance(d.get("variables"), list) and len(d["variables"]) == 3, d

    def test_83_opd_rescheduled_7_vars(self, admin_h):
        r = requests.get(f"{BASE}/api/templates/whatsapp/83", headers=admin_h, timeout=20)
        assert r.status_code == 200, r.text
        d = r.json()
        assert int(d.get("wa_body_var_count") or 0) == 7, d
        assert isinstance(d.get("variables"), list) and len(d["variables"]) == 7, d


# --- Preview endpoint payload + RBAC ---
class TestPreviewEndpoint:
    def test_preview_239_ready(self, admin_h):
        r = requests.post(f"{BASE}/api/admin/whatsapp/templates/239/preview",
                          headers=admin_h, json={}, timeout=20)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["header_format"] == "IMAGE"
        assert d["body_var_count"] == 0
        assert d["body_values"] == []
        assert d["ready"] is True

    def test_preview_106_unmapped(self, admin_h):
        r = requests.post(f"{BASE}/api/admin/whatsapp/templates/106/preview",
                          headers=admin_h, json={}, timeout=20)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["body_var_count"] == 3
        assert isinstance(d["body_values"], list) and len(d["body_values"]) == 3
        assert d["body_values"][0] == "Riya Sharma"
        # Only var {1} maps to contact_name via seed; {2},{3} unmapped
        assert d["unmapped_vars"] == 2, d
        assert d["ready"] is False

    def test_preview_caller_forbidden(self, caller_token):
        h = {"Authorization": f"Bearer {caller_token}"}
        r = requests.post(f"{BASE}/api/admin/whatsapp/templates/239/preview",
                          headers=h, json={}, timeout=20)
        assert r.status_code == 403, f"expected 403, got {r.status_code} {r.text}"


# --- Variable mapping persistence ---
class TestVariableMappingPersistence:
    def test_patch_106_and_preview_ready(self, admin_h):
        # Fetch existing variables
        r = requests.get(f"{BASE}/api/templates/whatsapp/106", headers=admin_h, timeout=20)
        assert r.status_code == 200
        vars_ = r.json().get("variables") or []
        assert len(vars_) == 3
        # Map {2} and {3} to non-empty samples
        vars_[1] = {**vars_[1], "type": "Free Text", "field": "", "sample": "10:00 AM"}
        vars_[2] = {**vars_[2], "type": "Free Text", "field": "", "sample": "Dr. Iyer"}
        p = requests.patch(f"{BASE}/api/templates/whatsapp/106",
                           headers={**admin_h, "Content-Type": "application/json"},
                           json={"variables": vars_}, timeout=20)
        assert p.status_code == 200, p.text
        # Now preview → ready
        r2 = requests.post(f"{BASE}/api/admin/whatsapp/templates/106/preview",
                           headers=admin_h, json={}, timeout=20)
        assert r2.status_code == 200
        d = r2.json()
        assert d["unmapped_vars"] == 0, d
        assert d["ready"] is True, d
        assert d["body_values"][1] == "10:00 AM"
        assert d["body_values"][2] == "Dr. Iyer"


# --- header_media_url override on 239 ---
class TestHeaderMediaOverride:
    def test_patch_239_override(self, admin_h):
        url = "https://example.com/test_override_iter91.jpg"
        p = requests.patch(f"{BASE}/api/templates/whatsapp/239",
                           headers={**admin_h, "Content-Type": "application/json"},
                           json={"header_media_url": url}, timeout=20)
        assert p.status_code == 200, p.text
        g = requests.get(f"{BASE}/api/templates/whatsapp/239", headers=admin_h, timeout=20)
        assert g.json().get("header_media_url") == url
        pv = requests.post(f"{BASE}/api/admin/whatsapp/templates/239/preview",
                           headers=admin_h, json={}, timeout=20)
        assert pv.status_code == 200
        assert pv.json().get("header_media_url") == url
