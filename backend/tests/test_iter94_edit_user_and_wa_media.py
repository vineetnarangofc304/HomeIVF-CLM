"""Iteration 94 tests:
1) Admin PATCH /api/users/{id} - edit user name persistence
2) WhatsApp channel 12265 has media messages + source_campaign + ctwa_referral
3) /api/whatsapp/media?path=..&auth=.. serves media with correct content-type
"""
import os
import re
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://homeivf-crm-2.preview.emergentagent.com").rstrip("/")
ADMIN_EMAIL = "admin@homeivf.com"
ADMIN_PASSWORD = "HomeIVF@2026"
CALLER_EMAIL = "caller16@homeivf.com"


@pytest.fixture(scope="session")
def admin_token():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}, timeout=30)
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    return r.json()["access_token"]


@pytest.fixture(scope="session")
def admin_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


# ---------- Admin edit user ----------
class TestAdminEditUser:
    def test_list_users_and_find_caller(self, admin_headers):
        r = requests.get(f"{BASE_URL}/api/users", headers=admin_headers, timeout=30)
        assert r.status_code == 200
        users = r.json()
        assert isinstance(users, list)
        match = [u for u in users if u.get("email") == CALLER_EMAIL]
        assert match, f"{CALLER_EMAIL} not present"
        pytest.caller_user = match[0]

    def test_patch_user_name_and_verify(self, admin_headers):
        u = pytest.caller_user
        uid = u.get("id") or u.get("_id")
        original_name = u.get("name")
        new_name = "Himani Sharma QA"
        r = requests.patch(f"{BASE_URL}/api/users/{uid}", headers=admin_headers, json={"name": new_name}, timeout=30)
        assert r.status_code in (200, 204), f"patch failed: {r.status_code} {r.text}"

        # GET verify
        r2 = requests.get(f"{BASE_URL}/api/users", headers=admin_headers, timeout=30)
        assert r2.status_code == 200
        found = [x for x in r2.json() if (x.get("id") or x.get("_id")) == uid]
        assert found and found[0]["name"] == new_name, f"name not persisted: {found}"

        # revert
        rev = requests.patch(f"{BASE_URL}/api/users/{uid}", headers=admin_headers, json={"name": original_name}, timeout=30)
        assert rev.status_code in (200, 204)


# ---------- WA channel 12265 media ----------
class TestWhatsAppMedia:
    CHANNEL_ID = 12265

    def test_channel_has_source_and_ad(self, admin_headers):
        # Try channel detail endpoint variants
        candidates = [
            f"/api/whatsapp/channels/{self.CHANNEL_ID}",
            f"/api/whatsapp/channel/{self.CHANNEL_ID}",
        ]
        ch = None
        for path in candidates:
            r = requests.get(f"{BASE_URL}{path}", headers=admin_headers, timeout=30)
            if r.status_code == 200:
                ch = r.json()
                break
        if ch is None:
            # Fallback: list channels
            r = requests.get(f"{BASE_URL}/api/whatsapp/channels", headers=admin_headers, timeout=30)
            assert r.status_code == 200, f"channels list failed: {r.status_code}"
            data = r.json()
            items = data if isinstance(data, list) else data.get("items", data.get("channels", []))
            matches = [c for c in items if (c.get("id") == self.CHANNEL_ID or c.get("channel_id") == self.CHANNEL_ID)]
            assert matches, "channel 12265 not in list"
            ch = matches[0]
        pytest.wa_channel = ch
        # source_campaign check (may live in flat field or nested)
        flat = str(ch)
        assert "Test Fund New" in flat, f"source_campaign 'Test Fund New' not in channel: {flat[:400]}"
        assert "IVF Consultation Offer" in flat, f"ad headline not in channel: {flat[:400]}"

    def test_channel_messages_have_media(self, admin_headers):
        # Try messages endpoints
        paths = [
            f"/api/whatsapp/channels/{self.CHANNEL_ID}/messages",
            f"/api/whatsapp/messages?channel_id={self.CHANNEL_ID}",
        ]
        msgs = None
        for p in paths:
            r = requests.get(f"{BASE_URL}{p}", headers=admin_headers, timeout=30)
            if r.status_code == 200:
                d = r.json()
                msgs = d if isinstance(d, list) else d.get("items", d.get("messages", []))
                if msgs:
                    break
        assert msgs, f"No messages fetched for channel {self.CHANNEL_ID}"
        pytest.wa_msgs = msgs

        types_found = set()
        media_paths = []
        for m in msgs:
            t = m.get("type") or m.get("media_type") or ""
            types_found.add(t)
            mp = m.get("media_url") or m.get("media_path") or (m.get("media") or {}).get("path")
            if mp:
                media_paths.append((t, mp, m))
        assert media_paths, f"No media_path in any message. Types: {types_found}. Sample: {msgs[:2]}"
        pytest.wa_media = media_paths

        joined = " ".join([m.get("filename", "") or (m.get("media") or {}).get("filename", "") or "" for _, _, m in media_paths])
        # Not strictly required, informational
        print("types:", types_found, "filenames:", joined)

    def test_media_serve_endpoint(self, admin_token, admin_headers):
        media = getattr(pytest, "wa_media", [])
        assert media, "no media to check"
        # pick first image and first pdf if any
        for t, path, m in media:
            # path is either a raw storage path or already a URL like /api/whatsapp/media?path=..
            if path.startswith("/api/") or path.startswith("http"):
                if path.startswith("http"):
                    url = f"{path}&auth={admin_token}" if "?" in path else f"{path}?auth={admin_token}"
                else:
                    sep = "&" if "?" in path else "?"
                    url = f"{BASE_URL}{path}{sep}auth={admin_token}"
            else:
                url = f"{BASE_URL}/api/whatsapp/media?path={path}&auth={admin_token}"
            r = requests.get(url, timeout=30, allow_redirects=True)
            assert r.status_code == 200, f"media serve failed for {path}: {r.status_code}"
            ct = r.headers.get("content-type", "")
            print(f"path={path} type={t} content-type={ct}")
            # ensure not html/json error page
            assert not ct.startswith("application/json"), f"got json error for {path}: {r.text[:200]}"
            assert not ct.startswith("text/html"), f"got html error for {path}"
