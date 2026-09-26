"""WhatsApp Business Cloud API (Meta Graph API) service.

Live sending of template + session text messages, plus inbound webhook signature
verification and phone-number/template introspection. Config lives in settings
key="whatsapp_cloud" (managed in Admin → WhatsApp). No secrets in source.
"""
import re
import hmac
import hashlib
from typing import Optional

import httpx

from core.db import db

GRAPH_VERSION = "v25.0"


async def get_config() -> dict:
    return await db.settings.find_one({"key": "whatsapp_cloud"}, {"_id": 0}) or {}


async def is_configured() -> bool:
    c = await get_config()
    return bool(c.get("access_token") and c.get("phone_number_id"))


def norm_msisdn(to: Optional[str]) -> str:
    return re.sub(r"\D", "", str(to or ""))


def verify_signature(app_secret: str, body: bytes, header: Optional[str]) -> bool:
    if not app_secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.split("=", 1)[1])


async def _post_message(payload: dict) -> dict:
    c = await get_config()
    if not c.get("access_token") or not c.get("phone_number_id"):
        return {"ok": False, "error": "WhatsApp Cloud API not configured"}
    ver = c.get("graph_api_version") or GRAPH_VERSION
    url = f"https://graph.facebook.com/{ver}/{c['phone_number_id']}/messages"
    headers = {"Authorization": f"Bearer {c['access_token']}", "Content-Type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=20) as cl:
            r = await cl.post(url, headers=headers, json=payload)
        data = r.json()
    except Exception as e:
        return {"ok": False, "error": f"request failed: {e}"}
    if r.status_code >= 400 or data.get("error"):
        return {"ok": False, "error": (data.get("error") or {}).get("message", str(data)), "raw": data}
    wamid = (data.get("messages") or [{}])[0].get("id")
    return {"ok": True, "wamid": wamid, "raw": data}


async def send_text(to: str, body: str) -> dict:
    return await _post_message({
        "messaging_product": "whatsapp", "recipient_type": "individual",
        "to": norm_msisdn(to), "type": "text",
        "text": {"preview_url": False, "body": body},
    })


async def send_template(to: str, template_name: str, language: str = "en", body_params: Optional[list] = None) -> dict:
    template = {"name": template_name, "language": {"code": language or "en"}}
    if body_params:
        template["components"] = [{"type": "body", "parameters": [{"type": "text", "text": str(p)} for p in body_params]}]
    return await _post_message({
        "messaging_product": "whatsapp", "recipient_type": "individual",
        "to": norm_msisdn(to), "type": "template", "template": template,
    })


async def upload_media(data: bytes, content_type: str) -> dict:
    """Upload media bytes to Meta → returns a media id for sending (works without a public URL)."""
    c = await get_config()
    if not c.get("access_token") or not c.get("phone_number_id"):
        return {"ok": False, "error": "WhatsApp Cloud API not configured"}
    ver = c.get("graph_api_version") or GRAPH_VERSION
    url = f"https://graph.facebook.com/{ver}/{c['phone_number_id']}/media"
    files = {"file": ("upload", data, content_type or "application/octet-stream")}
    form = {"messaging_product": "whatsapp", "type": content_type or "application/octet-stream"}
    try:
        async with httpx.AsyncClient(timeout=60) as cl:
            r = await cl.post(url, headers={"Authorization": f"Bearer {c['access_token']}"}, data=form, files=files)
        j = r.json()
    except Exception as e:
        return {"ok": False, "error": str(e)}
    if j.get("id"):
        return {"ok": True, "id": j["id"]}
    return {"ok": False, "error": (j.get("error") or {}).get("message", str(j))}


async def send_media(to: str, mtype: str, link: str = None, media_id: str = None, caption: str = "", filename: str = "") -> dict:
    """Send an image/video/document message via Cloud API by Meta media id or hosted link."""
    mt = (mtype or "document").lower()
    if mt not in ("image", "video", "document", "audio"):
        mt = "document"
    obj = {}
    if media_id:
        obj["id"] = media_id
    elif link:
        obj["link"] = link
    if caption and mt in ("image", "video", "document"):
        obj["caption"] = caption
    if filename and mt == "document":
        obj["filename"] = filename
    return await _post_message({
        "messaging_product": "whatsapp", "recipient_type": "individual",
        "to": norm_msisdn(to), "type": mt, mt: obj,
    })


async def send_reaction(to: str, wamid: str, emoji: str) -> dict:
    return await _post_message({
        "messaging_product": "whatsapp", "recipient_type": "individual",
        "to": norm_msisdn(to), "type": "reaction",
        "reaction": {"message_id": wamid, "emoji": emoji or ""},
    })


async def send_lead_template(lead: dict, template: dict, require_template: bool = False) -> dict:
    """Send a templates_whatsapp record to a lead via Cloud API.

    Sends as an APPROVED Meta template (deliverable OUTSIDE Meta's 24-hour window)
    when the template is linked (wa_template_name set). A free-form session text only
    works INSIDE the 24h window; for new-lead automations/campaigns it fails with Meta
    error 131047 ('Re-engagement message'). So when require_template=True (automations,
    campaigns) we refuse the doomed free-text send and return an actionable error
    instead. Manual in-conversation sends keep the free-text fallback."""
    phone = lead.get("phone") or lead.get("mobile")
    if not phone:
        return {"ok": False, "error": "lead has no phone"}
    name = lead.get("contact_name") or lead.get("name") or ""
    body = (template.get("body") or "").replace("{{1}}", name)
    wa_name = template.get("wa_template_name")
    if wa_name:
        params = [name] if "{{1}}" in (template.get("body") or "") else None
        return await send_template(phone, wa_name, template.get("lang") or "en", params)
    if require_template:
        return {"ok": False, "error": (
            f"Template “{template.get('name')}” is not linked to an approved Meta template, "
            f"so it can only be sent as a free-form message inside the 24-hour customer "
            f"window (Meta rejects it with error 131047 for new leads). Open this WhatsApp "
            f"template and set its approved Meta template name + language to fix this."
        )}
    return await send_text(phone, body)


async def _graph_get(path: str, params: dict = None) -> dict:
    c = await get_config()
    if not c.get("access_token"):
        return {"error": {"message": "not configured"}}
    ver = c.get("graph_api_version") or GRAPH_VERSION
    url = f"https://graph.facebook.com/{ver}/{path}"
    p = {"access_token": c["access_token"], **(params or {})}
    try:
        async with httpx.AsyncClient(timeout=20) as cl:
            r = await cl.get(url, params=p)
        return r.json()
    except Exception as e:
        return {"error": {"message": str(e)}}


async def _graph_post(path: str, data: dict = None) -> dict:
    c = await get_config()
    if not c.get("access_token"):
        return {"error": {"message": "not configured"}}
    ver = c.get("graph_api_version") or GRAPH_VERSION
    url = f"https://graph.facebook.com/{ver}/{path}"
    try:
        async with httpx.AsyncClient(timeout=20) as cl:
            r = await cl.post(url, params={"access_token": c["access_token"]}, json=(data or {}))
        return r.json()
    except Exception as e:
        return {"error": {"message": str(e)}}


async def subscribe_waba() -> dict:
    """Subscribe the app to this WABA's webhooks so Meta delivers message + status
    events (sent/delivered/read/failed). Required for delivery-status tracking."""
    c = await get_config()
    if not c.get("waba_id"):
        return {"error": {"message": "WABA ID required"}}
    return await _graph_post(f"{c['waba_id']}/subscribed_apps")


async def get_subscribed_apps() -> dict:
    c = await get_config()
    if not c.get("waba_id"):
        return {"error": {"message": "WABA ID required"}}
    return await _graph_get(f"{c['waba_id']}/subscribed_apps")


async def check_app_subscriptions() -> dict:
    """Read the Meta app's webhook subscriptions (uses an app access token).
    Reveals the callback URL + subscribed fields for whatsapp_business_account —
    i.e. whether Meta is pointed at THIS CRM and the 'messages' field is on
    (which carries delivery/read status events)."""
    c = await get_config()
    app_id, app_secret = c.get("app_id"), c.get("app_secret")
    if not app_id or not app_secret:
        return {"error": {"message": "App ID and App Secret required"}}
    ver = c.get("graph_api_version") or GRAPH_VERSION
    url = f"https://graph.facebook.com/{ver}/{app_id}/subscriptions"
    try:
        async with httpx.AsyncClient(timeout=20) as cl:
            r = await cl.get(url, params={"access_token": f"{app_id}|{app_secret}"})
        return r.json()
    except Exception as e:
        return {"error": {"message": str(e)}}


async def list_phone_numbers() -> dict:
    c = await get_config()
    if not c.get("waba_id"):
        return {"error": {"message": "WABA ID required"}}
    return await _graph_get(f"{c['waba_id']}/phone_numbers", {"fields": "id,display_phone_number,verified_name,quality_rating"})


async def list_templates() -> dict:
    """Fetch ALL message templates for the WABA, following Meta's pagination so a newly
    approved template is never missed. An active WABA accumulates hundreds of template
    objects (approved + rejected + paused, across languages), and Meta returns them in
    pages — fetching only the first page silently dropped the newest ones. Returns
    {"data": [...all...]} like the raw Graph API response."""
    c = await get_config()
    if not c.get("waba_id"):
        return {"error": {"message": "WABA ID required"}}
    if not c.get("access_token"):
        return {"error": {"message": "not configured"}}
    ver = c.get("graph_api_version") or GRAPH_VERSION
    url = f"https://graph.facebook.com/{ver}/{c['waba_id']}/message_templates"
    params = {"access_token": c["access_token"], "fields": "name,status,language,category,components", "limit": 100}
    out = []
    try:
        async with httpx.AsyncClient(timeout=20) as cl:
            for _ in range(30):  # safety cap: 30 pages x 100 = 3000 templates
                r = await cl.get(url, params=params)
                j = r.json()
                if j.get("error"):
                    return j if not out else {"data": out}
                out.extend(j.get("data") or [])
                nxt = (j.get("paging") or {}).get("next")
                if not nxt:
                    break
                url, params = nxt, None  # Meta's 'next' is a full URL with cursor + token baked in
    except Exception as e:
        return {"error": {"message": str(e)}} if not out else {"data": out}
    return {"data": out}
