import requests, os
from dotenv import dotenv_values
BASE = dotenv_values("/app/frontend/.env")["REACT_APP_BACKEND_URL"].rstrip("/")
s = requests.Session()
r = s.post(f"{BASE}/api/auth/login", json={"email": "admin@homeivf.com", "password": "HomeIVF@2026"}, timeout=30)
s.headers.update({"Authorization": f"Bearer {r.json()['access_token']}"})
for lid in (500241, 500242, 500243, 500239):
    g = s.get(f"{BASE}/api/leads/{lid}", timeout=30)
    if g.status_code != 200:
        print(lid, g.status_code); continue
    d = g.json()
    print(lid, "src=", d.get("utm_source"), "| med=", d.get("utm_medium"), "| camp=", d.get("utm_campaign"),
          "| source_lead=", d.get("source_lead"), "| active=", d.get("active"), "| _utm_v" in str(list(d.keys())), "_utm_v" in d)
