"""Iteration 86 — UTM follow-up bug: broadened webhook key variants (campaign/medium),
mirror fallback (ads_platform/campaign_name), backfill v2 and utm_* filtering."""
import random
import pytest

from conftest import BASE_URL

SRC = "google"
MED = "lead form hindi"
CAMP = "homeivf"

created_ids = []


def _phone():
    return "98" + str(random.randint(10000000, 99999999))


@pytest.fixture(scope="module")
def webhook_token(admin_client):
    r = admin_client.get(f"{BASE_URL}/api/webhooks", timeout=30)
    assert r.status_code == 200, r.text
    hooks = [h for h in r.json() if h.get("active") is not False]
    assert hooks, "no active webhook available"
    return hooks[0]["token"]


@pytest.fixture(scope="module", autouse=True)
def cleanup(admin_client):
    """There is no DELETE /api/leads/{id} endpoint, so test leads are removed straight
    from Mongo to keep the preview DB clean."""
    yield
    if not created_ids:
        return
    import asyncio
    from motor.motor_asyncio import AsyncIOMotorClient
    from dotenv import dotenv_values
    env = dotenv_values("/app/backend/.env")

    async def _purge():
        cli = AsyncIOMotorClient(env["MONGO_URL"])
        db = cli[env["DB_NAME"]]
        try:
            await db.leads.delete_many({"id": {"$in": created_ids}})
            await db.messages.delete_many({"lead_id": {"$in": created_ids}})
        finally:
            cli.close()

    asyncio.run(_purge())


def _post(admin_client, token, body):
    r = admin_client.post(f"{BASE_URL}/api/webhook/lead/{token}", json=body, timeout=60)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data.get("ok") is True, data
    assert not data.get("duplicate"), f"unexpected same-day dedupe: {data}"
    lid = data["lead_id"]
    created_ids.append(lid)
    g = admin_client.get(f"{BASE_URL}/api/leads/{lid}", timeout=30)
    assert g.status_code == 200, g.text
    lead = g.json()
    assert "_id" not in lead
    return lid, lead


# --- Production-shaped payload: keys are `campaign` and `medium` (NOT utm_*) ---
class TestProductionShapedPayload:
    def test_campaign_and_medium_keys_captured(self, admin_client, webhook_token):
        lid, lead = _post(admin_client, webhook_token, {
            "name": "TEST_UTM86 Prod Shape", "phone": _phone(),
            "utm_source": SRC, "campaign": CAMP, "medium": MED,
        })
        assert lead["utm_source"] == SRC, lead.get("utm_source")
        assert lead["utm_medium"] == MED, lead.get("utm_medium")
        assert lead["utm_campaign"] == CAMP, lead.get("utm_campaign")
        assert (lead.get("source_lead") or "").strip().lower() == "website", lead.get("source_lead")
        print(f"prod-shape lead {lid}: {lead.get('utm_source')}/{lead.get('utm_medium')}/{lead.get('utm_campaign')}")

    @pytest.mark.parametrize("keys", [
        {"utm_medium": "ads_medium", "utm_campaign": "campaign_name"},
        {"utm_medium": "lead_medium", "utm_campaign": "utmcampaign"},
    ])
    def test_other_alias_variants(self, admin_client, webhook_token, keys):
        body = {"name": "TEST_UTM86 Alias", "phone": _phone(), "utm_source": SRC}
        body[keys["utm_medium"]] = MED
        body[keys["utm_campaign"]] = CAMP
        lid, lead = _post(admin_client, webhook_token, body)
        assert lead["utm_medium"] == MED, (keys, lead.get("utm_medium"))
        assert lead["utm_campaign"] == CAMP, (keys, lead.get("utm_campaign"))


# --- Mirror fallback: no utm_* keys at all ---
class TestMirrorFallback:
    def test_platform_and_campaign_mirrored(self, admin_client, webhook_token):
        lid, lead = _post(admin_client, webhook_token, {
            "name": "TEST_UTM86 Mirror", "phone": _phone(),
            "platform": "meta", "campaign": "diwali2026",
        })
        assert lead["utm_source"] == "meta", lead.get("utm_source")
        assert lead["utm_campaign"] == "diwali2026", lead.get("utm_campaign")
        assert lead.get("utm_medium") in (None, ""), lead.get("utm_medium")
        assert lead.get("ads_platform") == "meta"
        assert lead.get("campaign_name") == "diwali2026"


# --- Regression: verbatim utm_* keys ---
class TestVerbatim:
    def test_verbatim_utm_keys(self, admin_client, webhook_token):
        lid, lead = _post(admin_client, webhook_token, {
            "name": "TEST_UTM86 Verbatim", "phone": _phone(),
            "utm_source": SRC, "utm_medium": MED, "utm_campaign": CAMP,
        })
        assert (lead["utm_source"], lead["utm_medium"], lead["utm_campaign"]) == (SRC, MED, CAMP)


# --- Filtering ---
class TestFiltering:
    @pytest.mark.parametrize("field,value", [
        ("utm_campaign", CAMP), ("utm_medium", MED), ("utm_source", SRC),
    ])
    def test_filter(self, admin_client, field, value):
        r = admin_client.get(f"{BASE_URL}/api/leads",
                             params={field: value, "active": "all", "limit": 50}, timeout=60)
        assert r.status_code == 200, r.text
        items = r.json()["items"]
        assert len(items) >= 1, f"no leads for {field}={value}"
        for i in items:
            assert i.get(field) == value, (field, i.get("id"), i.get(field))

    def test_catalogs_contain_new_values(self, admin_client):
        r = admin_client.get(f"{BASE_URL}/api/catalogs", timeout=30)
        assert r.status_code == 200, r.text
        cats = r.json()
        for key, val in (("utm_source", SRC), ("utm_medium", MED), ("utm_campaign", "diwali2026")):
            names = [(c.get("name") if isinstance(c, dict) else c) for c in cats.get(key, [])]
            assert val in names, f"{val} missing from {key} catalog: {names[:25]}"


# --- Backfill v2 spot checks ---
class TestBackfillV2:
    def test_backfilled_web_leads_have_utm_campaign(self, admin_client):
        """Web-form leads (created via webhook) that have campaign_name must now expose
        utm_campaign after the v2 backfill. Verified directly against Mongo since the API
        has no webhook_id filter."""
        import asyncio
        from motor.motor_asyncio import AsyncIOMotorClient
        from dotenv import dotenv_values
        env = dotenv_values("/app/backend/.env")

        async def _check():
            cli = AsyncIOMotorClient(env["MONGO_URL"])
            db = cli[env["DB_NAME"]]
            try:
                total = await db.leads.count_documents({"webhook_id": {"$exists": True}})
                bad = await db.leads.find(
                    {"webhook_id": {"$exists": True}, "campaign_name": {"$nin": [None, ""]},
                     "utm_campaign": {"$in": [None, ""]}},
                    {"_id": 0, "id": 1}).to_list(20)
                marked = await db.leads.count_documents({"webhook_id": {"$exists": True}, "_utm_v": 2})
                return total, bad, marked
            finally:
                cli.close()

        total, bad, marked = asyncio.run(_check())
        print(f"web-form leads={total}, marked _utm_v=2 (backfilled)={marked}")
        assert not bad, f"web leads with campaign_name but no utm_campaign: {bad}"
        assert marked >= 1, "backfill marker _utm_v=2 not found on any web lead"

    def test_source_lead_website_filter_regression(self, admin_client):
        r = admin_client.get(f"{BASE_URL}/api/leads",
                             params={"source_lead": "Website", "active": "all", "limit": 25}, timeout=90)
        assert r.status_code == 200, r.text
        items = r.json()["items"]
        assert items, "no source_lead=Website leads found"
        for i in items:
            assert i.get("source_lead") == "Website", (i.get("id"), i.get("source_lead"))

    def test_known_leads_have_utm(self, admin_client):
        found = 0
        for lid in (500239, 500240):
            g = admin_client.get(f"{BASE_URL}/api/leads/{lid}", timeout=30)
            if g.status_code != 200:
                continue
            found += 1
            lead = g.json()
            assert lead.get("utm_campaign") or lead.get("utm_source"), (lid, lead.get("utm_source"))
        if found == 0:
            pytest.skip("earlier UTM test leads not present")
