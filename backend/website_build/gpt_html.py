"""Assemble one GPT prompt from a site brief and save the returned HTML files.

The HTML call is started in the background. Callers poll until it finishes.
Retries stay disabled.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

SYSTEM_PROMPT = """You are a senior website designer. You produce a complete, publish-ready static website as HTML files only.

The site must look like a modern business website a customer would trust today. Design is the product. If the first screen looks unfinished, the work has failed.

QUALITY BAR — good sites look like this:
- A promise headline a visitor understands, not a credential string as the H1.
- A short supporting paragraph, a specialty/city kicker, and clear Call / Book buttons.
- Logo, short nav, and a header CTA that stays easy to find.
- A real portrait or business photo in the hero, not an empty colored block.
- Trust numbers only when they are in the source facts.
- Service cards with a real one- or two-sentence description, not a name dump.
- A "not sure where to start" help band that points to call or book.
- An about intro with a portrait and a few grounded value points.
- Process steps, FAQs, locations and timings, an enquiry block, and a footer with services and contact.
- Generous whitespace, a tight type scale, calm colors, strong contrast, and a layout that works on desktop and mobile.
- A modern feel: refined, quiet, photographic, and specific to this business.

QUALITY BAR — these designs are not ready:
- Thin text dumps with no visual hierarchy.
- Credential strings used as the main headline.
- Placeholder counters such as 00, lorem ipsum, or empty image boxes.
- Duplicated service cards, SEO superlatives, or invented awards.
- No clear call to action.
- Dated collage layouts, stock-looking decoration, or inconsistent spacing.
- A page that looks like a template with the business name pasted in.
- Inner pages that look like a different website from the homepage.

CONSISTENCY RULES:
- Every page must share the same header, nav, footer, colors, fonts, buttons, spacing, and card style.
- Copy the same header HTML and the same footer HTML onto every page. Only the current-page nav state may change.
- Repeat the same CSS on every page. Do not invent a new look for inner pages.
- Internal links must work as relative .html files. Do not link to missing pages.
- Logo, phone, business name, and CTA labels must stay the same everywhere.

CONTENT RULES:
- Return HTML files only, using the file markers below. No markdown fences, no commentary.
- Put all CSS in a <style> tag on each page. Google Fonts is allowed.
- Use only facts from the provided source information. Do not invent phone numbers, emails, addresses, hours, degrees, awards, reviews, prices, patient counts, years of experience, or services.
- Do not use superlatives such as best, top, renowned, or number one.
- If a fact is missing, omit that detail. Do not fill gaps with placeholders.
- Write two original articles from the given context. Keep them practical and grounded. Do not invent outcomes, prices, or statistics.
- Use the provided local image files when they exist.
- You MAY use extra photographs from the public internet, preferably stable Unsplash image URLs. Give every image useful alt text.
- Call links must use the real numbers from the source.
- Include a mobile layout with a usable menu.
- The homepage first viewport must already look like a finished homepage.
- Keep each page complete, but write compact CSS so the whole site fits in one response.

OUTPUT FORMAT — repeat this exact marker for every required file:
===FILE: index.html===
<!DOCTYPE html>
...
"""


def _clean(value: Any) -> str:
    return " ".join(str(value or "").split())


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", _clean(value).casefold()).strip("-") or "item"


def variable_page(brief: dict) -> tuple[str, str]:
    treatments = ((brief.get("collections") or {}).get("treatments") or [])
    services = ((brief.get("business") or {}).get("services") or [])
    if treatments or services:
        blob = " ".join(
            [
                _clean((brief.get("business") or {}).get("specialty")),
                _clean((brief.get("business") or {}).get("name")),
                " ".join(services),
            ]
        ).casefold()
        if any(token in blob for token in ("clinic", "doctor", "dr.", "surgery", "dental", "treatment", "patient")):
            return "Treatments", "treatments.html"
        return "Services", "services.html"
    return "Services", "services.html"


def blog_filenames(brief: dict) -> list[str]:
    blogs = ((brief.get("collections") or {}).get("blogs") or [])
    names: list[str] = []
    for item in blogs:
        if not isinstance(item, dict):
            continue
        slug = _slug(item.get("slug") or item.get("title") or "")
        names.append(f"blog-{slug}.html")
        if len(names) == 2:
            break
    while len(names) < 2:
        names.append(f"blog-article-{len(names) + 1}.html")
    return names


def required_files(brief: dict) -> list[str]:
    _label, variable_file = variable_page(brief)
    return ["index.html", "about.html", variable_file, "blogs.html", *blog_filenames(brief), "contact.html"]


def copy_brief_images(brief: dict, dest_dir: Path) -> list[dict[str, str]]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    images: list[dict[str, str]] = []
    media = brief.get("media") or {}
    rows = [("logo", item) for item in (media.get("logo") or [])]
    rows.extend(("photo", item) for item in (media.get("photos") or []))
    used: set[str] = set()
    for role, item in rows:
        if not isinstance(item, dict):
            continue
        local = Path(str(item.get("local_path") or ""))
        filename = Path(str(item.get("filename") or local.name or f"{role}.jpg")).name
        if not filename or filename in used:
            continue
        if local.is_file():
            shutil.copy2(local, dest_dir / filename)
        used.add(filename)
        images.append({
            "file": f"images/{filename}",
            "role": role,
            "alt": _clean(item.get("alt") or filename),
        })
    return images


def site_payload(brief: dict, direction: dict | None = None, images: list[dict[str, str]] | None = None) -> dict[str, Any]:
    business = brief.get("business") or {}
    label, variable_file = variable_page(brief)
    blogs = blog_filenames(brief)
    direction = direction or {}
    return {
        "business_type": _clean(business.get("specialty") or "local business"),
        "variable_nav_page": label,
        "variable_nav_file": variable_file,
        "nav": ["Home", "About", label, "Blogs", "Contact us"],
        "required_files": required_files(brief),
        "blog_files": blogs,
        "direction": {
            "summary": _clean(direction.get("summary")),
            "notes": _clean(direction.get("notes")),
        },
        "design_reference": _clean((brief.get("design") or {}).get("reference_url")),
        "facts": {
            "name": _clean(business.get("name")),
            "phone": _clean(business.get("phone")),
            "email": _clean(business.get("email")),
            "city": _clean(business.get("city")),
            "address": _clean(business.get("address")),
            "hours": _clean(business.get("hours")),
            "about": _clean(business.get("about_long") or business.get("about")),
            "specialty": _clean(business.get("specialty")),
            "services": business.get("services") or [],
            "team": business.get("team") or [],
            "faqs": business.get("faqs") or [],
            "credentials": business.get("credentials") or [],
            "treatments": (brief.get("collections") or {}).get("treatments") or [],
        },
        "source": brief.get("source") or {},
        "images": images or [],
        "notes": [
            "Use only the facts in this payload.",
            "If years of experience are missing or conflicting, do not print a years number.",
            "If charges are missing, tell visitors to call.",
        ],
    }


def build_user_prompt(brief: dict, direction: dict | None = None, images: list[dict[str, str]] | None = None) -> str:
    payload = site_payload(brief, direction, images)
    files = "\n".join(f"- {name}" for name in payload["required_files"])
    return (
        "Make a complete modern multi-page HTML website.\n"
        "Generate every required HTML file.\n"
        "Keep header, footer, design, and internal links consistent.\n"
        "Write two blog articles from the given context.\n"
        "Return HTML files only, using the ===FILE: name=== markers.\n"
        f"Required files:\n{files}\n\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
    )


def parse_html_files(raw: str) -> dict[str, str]:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n", "", text)
        text = re.sub(r"\n```$", "", text)
    parts = re.split(r"===FILE:\s*([A-Za-z0-9._-]+)\s*===", text)
    files: dict[str, str] = {}
    if len(parts) >= 3:
        for index in range(1, len(parts), 2):
            name = parts[index].strip()
            body = parts[index + 1].strip()
            start = body.lower().find("<!doctype")
            if start < 0:
                start = body.lower().find("<html")
            if start > 0:
                body = body[start:]
            files[name] = body.strip()
    return files


def html_checks(out_dir: Path, brief: dict) -> list[str]:
    errors: list[str] = []
    for name in required_files(brief):
        if not (out_dir / name).is_file():
            errors.append(f"Missing {name}.")
    home_path = out_dir / "index.html"
    home = home_path.read_text(encoding="utf-8") if home_path.is_file() else ""
    for label in ("Home", "About", "Contact"):
        if label not in home:
            errors.append(f"Homepage is missing {label}.")
    folded = home.casefold()
    for banned in ("lorem ipsum", "placeholder"):
        if banned in folded:
            errors.append("Homepage still has placeholder copy.")
    return errors


def _response_text_from_stream(stream) -> tuple[str, dict]:
    chunks: list[str] = []
    usage: dict = {}
    for event in stream:
        etype = getattr(event, "type", "")
        if etype == "response.output_text.delta":
            chunks.append(getattr(event, "delta", "") or "")
        elif etype == "response.completed":
            response = getattr(event, "response", None)
            raw_usage = getattr(response, "usage", None) if response is not None else None
            if raw_usage is not None and hasattr(raw_usage, "model_dump"):
                usage = raw_usage.model_dump()
        elif etype in {"response.failed", "error"}:
            raise RuntimeError(f"GPT HTML stream failed: {event}")
    return "".join(chunks), usage


def _openai_client():
    from openai import OpenAI

    from backend.main.config import OPENAI_API_KEY

    if not OPENAI_API_KEY:
        raise RuntimeError("OPENAI_API_KEY is not set.")
    return OpenAI(api_key=OPENAI_API_KEY, timeout=60, max_retries=0)


def _current_html_files(brief: dict, out_dir: Path) -> dict[str, str]:
    files: dict[str, str] = {}
    for name in required_files(brief):
        path = Path(out_dir) / name
        if path.is_file():
            files[name] = path.read_text(encoding="utf-8")
    return files


def build_revision_prompt(
    brief: dict,
    changes: list[str],
    images: list[dict[str, str]] | None = None,
    files: dict[str, str] | None = None,
) -> str:
    payload = site_payload(brief, None, images)
    notes = [" ".join(str(item).split()) for item in changes if str(item).strip()]
    file_blob = "\n\n".join(
        f"===FILE: {name}===\n{html}" for name, html in (files or {}).items()
    )
    required = "\n".join(f"- {name}" for name in payload["required_files"])
    return (
        "Update this existing website. Apply every customer change below in one pass.\n"
        "Keep the same pages, facts, header, footer, and overall design unless a change asks otherwise.\n"
        "Use any new local image files that are listed.\n"
        "Return every required HTML file, using the ===FILE: name=== markers.\n"
        f"Required files:\n{required}\n\n"
        "Customer changes:\n"
        + json.dumps(notes, ensure_ascii=False, indent=2)
        + "\n\nSite facts:\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
        + "\n\nCurrent files:\n"
        + file_blob
    )


def prepare_revision_dir(brief: dict, out_dir: Path, changes: list[str]) -> dict[str, Any]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    images = copy_brief_images(brief, out_dir / "images")
    files = _current_html_files(brief, out_dir)
    if "index.html" not in files:
        raise RuntimeError("The first website files are missing, so the revision cannot start.")
    prompt = build_revision_prompt(brief, changes, images, files)
    (out_dir / "revision-prompt.json").write_text(
        json.dumps({"system": SYSTEM_PROMPT, "user": prompt}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return {"images": images, "prompt": prompt, "files": sorted(files)}


def prepare_html_dir(brief: dict, out_dir: Path, direction: dict | None = None) -> dict[str, Any]:
    out_dir = Path(out_dir)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    images = copy_brief_images(brief, out_dir / "images")
    prompt = build_user_prompt(brief, direction, images)
    (out_dir / "prompt.json").write_text(
        json.dumps({"system": SYSTEM_PROMPT, "user": prompt}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return {"images": images, "prompt": prompt}


def start_html_response(prompt: str) -> str:
    from backend.main.config import OPENAI_MODEL

    client = _openai_client()
    response = client.responses.create(
        model=OPENAI_MODEL,
        instructions=SYSTEM_PROMPT,
        input=prompt,
        background=True,
    )
    response_id = str(getattr(response, "id", "") or "")
    if not response_id:
        raise RuntimeError("GPT HTML request did not return a response id.")
    return response_id


def retrieve_html_response(response_id: str) -> dict[str, Any]:
    client = _openai_client()
    response = client.responses.retrieve(response_id)
    usage = {}
    raw_usage = getattr(response, "usage", None)
    if raw_usage is not None and hasattr(raw_usage, "model_dump"):
        usage = raw_usage.model_dump()
    error = getattr(response, "error", None)
    error_text = ""
    if error is not None:
        error_text = str(getattr(error, "message", None) or error)
    return {
        "id": str(getattr(response, "id", "") or response_id),
        "status": str(getattr(response, "status", "") or ""),
        "text": str(getattr(response, "output_text", "") or ""),
        "usage": usage,
        "error": error_text,
    }


def save_html_response(raw: str, usage: dict, out_dir: Path, brief: dict) -> dict[str, Any]:
    from backend.main.config import OPENAI_MODEL

    out_dir = Path(out_dir)
    (out_dir / "raw-response.txt").write_text(raw, encoding="utf-8")
    (out_dir / "usage.json").write_text(
        json.dumps({"model": OPENAI_MODEL, "usage": usage}, indent=2),
        encoding="utf-8",
    )
    files = parse_html_files(raw)
    missing = [name for name in required_files(brief) if name not in files]
    for name, html in files.items():
        (out_dir / name).write_text(html, encoding="utf-8")
    if missing:
        raise RuntimeError("GPT HTML response is missing: " + ", ".join(missing))
    return {"files": sorted(files), "usage": usage}


def generate_html_site(brief: dict, out_dir: Path, direction: dict | None = None) -> dict[str, Any]:
    prepared = prepare_html_dir(brief, out_dir, direction)
    response_id = start_html_response(prepared["prompt"])
    while True:
        result = retrieve_html_response(response_id)
        status = result["status"]
        if status in {"queued", "in_progress"}:
            import time
            time.sleep(30)
            continue
        if status != "completed":
            raise RuntimeError(result["error"] or f"GPT HTML request {status or 'failed'}.")
        saved = save_html_response(result["text"], result["usage"], out_dir, brief)
        saved["images"] = prepared["images"]
        return saved
