"""Compile a grounded site brief from a website lead. No invented facts."""

from __future__ import annotations

import re
from typing import Any

COLLECTION_KINDS = ("blogs", "treatments")

_PHONE_LABELS = {"phone", "mobile", "whatsapp", "contact"}
_EMAIL_LABELS = {"email", "e-mail"}
_NAME_LABELS = {"name", "business", "clinic", "practice"}
_CITY_LABELS = {"city", "location", "place"}
_ADDRESS_LABELS = {"address"}
_HOURS_LABELS = {"hours", "opening hours", "timings"}
_ABOUT_LABELS = {"about", "what you do"}
_SPECIALTY_LABELS = {"specialty", "speciality", "specialization", "occupation", "role"}
_SERVICE_LABELS = {"services", "treatments", "treatment", "service"}
_TEAM_LABELS = {"team", "doctors", "staff"}
_FAQ_LABELS = {"faq", "faqs"}
_SERVICE_HINTS = (
    r"services?(?:\s+include|\s*:)\s*([^.]+)",
    r"treatments?(?:\s+include|\s*:)\s*([^.]+)",
    r"specialist care for\s*([^.]+)",
    r"care for\s*([^.]+)",
    r"care in [^.]{0,40} for\s*([^.]+)",
    r"speciali[sz]es in\s*([^.]+)",
)
_SERVICE_LEXICON = (
    "Bladder problems", "Prostate problems", "Kidney stones", "Erectile dysfunction",
    "Male infertility", "Urinary tract infection", "Urethral stricture", "Urological cancer care",
    "Robotic surgery", "Breast cancer", "Blood cancer", "Lung cancer", "Head & neck cancer",
    "Head and neck cancer", "Immunotherapy", "Targeted therapy", "Joint replacement",
    "Hip replacement", "Knee replacement", "Hip and knee", "Trauma surgery", "Trauma",
    "High risk pregnancy", "High-risk pregnancy", "Laparoscopic surgery", "Hysteroscopy",
    "Infertility treatment", "Robotic gynae surgery", "Pain management",
)
_SERVICE_REJECT = {
    "blogs", "blog", "home", "about", "about us", "contact", "contact us", "gallery",
    "videos", "media", "treatments", "treatment",
}
_TREATMENT_NAV = re.compile(
    r"treatments?\s+(.+?)(?:\s+blogs|\s+patient support|\s+contact us|\s+about us|$)",
    flags=re.I,
)


def _clean(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        value = ", ".join(_clean(item) for item in value if _clean(item))
    return " ".join(str(value or "").split())


def fact_rows(lead: dict) -> list[dict[str, str]]:
    confirmed = lead.get("confirmed") or []
    extracted = lead.get("extracted") or []
    rows = confirmed if confirmed else extracted
    clean = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        label = _clean(row.get("label"))
        value = _clean(row.get("value"))
        if label and value:
            clean.append({"label": label, "value": value})
    return clean


def _facts_by_label(rows: list[dict[str, str]]) -> dict[str, str]:
    found: dict[str, str] = {}
    for row in rows:
        key = row["label"].casefold()
        if key not in found:
            found[key] = row["value"]
    return found


def _first(facts: dict[str, str], labels: tuple[str, ...] | set[str]) -> str:
    ordered = labels if isinstance(labels, tuple) else tuple(labels)
    for label in ordered:
        if facts.get(label):
            return facts[label]
    return ""


def _label_match(facts: dict[str, str], needles: tuple[str, ...]) -> str:
    for label, value in facts.items():
        if any(needle in label for needle in needles):
            return value
    return ""


def _split_list(value: str) -> list[str]:
    if not value:
        return []
    parts = re.split(r"\s*(?:,|;|\n|/)\s*", value)
    items = []
    for part in parts:
        item = _clean(re.sub(r"^(?:and|&)\s+", "", part, flags=re.I))
        item = _clean(re.sub(r"\s+(?:and|&)$", "", item, flags=re.I))
        if item and item.casefold() not in {seen.casefold() for seen in items}:
            items.append(item)
    return items[:12]


def _lookup(lead: dict) -> dict[str, Any]:
    lookup = ((lead.get("whatsapp") or {}).get("last_lookup") or {})
    return lookup if isinstance(lookup, dict) else {}


def _source_text(lead: dict) -> str:
    about = lead.get("about") or {}
    lookup = _lookup(lead)
    parts = [
        about.get("website_url") or "",
        about.get("listing_name") or "",
        about.get("transcript") or "",
        lookup.get("page_excerpt") or "",
        lookup.get("found") or "",
    ]
    for row in fact_rows(lead):
        parts.append(f"{row['label']}: {row['value']}")
    contact = lead.get("contact") or {}
    parts.extend([
        contact.get("name") or "",
        contact.get("email") or "",
        contact.get("phone") or "",
    ])
    for item in lead.get("resources") or []:
        if isinstance(item, dict):
            parts.append(item.get("filename") or "")
            parts.append(item.get("url") or "")
    for item in lookup.get("images") or []:
        if isinstance(item, dict):
            parts.append(item.get("url") or "")
            parts.append(item.get("filename") or "")
    return "\n".join(part for part in parts if part)


def _grounded_phrase(value: str, source: str) -> bool:
    folded = re.sub(r"\s+", " ", value).casefold()
    haystack = re.sub(r"\s+", " ", source).casefold()
    return bool(folded) and folded in haystack


def _services(facts: dict[str, str], source_text: str, about_text: str) -> list[str]:
    labeled = _first(facts, _SERVICE_LABELS) or _label_match(facts, ("service", "treatment"))
    items = _split_list(labeled)
    blobs = [labeled, about_text, source_text]
    if not items:
        match = _TREATMENT_NAV.search(source_text)
        if match:
            nav_blob = _clean(match.group(1))
            nav_items = []
            for phrase in (
                "Bladder problems",
                "Prostate problems",
                "Kidney stones",
                "Erectile dysfunction",
                "Male infertility",
                "Urinary tract infection",
                "Urethral stricture",
                "Urological cancer care",
                "Robotic surgery",
            ):
                if phrase.casefold() in nav_blob.casefold() and _grounded_phrase(phrase, source_text):
                    nav_items.append(phrase)
            if not nav_items:
                nav_items = [item for item in _split_list(nav_blob) if 3 < len(item) <= 40]
            items = nav_items
    if not items:
        for blob in blobs:
            for pattern in _SERVICE_HINTS:
                match = re.search(pattern, blob or "", flags=re.I)
                if not match:
                    continue
                captured = _clean(match.group(1))
                if captured and _grounded_phrase(captured, source_text + " " + about_text):
                    items = _split_list(captured)
                    break
            if items:
                break
    haystack = f"{source_text} {about_text} {labeled}"
    lexicon = [phrase for phrase in _SERVICE_LEXICON if phrase.casefold() in haystack.casefold()]
    if lexicon and (not items or all(item.casefold() in _SERVICE_REJECT or len(item) > 42 for item in items)):
        items = lexicon
    elif lexicon:
        for phrase in lexicon:
            if phrase.casefold() not in {item.casefold() for item in items}:
                items.append(phrase)
    grounded = []
    for item in items:
        folded = item.casefold()
        if folded in _SERVICE_REJECT or len(item) > 48 or folded.endswith(" dr") or folded in {"gurugram dr"}:
            continue
        if _grounded_phrase(item, haystack) or folded in haystack.casefold():
            grounded.append(item)
    deduped = []
    folded_all = [item.casefold() for item in grounded]
    for item in grounded:
        folded = item.casefold()
        if folded == "trauma" and any("trauma surgery" == other for other in folded_all):
            continue
        if folded == "hip and knee" and any(other in {"hip replacement", "knee replacement", "joint replacement"} for other in folded_all):
            continue
        deduped.append(item)
    return deduped[:12]


def _specialty(facts: dict[str, str], source_text: str, about_text: str, name: str) -> str:
    labeled = _first(facts, _SPECIALTY_LABELS) or _label_match(facts, ("special", "occupation", "role"))
    if labeled and len(labeled) <= 80:
        return labeled
    haystack = f"{about_text}\n{source_text}"
    patterns = (
        r"\b((?:consultant\s+)?(?:urologist|surgeon|physician|dentist|dermatologist|cardiologist|orthop(?:a)?edic(?:\s+surgeon)?|gynaecologist|gynecologist|pediatrician|paediatrician)(?:\s*(?:&|and)\s*[\w\s]+)?)",
        r"specialty[:\s]+([A-Za-z][A-Za-z\s/&-]{3,60})",
    )
    for pattern in patterns:
        match = re.search(pattern, haystack, flags=re.I)
        if match:
            value = _clean(match.group(1))
            if value and _grounded_phrase(value, haystack) and value.casefold() != name.casefold():
                return value[:80]
    return ""


_ABOUT_SKIP = (
    "book appointment",
    "open maps",
    "explore clinic",
    "know more",
    "happy patients",
    "meet our experts",
    "patient support",
    "video gallery",
    "consult now",
    "skip to content",
    "menu home",
    "book an appointment",
)
_BANNER_HINTS = ("hero-combined", "banner", "slider", "carousel", "og-image", "placeholder")
_PORTRAIT_HINTS = ("doctor", "portrait", "profile", "headshot", "dsc_", "dr-", "dr_")
_CLINIC_HINTS = ("clinic", "hospital", "reception", "consult", "chamber", "centre", "center")
_DEGREE = re.compile(
    r"\b(?:MBBS|BDS|BAMS|BHMS|MD|MS|MCh|DM|DNB|MDS|FRCS|MRCOG|FRCOG|FMAS|FAIS|MNAMS)"
    r"(?:\s*[,/&]\s*[A-Za-z.][A-Za-z0-9.&/\s-]{0,40}){0,6}",
    flags=re.I,
)


def _about_long(about_text: str, excerpt: str, name: str, source_text: str) -> str:
    parts = [about_text] if about_text else []
    extras = 0
    for sentence in re.split(r"(?<=[.!?])\s+", excerpt or ""):
        clean = _clean(sentence)
        folded = clean.casefold()
        if len(clean) < 50 or len(clean) > 240:
            continue
        if clean[-1] not in ".!?":
            continue
        if any(skip in folded for skip in _ABOUT_SKIP):
            continue
        if clean.count("|") or ":" in clean[:40] or folded.startswith(("home ", "about us", "treatments ")):
            continue
        token = (name.split()[-1] if name else "") or "clinic"
        if token.casefold() not in folded and "clinic" not in folded and "urolog" not in folded:
            continue
        if not _grounded_phrase(clean, source_text):
            continue
        if folded not in " ".join(parts).casefold():
            parts.append(clean)
            extras += 1
        if extras >= 3 or len(" ".join(parts)) >= 700:
            break
    return _clean(" ".join(parts))[:900]


def _media_row(item: dict[str, Any], default_kind: str) -> dict[str, str] | None:
    url = _clean(item.get("url"))
    local_path = _clean(item.get("local_path"))
    if not url and not local_path:
        return None
    row = {
        "url": url,
        "filename": _clean(item.get("filename")),
        "kind": _clean(item.get("kind")) or default_kind,
    }
    if local_path:
        row["local_path"] = local_path
    if item.get("alt"):
        row["alt"] = _clean(item.get("alt"))
    return row


def _image_blob(row: dict[str, str]) -> str:
    return " ".join(
        part for part in (row.get("filename"), row.get("alt"), row.get("url"), row.get("kind")) if part
    ).casefold()


def classify_photo(row: dict[str, str]) -> str:
    blob = _image_blob(row)
    if any(hint in blob for hint in _BANNER_HINTS):
        return "banner"
    if any(hint in blob for hint in _PORTRAIT_HINTS):
        return "portrait"
    if any(hint in blob for hint in _CLINIC_HINTS):
        return "clinic"
    return "photo"


def _rank_photos(photos: list[dict[str, str]]) -> list[dict[str, str]]:
    ranked = []
    for row in photos:
        kind = classify_photo(row)
        if kind == "banner":
            continue
        item = dict(row)
        item["role"] = kind
        ranked.append(item)
    order = {"portrait": 0, "clinic": 1, "photo": 2}
    ranked.sort(key=lambda item: order.get(item.get("role") or "photo", 3))
    return ranked[:8]


def _media(lead: dict) -> dict[str, list[dict[str, str]]]:
    logo = []
    photos = []
    for item in lead.get("resources") or []:
        if not isinstance(item, dict):
            continue
        row = _media_row(item, "photo")
        if not row:
            continue
        if row["kind"] == "logo":
            logo.append(row)
        elif row["kind"] in {"photo", "clip", ""} and not str(row.get("filename") or "").casefold().endswith(".svg"):
            photos.append(row)
    seen = {
        (row.get("url") or row.get("local_path") or row.get("filename") or "")
        for row in logo + photos
    }
    for item in _lookup(lead).get("images") or []:
        if not isinstance(item, dict):
            continue
        row = _media_row(item, "photo")
        if not row:
            continue
        key = row.get("url") or row.get("local_path") or row.get("filename") or ""
        if key and key in seen:
            continue
        if row["kind"] == "logo" and not logo:
            logo.append(row)
            if key:
                seen.add(key)
        elif row["kind"] != "logo" and not str(row.get("filename") or "").casefold().endswith(".svg"):
            photos.append(row)
            if key:
                seen.add(key)
    return {"logo": logo[:1], "photos": _rank_photos(photos)}


def _credentials(source_text: str) -> str:
    match = _DEGREE.search(source_text or "")
    if not match:
        return ""
    value = _clean(match.group(0)).strip(" ,;/")
    return value[:120] if _grounded_phrase(value, source_text) else ""


def _years(source_text: str) -> str:
    match = re.search(r"\b(\d{1,2}\+?\s+years(?:\s+of\s+experience)?)\b", source_text or "", flags=re.I)
    if not match:
        return ""
    value = _clean(match.group(1))
    return value if _grounded_phrase(value, source_text) else ""


def _faqs(name: str, business: dict[str, str], services: list[str], source_text: str) -> list[dict[str, str]]:
    faqs = []
    place = business.get("address") or business.get("city") or ""
    if place:
        faqs.append({
            "question": f"Where does {name} consult?" if name else "Where is the clinic?",
            "answer": place,
        })
    if business.get("phone"):
        faqs.append({
            "question": "How can I book a consultation?",
            "answer": f"Call {business['phone']}" + (f" or visit {place}." if place else "."),
        })
    if services:
        faqs.append({
            "question": f"What care does {name} provide?" if name else "What care is offered?",
            "answer": ", ".join(services[:8]),
        })
    if business.get("hours"):
        faqs.append({
            "question": "When is the clinic open?",
            "answer": business["hours"],
        })
    _ = source_text
    return faqs[:4]


def _treatment_copy(name: str, clinic: str, source_text: str) -> tuple[str, str]:
    excerpt = f"{clinic} provides care for {name}."
    body = excerpt
    needle = name.casefold()
    sentences = []
    for sentence in re.split(r"(?<=[.!?])\s+", source_text or ""):
        clean = _clean(sentence)
        if needle not in clean.casefold():
            continue
        if len(clean) < 40 or len(clean) > 280:
            continue
        if any(skip in clean.casefold() for skip in _ABOUT_SKIP):
            continue
        sentences.append(clean)
        if len(sentences) >= 2:
            break
    if sentences:
        excerpt = sentences[0][:240]
        body = " ".join(sentences)[:800]
    return excerpt, body


def _collection_seeds(services: list[str], source_text: str, business_name: str = "") -> dict[str, list[dict[str, str]]]:
    treatments = []
    clinic = business_name or "This clinic"
    for name in services:
        slug = re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-") or "item"
        excerpt, body = _treatment_copy(name, clinic, source_text)
        treatments.append({
            "slug": slug,
            "title": name,
            "excerpt": excerpt,
            "body": body,
            "source": "confirmed_facts",
        })
    _ = source_text
    blogs: list[dict[str, str]] = []
    # Blogs are seeded only when a later CMS entry exists. The brief does not invent posts.
    _ = source_text
    return {"blogs": blogs, "treatments": treatments}


def compile_brief(lead: dict) -> dict[str, Any]:
    """Return only facts that are already on the lead."""
    contact = lead.get("contact") or {}
    about = lead.get("about") or {}
    design = lead.get("design") or {}
    lookup = _lookup(lead)
    rows = fact_rows(lead)
    facts = _facts_by_label(rows)
    source_text = _source_text(lead)
    name = _first(facts, _NAME_LABELS) or _clean(contact.get("name"))
    phone = _first(facts, _PHONE_LABELS) or _clean(contact.get("phone"))
    email = _first(facts, _EMAIL_LABELS) or _clean(contact.get("email"))
    if email.casefold() in {"local-tester@example.com"}:
        email = _first(facts, _EMAIL_LABELS)
    city = _first(facts, _CITY_LABELS)
    address = _first(facts, _ADDRESS_LABELS)
    hours = _first(facts, _HOURS_LABELS)
    about_text = facts.get("about") or _first(facts, ("what you do",)) or _clean(about.get("transcript"))
    specialty = (
        facts.get("occupation")
        or facts.get("role")
        or facts.get("specialty")
        or facts.get("speciality")
        or _specialty(facts, source_text, about_text, name)
    )
    about_long = _about_long(about_text, _clean(lookup.get("page_excerpt")), name, source_text)
    services = _services(facts, source_text, about_text)
    team = _split_list(_first(facts, _TEAM_LABELS))
    faqs = []
    faq_text = _first(facts, _FAQ_LABELS)
    if faq_text:
        faqs.append({"question": "FAQ", "answer": faq_text})
    media = _media(lead)
    collections = _collection_seeds(services, source_text, name)
    credentials = _clean(facts.get("credentials") or facts.get("qualification") or facts.get("qualifications")) or _credentials(source_text)
    credentials = credentials.replace("[", "").replace("]", "").replace("'", "").replace('"', "")
    years = _years(source_text)
    source_kind = _clean(about.get("source")) or (
        "website" if about.get("website_url") else "google" if about.get("listing_name") else "words"
    )
    extra_source = "\n".join(
        part for part in (specialty, about_long, ", ".join(services), address, hours) if part
    )
    if not faqs:
        faqs = _faqs(name, {"address": address, "city": city, "phone": phone, "hours": hours}, services, source_text)
    return {
        "lead_id": _clean(lead.get("id")),
        "source": {
            "kind": source_kind,
            "website_url": _clean(about.get("website_url")),
            "listing_name": _clean(about.get("listing_name")),
            "transcript": _clean(about.get("transcript")),
        },
        "business": {
            "name": name,
            "phone": phone,
            "email": email,
            "city": city,
            "address": address,
            "hours": hours,
            "about": about_text,
            "about_long": about_long or about_text,
            "specialty": specialty,
            "services": services,
            "team": team,
            "faqs": faqs,
            "credentials": credentials,
            "years": years,
        },
        "facts": rows,
        "media": media,
        "design": {
            "reference_url": _clean(design.get("reference_url")),
            "notes": _clean(design.get("notes")),
        },
        "collections": collections,
        "source_text": f"{source_text}\n{extra_source}"[:12000],
        "collection_kinds": list(COLLECTION_KINDS),
    }


def brief_summary(brief: dict) -> dict[str, Any]:
    """Short customer-facing summary of what the build will use."""
    business = brief.get("business") or {}
    source = brief.get("source") or {}
    used = []
    if source.get("website_url"):
        used.append({"label": "Website", "value": source["website_url"]})
    elif source.get("listing_name"):
        used.append({"label": "Google Business", "value": source["listing_name"]})
    elif source.get("transcript"):
        used.append({"label": "In your words", "value": source["transcript"][:240]})
    for key, label in (
        ("name", "Name"),
        ("phone", "Phone"),
        ("email", "Email"),
        ("city", "City"),
        ("address", "Address"),
        ("about", "About"),
        ("specialty", "Specialty"),
    ):
        if business.get(key):
            used.append({"label": label, "value": business[key]})
    if business.get("services"):
        used.append({"label": "Services", "value": ", ".join(business["services"])})
    return {
        "source": source,
        "details": used,
        "design_reference": (brief.get("design") or {}).get("reference_url") or "",
        "has_logo": bool((brief.get("media") or {}).get("logo")),
        "photo_count": len((brief.get("media") or {}).get("photos") or []),
    }
