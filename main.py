import os
from datetime import datetime, timezone, timedelta
import requests
from dotenv import load_dotenv

PT_OFFSET = timedelta(hours=-7)  # Pacific Time (PDT, UTC-7)

def ts_to_pt(ms_timestamp):
    """Convert HubSpot millisecond timestamp to 'April 14, 2026 at 10:00 AM PT'."""
    if not ms_timestamp:
        return None
    try:
        dt_utc = datetime.fromtimestamp(int(ms_timestamp) / 1000, tz=timezone.utc)
        dt_pt = dt_utc + PT_OFFSET
        return dt_pt.strftime("%B %-d, %Y at %-I:%M %p PT")
    except Exception:
        return str(ms_timestamp)

load_dotenv()

HUBSPOT_API_KEY = os.getenv("HUBSPOT_API_KEY")
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "https://hook.us2.make.com/guai7nalwr2ud7oqckrve4s8j1jklyjm")

HEADERS = {
    "Authorization": f"Bearer {HUBSPOT_API_KEY}",
    "Content-Type": "application/json",
}

INTERNAL_DOMAINS = {"interprose.com"}

INTERNAL_TITLE_KEYWORDS = {
    "daily huddle", "standup", "stand-up", "stand up",
    "team meeting", "team sync", "weekly sync", "all hands",
    "all-hands", "1:1", "one on one", "one-on-one",
    "internal", "staff meeting", "company meeting",
}


def get_portal_id():
    resp = requests.get("https://api.hubapi.com/account-info/v3/details", headers=HEADERS)
    resp.raise_for_status()
    return str(resp.json().get("portalId", ""))


# ── Helpers ───────────────────────────────────────────────────────────────────

def ts_to_iso(ms_timestamp):
    """Convert HubSpot millisecond timestamp to ISO 8601 string."""
    if not ms_timestamp:
        return None
    try:
        return datetime.fromtimestamp(int(ms_timestamp) / 1000, tz=timezone.utc).isoformat()
    except Exception:
        return str(ms_timestamp)


def ts_to_date(ms_timestamp):
    """Convert HubSpot millisecond timestamp to YYYY-MM-DD string."""
    iso = ts_to_iso(ms_timestamp)
    return iso[:10] if iso else None


# ── HubSpot data fetchers ─────────────────────────────────────────────────────

def get_todays_meetings(days_offset=0):
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    from datetime import timedelta
    today = today + timedelta(days=days_offset)
    tomorrow = today.replace(hour=23, minute=59, second=59)

    url = "https://api.hubapi.com/crm/v3/objects/meetings/search"
    payload = {
        "filterGroups": [{
            "filters": [
                {"propertyName": "hs_meeting_start_time", "operator": "GTE", "value": str(int(today.timestamp() * 1000))},
                {"propertyName": "hs_meeting_start_time", "operator": "LTE", "value": str(int(tomorrow.timestamp() * 1000))},
            ]
        }],
        "properties": [
            "hs_meeting_title", "hs_meeting_start_time", "hs_meeting_end_time",
            "hs_meeting_body", "hs_meeting_outcome", "hs_meeting_location",
            "hubspot_owner_id", "hs_activity_type",
        ],
        "limit": 100,
    }
    resp = requests.post(url, headers=HEADERS, json=payload)
    resp.raise_for_status()
    return resp.json().get("results", [])


def get_meeting_contacts(meeting_id):
    url = f"https://api.hubapi.com/crm/v4/objects/meetings/{meeting_id}/associations/contacts"
    resp = requests.get(url, headers=HEADERS)
    resp.raise_for_status()
    return [r["toObjectId"] for r in resp.json().get("results", [])]


def get_contact_details(contact_id):
    properties = [
        "firstname", "lastname", "email", "phone", "company",
        "jobtitle", "industry", "website", "city", "country",
        "lifecyclestage", "hs_lead_status", "hubspot_owner_id",
        "num_associated_deals", "recent_deal_amount", "recent_deal_close_date",
        "hs_last_sales_activity_date", "hs_sales_email_last_replied",
        "createdate", "lastmodifieddate",
    ]
    url = f"https://api.hubapi.com/crm/v3/objects/contacts/{contact_id}"
    resp = requests.get(url, headers=HEADERS, params={"properties": ",".join(properties)})
    resp.raise_for_status()
    return resp.json()


def get_contact_notes(contact_id):
    url = "https://api.hubapi.com/crm/v3/objects/notes/search"
    payload = {
        "filterGroups": [{"filters": [
            {"propertyName": "associations.contact", "operator": "EQ", "value": str(contact_id)}
        ]}],
        "properties": ["hs_note_body", "hs_timestamp"],
        "sorts": [{"propertyName": "hs_timestamp", "direction": "DESCENDING"}],
        "limit": 5,
    }
    resp = requests.post(url, headers=HEADERS, json=payload)
    return resp.json().get("results", []) if resp.status_code == 200 else []


def _fetch_emails_by_association(association_type, object_id, max_fetch=150):
    """Fetch emails linked to a contact or deal, up to max_fetch."""
    url = "https://api.hubapi.com/crm/v3/objects/emails/search"
    results = []
    after = None

    while len(results) < max_fetch:
        payload = {
            "filterGroups": [{"filters": [
                {"propertyName": f"associations.{association_type}", "operator": "EQ", "value": str(object_id)}
            ]}],
            "properties": ["hs_email_subject", "hs_email_text", "hs_email_html", "hs_timestamp", "hs_email_direction"],
            "sorts": [{"propertyName": "hs_timestamp", "direction": "DESCENDING"}],
            "limit": 100,
        }
        if after:
            payload["after"] = after

        resp = requests.post(url, headers=HEADERS, json=payload)
        if resp.status_code != 200:
            break

        data = resp.json()
        results.extend(data.get("results", []))

        after = data.get("paging", {}).get("next", {}).get("after")
        if not after:
            break

    return results[:max_fetch]


def get_contact_deals(contact_id):
    url = f"https://api.hubapi.com/crm/v4/objects/contacts/{contact_id}/associations/deals"
    resp = requests.get(url, headers=HEADERS)
    if resp.status_code != 200:
        return []

    deals = []
    for item in resp.json().get("results", [])[:5]:
        deal_id = item["toObjectId"]
        deal_resp = requests.get(
            f"https://api.hubapi.com/crm/v3/objects/deals/{deal_id}",
            headers=HEADERS,
            params={"properties": "dealname,amount,dealstage,closedate,pipeline"},
        )
        if deal_resp.status_code == 200:
            deals.append(deal_resp.json())
    return deals


def get_combined_emails(contact_id, deals, max_emails=15):
    """
    Fetch emails from contact + all associated deals, deduplicate by ID,
    sort by date descending, return the most recent max_emails.
    """
    all_emails = {}

    for e in _fetch_emails_by_association("contact", contact_id):
        all_emails[e["id"]] = e

    for deal in deals:
        for e in _fetch_emails_by_association("deal", deal["id"]):
            all_emails[e["id"]] = e

    sorted_emails = sorted(
        all_emails.values(),
        key=lambda e: e["properties"].get("hs_timestamp") or "",
        reverse=True,
    )
    return sorted_emails[:max_emails]


def get_owner_details(owner_id):
    resp = requests.get(f"https://api.hubapi.com/crm/v3/owners/{owner_id}", headers=HEADERS)
    return resp.json() if resp.status_code == 200 else None


# ── Payload builder ───────────────────────────────────────────────────────────

def build_payload(meeting, contact, notes, deals, emails, owner, portal_id=""):
    """
    Construct the structured webhook payload.

    Fields overview
    ───────────────
    meeting          → meeting metadata (title, time, location, agenda)
    contact          → full contact profile
    sales_rep        → the owner/sales rep responsible for this meeting
    deals            → up to 5 associated deals (name, amount, stage, close date)
    recent_notes     → last 5 CRM notes (date + full body)
    email_history    → last 5 email interactions (date, subject, direction, body)
    meta             → run timestamp and briefing date for Make.com routing
    """
    mprops = meeting.get("properties", {})
    cprops = contact.get("properties", {})

    # ── Meeting ──────────────────────────────────────────────────────────────
    meeting_payload = {
        "id":         meeting["id"],
        "title":      mprops.get("hs_meeting_title"),
        "start_time": ts_to_pt(mprops.get("hs_meeting_start_time")),
        "end_time":   ts_to_pt(mprops.get("hs_meeting_end_time")),
        "location":   mprops.get("hs_meeting_location"),
        "agenda":     mprops.get("hs_meeting_body"),
        "outcome":    mprops.get("hs_meeting_outcome"),
        "type":       mprops.get("hs_activity_type"),
    }

    # ── Contact ──────────────────────────────────────────────────────────────
    first = cprops.get("firstname", "") or ""
    last  = cprops.get("lastname",  "") or ""
    contact_payload = {
        "id":                   contact["id"],
        "first_name":           first,
        "last_name":            last,
        "full_name":            f"{first} {last}".strip() or None,
        "email":                cprops.get("email"),
        "phone":                cprops.get("phone"),
        "job_title":            cprops.get("jobtitle"),
        "company":              cprops.get("company"),
        "industry":             cprops.get("industry"),
        "website":              cprops.get("website"),
        "city":                 cprops.get("city"),
        "country":              cprops.get("country"),
        "lifecycle_stage":      cprops.get("lifecyclestage"),
        "lead_status":          cprops.get("hs_lead_status"),
        "open_deal_count":      cprops.get("num_associated_deals"),
        "recent_deal_amount":   cprops.get("recent_deal_amount"),
        "recent_deal_close_date": ts_to_date(cprops.get("recent_deal_close_date")),
        "last_sales_activity":  ts_to_date(cprops.get("hs_last_sales_activity_date")),
        "last_email_replied":   ts_to_date(cprops.get("hs_sales_email_last_replied")),
        "created_at":           ts_to_date(cprops.get("createdate")),
        "last_modified":        ts_to_date(cprops.get("lastmodifieddate")),
        "hubspot_url":          f"https://app.hubspot.com/contacts/{portal_id}/contact/{contact['id']}" if portal_id else None,
    }

    # ── Sales rep ────────────────────────────────────────────────────────────
    if owner:
        sales_rep_payload = {
            "id":         str(owner.get("id", "")),
            "first_name": owner.get("firstName"),
            "last_name":  owner.get("lastName"),
            "full_name":  f"{owner.get('firstName', '')} {owner.get('lastName', '')}".strip() or None,
            "email":      owner.get("email"),
        }
    else:
        sales_rep_payload = None

    # ── Deals ────────────────────────────────────────────────────────────────
    deals_payload = [
        {
            "id":          d["id"],
            "name":        d["properties"].get("dealname"),
            "amount":      d["properties"].get("amount"),
            "stage":       d["properties"].get("dealstage"),
            "pipeline":    d["properties"].get("pipeline"),
            "close_date":  d["properties"].get("closedate"),
            "hubspot_url": f"https://app.hubspot.com/contacts/{portal_id}/deal/{d['id']}" if portal_id else None,
        }
        for d in deals
    ]

    # ── Notes ────────────────────────────────────────────────────────────────
    notes_payload = [
        {
            "date": ts_to_date(n["properties"].get("hs_timestamp")),
            "body": n["properties"].get("hs_note_body"),
        }
        for n in notes
    ]

    # ── Email history ────────────────────────────────────────────────────────
    emails_payload = [
        {
            "date":      ts_to_date(e["properties"].get("hs_timestamp")),
            "subject":   e["properties"].get("hs_email_subject"),
            "direction": e["properties"].get("hs_email_direction"),  # INCOMING / OUTGOING
            "body":      (e["properties"].get("hs_email_text") or e["properties"].get("hs_email_html") or "")[:800] or None,
        }
        for e in emails
    ]

    # ── Email history als tekstblok (voor AI-prompt in Make.com) ────────────
    direction_label = {"INCOMING_EMAIL": "INKOMEND", "FORWARDED_EMAIL": "DOORGESTUURD"}
    email_lines = []
    for e in emails_payload:
        direction = direction_label.get(e.get("direction", ""), "UITGAAND")
        body = (e.get("body") or "").strip()[:800]
        email_lines.append(
            f"[{e.get('date') or 'onbekend'}] {direction} — {e.get('subject') or 'Geen onderwerp'}\n{body}"
        )
    email_history_text = "\n\n---\n\n".join(email_lines) if email_lines else "Geen e-mailgeschiedenis beschikbaar."

    # ── Notes als tekstblok ──────────────────────────────────────────────────
    notes_text = "\n\n".join([
        f"[{n.get('date') or 'onbekend'}] {(n.get('body') or '').strip()}"
        for n in notes_payload
    ]) if notes_payload else "Geen notities beschikbaar."

    # ── Deals als tekstblok ──────────────────────────────────────────────────
    deals_text = "\n".join([
        f"- {d.get('name') or 'Naamloos'} | €{d.get('amount') or '?'} | Fase: {d.get('stage') or '?'} | Sluitdatum: {d.get('close_date') or '?'}"
        for d in deals_payload
    ]) if deals_payload else "Geen deals."

    # ── Meta ─────────────────────────────────────────────────────────────────
    now = datetime.now(timezone.utc)
    meta_payload = {
        "triggered_at":  now.isoformat(),
        "briefing_date": now.strftime("%d-%m-%Y"),
    }

    return {
        "meeting":              meeting_payload,
        "contact":              contact_payload,
        "sales_rep":            sales_rep_payload,
        "deals":                deals_payload,
        "recent_notes":         notes_payload,
        "email_history":        emails_payload,
        # ── Kant-en-klare tekstblokken voor Make.com AI-prompts ──
        "email_history_text":   email_history_text,
        "notes_text":           notes_text,
        "deals_text":           deals_text,
        "meta":                 meta_payload,
    }


# ── Webhook sender ────────────────────────────────────────────────────────────

def send_to_webhook(payload):
    resp = requests.post(WEBHOOK_URL, json=payload, timeout=15)
    resp.raise_for_status()
    return resp.status_code


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    print(f"\nInterprose Pre-Call Briefing — {datetime.now().strftime('%d-%m-%Y')}")
    print("=" * 55)

    import sys
    days_offset = int(sys.argv[1]) if len(sys.argv) > 1 else 0

    print(f"\n[1/3] Meetings ophalen...")
    portal_id = get_portal_id()
    meetings = get_todays_meetings(days_offset)

    if not meetings:
        print("Geen meetings gevonden.")
        return

    print(f"      {len(meetings)} meeting(s) gevonden.\n")

    for i, meeting in enumerate(meetings, 1):
        meeting_id = meeting["id"]
        title = meeting.get("properties", {}).get("hs_meeting_title", f"Meeting #{meeting_id}")

        if not title:
            print(f"[Meeting {i}/{len(meetings)}] Geen titel — overgeslagen")
            continue

        if any(kw in title.lower() for kw in INTERNAL_TITLE_KEYWORDS):
            print(f"[Meeting {i}/{len(meetings)}] {title} — intern, overgeslagen")
            continue

        print(f"[Meeting {i}/{len(meetings)}] {title}")

        contact_ids = get_meeting_contacts(meeting_id)
        if not contact_ids:
            print("  Geen contactpersonen gekoppeld, overslaan.\n")
            continue

        meeting_owner_id = meeting.get("properties", {}).get("hubspot_owner_id")
        meeting_owner = get_owner_details(meeting_owner_id) if meeting_owner_id else None

        for contact_id in contact_ids:
            print(f"  [2/3] Data ophalen voor contact {contact_id}...")
            contact = get_contact_details(contact_id)

            contact_email = contact.get("properties", {}).get("email", "") or ""
            contact_domain = contact_email.split("@")[-1].lower() if "@" in contact_email else ""
            if contact_domain in INTERNAL_DOMAINS:
                contact_name_log = f"{contact.get('properties', {}).get('firstname', '')} {contact.get('properties', {}).get('lastname', '')}".strip()
                print(f"  {contact_name_log} ({contact_email}) — intern, overgeslagen")
                continue
            notes   = get_contact_notes(contact_id)
            deals   = get_contact_deals(contact_id)
            emails  = get_combined_emails(contact_id, deals)

            owner = meeting_owner
            if not owner:
                fallback_owner_id = contact.get("properties", {}).get("hubspot_owner_id")
                owner = get_owner_details(fallback_owner_id) if fallback_owner_id else None

            contact_name = (
                f"{contact.get('properties', {}).get('firstname', '')} "
                f"{contact.get('properties', {}).get('lastname', '')}".strip()
                or f"Contact {contact_id}"
            )

            print(f"  [3/3] Webhook versturen voor {contact_name}...")
            payload = build_payload(meeting, contact, notes, deals, emails, owner, portal_id)
            status  = send_to_webhook(payload)
            print(f"        Verstuurd — HTTP {status}\n")

    print("Klaar!\n")


if __name__ == "__main__":
    main()
