# RCA — "How are clinics allocated to patients?" (HomeIVF CRM)

**Scope:** Read-only investigation of production MongoDB (`hi-connect-1687-test_database`), active run `3b4204a1-3cce-43ab-8333-bbdcecbd1bb4`. Nothing was modified.

**Bottom line:** This CRM has **no clinic entity anywhere in production data** — no clinic catalog, no clinic custom-field definition, no clinic field on leads, no Meta mapping, and no clinic-allocation rule. The CRM does **not** allocate clinics to patients. The only "clinic" string in the whole DB is a *lost/disposition reason* called **"Clinic Not Available."** Any clinic list the user sees in a "support hub" is therefore coming from a **different / external system**, not this CRM.

---

## 1) custom_fields — clinic-like definitions
Total docs: **10**. Regex `clinic|centre|center|location|branch|hub` on key/label/aliases → **0 matches**.
All 10 are IVF lead-form questions (section `qa`), e.g.:
- `x_custom_want_to_consult_an_ivf_expert_at_home` — "Want to Consult an IVF Expert at Home?"
- `x_custom_for_how_many_years_have_you_been_trying_to_conceiv` — "For how many years have you been trying to conceive?"
- `x_custom_have_you_gone_through_any_ivf_treatment_before`, `x_custom_has_your_ivf_failed_before`, Hindi variants, etc.

**No clinic/centre/branch/location/hub custom field exists.**

## 2) catalogs — clinic-like types/names
Distinct `type` (13): `activity_type, country, follow_up_tag, followup_status, lead_stage, lost_reason, source_lead, stage, state, tag, utm_campaign, utm_medium, utm_source`. **No clinic/centre/branch/location type.**
Regex on type/name → **1 doc**: `{type:"tag", name:"Clinic Not Available", active:true}` — a disposition/lost tag, **not a clinic catalog**.

## 3) leads — clinic-like data
- **(a) custom object:** The complete custom-field namespace is enumerable from two sources — the 10 `x_custom_*` definitions above, plus ~130 `x_studio_*` keys mapped in `settings.lead_field_labels`. **None** of them is clinic/centre/branch/location/hub. (All are IVF questions, demographics, source, stage, doctor name, remarks, etc.) → **no clinic-like key in `custom`.**
- **(b)** N/A — no such key exists, so no value distribution.
- **(c) top-level fields:** leads with any of `clinic, clinic_name, clinic_id, centre, center, branch, location, hub, support_hub, assigned_clinic` → **0 leads**.
- **False positive to flag:** A count of leads where `fb_form_name`/`ads_campaign_name` matched the regex returned 20,488 — but this is spurious: `hub` matched **"Shub**hankar"** (podcast ad campaigns "…Doctor Gauri - Podcast Shubhankar"). `fb_form_name` clinic matches = **0**. Not a clinic signal.
- Related note: `leads.doctor_name` has 764 distinct values, all **doctor names** (Dr. Aiman, Dr. Gauri, etc.), not clinics. `users` (40) are callers/admins (`@homeivf.com`), no clinic attribute.

## 4) Where clinic values come from — they don't
- **Meta/Facebook (`settings.facebook`)**: `field_mapping` maps only `full_name→contact_name, phone_number→phone, email→email_from, city→city`. **No clinic mapping.** FB lead forms deliver only the IVF-question custom keys; no clinic field_data.
- **User-set changes:** `audit_logs` filtered for a field/key matching clinic-like terms → **0 records**. So no user ever edited a clinic field (there is none to edit).
- `messages` (Odoo-style chatter) stores only unstructured HTML notifications (`body`, no structured `field` key), so it can't be queried by field name (query timed out on full scan); the authoritative structured change log is `audit_logs`, which is zero. Chatter is not a clinic source.

## 5) settings — clinic / assignment rules
13 docs: `last_audit, facebook, whatsapp_cloud, gmail, lead_field_labels, role_permissions, last_sync, dup_scan, disposition_map, status_reset, source_norm_v1, follow_up_count_v1, meta_capi`. **None reference clinics or clinic-assignment rules.** `disposition_map` only lists "Clinic Not Available" under Closed. `automations` (4) are tag/WhatsApp/email triggers — no clinic allocation logic.

---

## Conclusion
The CRM neither stores nor allocates a clinic per patient. There is no clinic catalog, custom field, lead field, Meta mapping, or assignment automation. The "clinics" the user sees in the **support hub** originate in an external/different system and cannot be reconciled against this CRM because the CRM has no clinic data to compare against. If per-patient clinic allocation is a desired feature, it would have to be **built** (clinic catalog + a lead clinic field + allocation logic) — it does not exist today.
