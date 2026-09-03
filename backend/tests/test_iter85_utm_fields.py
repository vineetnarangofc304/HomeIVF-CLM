"""Iteration 85 — UTM top-level fields (Option C): webhook ingestion, catalogs, filtering, group_counts."""
import time
import pytest

from conftest import BASE_URL

UTM_SRC = "meta"
UTM_MED = "lead form hindi"
UTM_CAMP = "homeivf"


@pytest.fixture(scope="module")
def webhook_token(admin_client):
    r = admin_client.get(f"{BASE_URL}/api/webhooks", timeout=30)
    assert r.status_code == 200, r.text
    hooks = [h for h in r.json() if h.get("active") is not False]
    if hooks:
        return hooks[0]["token"]
    r = admin_client.post(f"{BASE_URL}/api/webhooks", json={
        "name": "TEST_UTM_Hook", "source_default": "website", "assign_round_robin": False}, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()["token"]


created_ids = []


@pytest.fixture(scope="module", autouse=True)
def cleanup(admin_client):
    yield
    for lid in created_ids:
        admin_client.delete(f"{BASE_URL}/api/leads/{lid}", timeout=30)


# --- Webhook ingestion writes top-level utm_* and keeps source = Website ---
class TestWebhookUtmIngestion:
    def test_webhook_creates_lead_with_top_level_utm(self, admin_client, webhook_token):
        body = {
            "name": "TEST_UTM Ingest",
            "phone": "9812300085",
            "utm_source": UTM_SRC,
            "utm_medium": UTM_MED,
            "utm_campaign": UTM_CAMP,
        }
        r = admin_client.post(f"{BASE_URL}/api/webhook/lead/{webhook_token}", json=body, timeout=60)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data.get("ok") is True
        lid = data["lead_id"]
        created_ids.append(lid)

        g = admin_client.get(f"{BASE_URL}/api/leads/{lid}", timeout=30)
        assert g.status_code == 200, g.text
        lead = g.json()
        assert "_id" not in lead
        assert lead["utm_source"] == UTM_SRC
        assert lead["utm_medium"] == UTM_MED
        assert lead["utm_campaign"] == UTM_CAMP
        # Option C: source must stay Website (case-insensitive), NOT the utm value
        assert (lead.get("source_lead") or "").strip().lower() == "website", lead.get("source_lead")

    def test_utm_values_registered_in_catalogs(self, admin_client):
        r = admin_client.get(f"{BASE_URL}/api/catalogs", timeout=30)
        assert r.status_code == 200, r.text
        cats = r.json()
        for key, val in (("utm_source", UTM_SRC), ("utm_medium", UTM_MED), ("utm_campaign", UTM_CAMP)):
            assert key in cats, f"catalog missing key {key}: {list(cats.keys())[:20]}"
            names = [(c.get("name") if isinstance(c, dict) else c) for c in cats[key]]
            assert val in names, f"{val} not in {key} catalog: {names[:20]}"


# --- Listing filters by top-level utm fields ---
class TestUtmFiltering:
    def test_filter_by_utm_source(self, admin_client):
        r = admin_client.get(f"{BASE_URL}/api/leads", params={"utm_source": UTM_SRC, "active": "all", "limit": 50}, timeout=60)
        assert r.status_code == 200, r.text
        items = r.json()["items"]
        assert len(items) >= 1
        assert all(i.get("utm_source") == UTM_SRC for i in items), [i.get("utm_source") for i in items]

    def test_filter_by_utm_medium_and_campaign(self, admin_client):
        r = admin_client.get(f"{BASE_URL}/api/leads", params={
            "utm_medium": UTM_MED, "utm_campaign": UTM_CAMP, "active": "all", "limit": 50}, timeout=60)
        assert r.status_code == 200, r.text
        items = r.json()["items"]
        assert len(items) >= 1
        for i in items:
            assert i.get("utm_medium") == UTM_MED
            assert i.get("utm_campaign") == UTM_CAMP

    def test_filter_no_match_returns_empty(self, admin_client):
        r = admin_client.get(f"{BASE_URL}/api/leads", params={"utm_source": "TEST_nonexistent_zzz", "active": "all"}, timeout=60)
        assert r.status_code == 200, r.text
        assert r.json()["items"] == []

    def test_combined_with_source_filter(self, admin_client):
        r = admin_client.get(f"{BASE_URL}/api/leads", params={
            "utm_source": UTM_SRC, "source": "Website", "active": "all", "limit": 50}, timeout=60)
        assert r.status_code == 200, r.text
        items = r.json()["items"]
        assert len(items) >= 1, "source=Website + utm_source=meta should match at least one lead"
        for i in items:
            assert i.get("utm_source") == UTM_SRC

    def test_combined_with_search(self, admin_client):
        r = admin_client.get(f"{BASE_URL}/api/leads", params={
            "utm_source": UTM_SRC, "q": "UTM", "active": "all", "limit": 50}, timeout=60)
        assert r.status_code == 200, r.text
        for i in r.json()["items"]:
            assert i.get("utm_source") == UTM_SRC


# --- group_counts supports utm group fields ---
class TestGroupCounts:
    @pytest.mark.parametrize("field", ["utm_source", "utm_medium", "utm_campaign"])
    def test_group_counts_by_utm(self, admin_client, field):
        r = admin_client.get(f"{BASE_URL}/api/leads/group_counts", params={"group_by": field, "active": "all"}, timeout=120)
        assert r.status_code == 200, r.text
        body = r.json()
        groups = body if isinstance(body, list) else body.get("groups", [])
        assert isinstance(groups, list)
        keys = [g.get("key") if isinstance(g, dict) else g for g in groups]
        if field == "utm_source":
            assert UTM_SRC in [str(k) for k in keys], keys[:10]


# --- Editable: PATCH lead utm fields persists ---
class TestUtmEditable:
    def test_patch_utm_source(self, admin_client):
        if not created_ids:
            pytest.skip("no lead created")
        lid = created_ids[0]
        r = admin_client.patch(f"{BASE_URL}/api/leads/{lid}", json={"updates": {"utm_source": "TEST_edited_src"}}, timeout=30)
        assert r.status_code == 200, r.text
        time.sleep(0.3)
        g = admin_client.get(f"{BASE_URL}/api/leads/{lid}", timeout=30)
        assert g.json().get("utm_source") == "TEST_edited_src"
        # restore
        admin_client.patch(f"{BASE_URL}/api/leads/{lid}", json={"updates": {"utm_source": UTM_SRC}}, timeout=30)


# --- Regression: existing filters still work ---
class TestRegressionFilters:
    @pytest.mark.parametrize("params", [
        {"active": "all", "limit": 5},
        {"source": "Website", "active": "all", "limit": 5},
        {"active": "all", "limit": 5, "offset": 20},
    ])
    def test_leads_list_variants(self, admin_client, params):
        r = admin_client.get(f"{BASE_URL}/api/leads", params=params, timeout=60)
        assert r.status_code == 200, r.text
        body = r.json()
        assert isinstance(body.get("items"), list)
        for i in body["items"]:
            assert "_id" not in i

    def test_group_counts_lead_stage(self, admin_client):
        r = admin_client.get(f"{BASE_URL}/api/leads/group_counts", params={"group_by": "lead_stage", "active": "all"}, timeout=120)
        assert r.status_code == 200, r.text
