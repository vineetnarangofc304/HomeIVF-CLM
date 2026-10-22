# Meta Conversions API admin endpoints: status, config validation, test event, RBAC
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN = ("admin@homeivf.com", "HomeIVF@2026")
CALLER = ("caller16@homeivf.com", "TestPass@2026")


def _login(email, pw):
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": email, "password": pw}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {email}: {r.status_code}")
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def admin_h():
    return _login(*ADMIN)


@pytest.fixture(scope="module")
def caller_h():
    return _login(*CALLER)


class TestMetaCapiAdmin:
    def test_status(self, admin_h):
        r = requests.get(f"{BASE_URL}/api/admin/meta-capi", headers=admin_h, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert d["configured"] is True
        assert d["dataset_id"] == "669838999390412"
        assert d["token_set"] is True
        assert d["test_code_set"] is False
        assert "sent" in d["stats_7d"] and "failed" in d["stats_7d"]
        assert isinstance(d["recent"], list)
        assert all("_id" not in x for x in d["recent"])
        cfg = d["config"]
        assert cfg["conversion_event_name"] == "HomeIVFCRMTest_Conversion"
        assert cfg["lead_event_name"] == "HomeIVFCRMTest_Lead"
        assert cfg["conversion_stage"] == "Converted"

    @pytest.mark.parametrize("field", ["conversion_event_name", "lead_event_name", "conversion_stage"])
    def test_patch_empty_names_400(self, admin_h, field):
        r = requests.patch(f"{BASE_URL}/api/admin/meta-capi", headers=admin_h, json={field: "  "}, timeout=30)
        assert r.status_code == 400
        assert "empty" in r.json()["detail"]

    def test_patch_value_and_clear(self, admin_h):
        r = requests.patch(f"{BASE_URL}/api/admin/meta-capi", headers=admin_h,
                           json={"conversion_value": 999, "phone_country_code": "+91"}, timeout=30)
        assert r.status_code == 200
        assert r.json()["conversion_value"] == 999
        assert r.json()["phone_country_code"] == "91"
        r = requests.patch(f"{BASE_URL}/api/admin/meta-capi", headers=admin_h, json={"conversion_value": None}, timeout=30)
        assert r.status_code == 200 and r.json()["conversion_value"] is None
        g = requests.get(f"{BASE_URL}/api/admin/meta-capi", headers=admin_h, timeout=30).json()
        assert g["config"]["conversion_value"] is None
        assert g["config"]["conversion_event_name"] == "HomeIVFCRMTest_Conversion"

    def test_send_test_event(self, admin_h):
        r = requests.post(f"{BASE_URL}/api/admin/meta-capi/test", headers=admin_h, json={}, timeout=40)
        assert r.status_code == 200
        d = r.json()
        assert d["status"] == "sent", d
        assert d["fbtrace_id"]
        assert d["kind"] == "test" and d["event_name"] == "HomeIVFCRMTest"
        assert "_id" not in d
        g = requests.get(f"{BASE_URL}/api/admin/meta-capi", headers=admin_h, timeout=30).json()
        assert any(x["id"] == d["id"] for x in g["recent"])

    def test_send_test_unknown_lead_404(self, admin_h):
        r = requests.post(f"{BASE_URL}/api/admin/meta-capi/test", headers=admin_h, json={"lead_id": 999999999}, timeout=30)
        assert r.status_code == 404

    def test_unauth_401(self):
        r = requests.get(f"{BASE_URL}/api/admin/meta-capi", timeout=30)
        assert r.status_code in (401, 403)


class TestMetaCapiRBAC:
    def test_caller_get_403(self, caller_h):
        assert requests.get(f"{BASE_URL}/api/admin/meta-capi", headers=caller_h, timeout=30).status_code == 403

    def test_caller_patch_403(self, caller_h):
        r = requests.patch(f"{BASE_URL}/api/admin/meta-capi", headers=caller_h, json={"enabled": False}, timeout=30)
        assert r.status_code == 403

    def test_caller_post_403(self, caller_h):
        r = requests.post(f"{BASE_URL}/api/admin/meta-capi/test", headers=caller_h, json={}, timeout=30)
        assert r.status_code == 403
