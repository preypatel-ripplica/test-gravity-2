"""Read a website, a public listing, or a spoken note and return only facts that are in that source."""

from __future__ import annotations

import asyncio
import html
import ipaddress
import json
import os
import re
import socket
from html.parser import HTMLParser
from typing import Any, Optional
from urllib.parse import parse_qs, urljoin, urlparse

import httpx


def _log(level: str, message: str, **fields) -> None:
    extra = " ".join(f"{key}={value}" for key, value in fields.items())
    print(f"WEBSITE FACTS {level} {message} {extra}".rstrip(), flush=True)


class logger:
    @staticmethod
    def info(message: str, **fields) -> None:
        _log("INFO", message, **fields)

    @staticmethod
    def warning(message: str, **fields) -> None:
        _log("WARNING", message, **fields)

_MAX_PAGES = 2
_MAX_HTML = 400_000
_MAX_TEXT = 12_000
_MAX_FACTS = 12
_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
_SKIP_HOSTS = {
    "duckduckgo.com",
    "www.duckduckgo.com",
    "google.com",
    "www.google.com",
    "facebook.com",
    "www.facebook.com",
    "instagram.com",
    "www.instagram.com",
    "youtube.com",
    "www.youtube.com",
}
_JSONLD_LABELS = {
    "name": "Name",
    "telephone": "Phone",
    "email": "Email",
    "description": "About",
    "medicalSpecialty": "Specialty",
    "jobTitle": "Role",
    "openingHours": "Hours",
    "servesCuisine": "Cuisine",
}
_NAV = {"home", "about", "contact", "menu", "services", "blog", "login", "read more"}



class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.links: list[str] = []
        self.jsonld: list[str] = []
        self.metas: list[dict[str, str]] = []
        self.images: list[dict[str, str]] = []
        self.h1 = ""
        self._skip = 0
        self._json = False
        self._json_buf: list[str] = []
        self._title = False
        self._title_buf: list[str] = []
        self._h1 = False
        self._h1_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        ad = {key: value or "" for key, value in attrs}
        if tag == "script" and "ld+json" in ad.get("type", ""):
            self._json = True
            self._json_buf = []
            return
        if tag in {"script", "style", "noscript"}:
            self._skip += 1
        if tag == "title":
            self._title = True
        if tag == "h1" and not self.h1:
            self._h1 = True
        if tag == "a" and ad.get("href"):
            self.links.append(ad["href"])
        if tag == "meta":
            self.metas.append(ad)
        if tag == "img" and (ad.get("src") or ad.get("data-src")):
            self.images.append({
                "src": ad.get("src") or ad.get("data-src") or "",
                "alt": ad.get("alt") or "",
            })

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._json:
            self.jsonld.append("".join(self._json_buf))
            self._json = False
            return
        if tag in {"script", "style", "noscript"} and self._skip:
            self._skip -= 1
        if tag == "title":
            self._title = False
        if tag == "h1":
            self._h1 = False
            if not self.h1:
                self.h1 = " ".join("".join(self._h1_buf).split())

    def handle_data(self, data: str) -> None:
        if self._json:
            self._json_buf.append(data)
            return
        if self._title:
            self._title_buf.append(data)
        if self._h1:
            self._h1_buf.append(data)
        if self._skip:
            return
        text = " ".join(data.split())
        if text:
            self.parts.append(text)

    @property
    def title(self) -> str:
        return " ".join("".join(self._title_buf).split())

    @property
    def text(self) -> str:
        return " ".join(self.parts)


def _public_host(host: str) -> bool:
    host = host.strip().strip(".").lower()
    if not host or host in {"localhost"} or host.endswith(".local") or host.endswith(".internal"):
        return False
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    if not infos:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            return False
    return True


def _http_url(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        raise ValueError("Add a website link.")
    if not re.match(r"^https?://", text, re.I):
        text = "https://" + text
    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("That link can't be read.")
    if not _public_host(parsed.hostname):
        raise ValueError("That link can't be read.")
    return text


def _challenge_page(html: str) -> bool:
    text = (html or "").casefold()
    return "checking your browser" in text or "just a moment" in text and "challenge" in text


def _browser_html(url: str) -> str:
    """Open a page that blocks a plain download, then return the rendered HTML."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = playwright.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(5000)
        html = page.content()
        browser.close()
    return html[:_MAX_HTML]


async def _get(client: httpx.AsyncClient, url: str) -> str:
    current = url
    for _ in range(4):
        parsed = urlparse(current)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or not _public_host(parsed.hostname):
            raise ValueError("That link can't be read.")
        response = await client.get(current)
        if response.is_redirect:
            location = response.headers.get("location") or ""
            current = urljoin(current, location)
            continue
        html = response.text or ""
        if response.status_code >= 400 or _challenge_page(html):
            html = await asyncio.to_thread(_browser_html, current)
            if _challenge_page(html):
                raise ValueError("That link can't be read.")
            return html[:_MAX_HTML]
        response.raise_for_status()
        return html[:_MAX_HTML]
    raise ValueError("That link can't be read.")


def _meta(page: _Page, names: set[str]) -> str:
    for item in page.metas:
        key = (item.get("name") or item.get("property") or "").lower()
        if key in names:
            return " ".join(item.get("content", "").split())
    return ""


def _add(facts: list[dict[str, str]], label: str, value: str) -> None:
    label = " ".join(label.split())[:40]
    value = html.unescape(re.sub(r"<[^>]+>", " ", value or ""))
    value = " ".join(value.split())[:400]
    if len(label) < 2 or len(value) < 2:
        return
    if value.casefold() in _NAV or value.casefold() in {"@type, name", "@type", "name"}:
        return
    key = label.casefold()
    existing = {row["label"].casefold(): row["value"].casefold() for row in facts}
    if key in existing:
        return
    if any(row["value"].casefold() == value.casefold() for row in facts):
        return
    facts.append({"label": label, "value": value})


def _walk_jsonld(node: Any, facts: list[dict[str, str]]) -> None:
    if isinstance(node, list):
        for item in node:
            _walk_jsonld(item, facts)
        return
    if not isinstance(node, dict):
        return
    if "@graph" in node:
        _walk_jsonld(node["@graph"], facts)
    for key, label in _JSONLD_LABELS.items():
        raw = node.get(key)
        if isinstance(raw, str):
            _add(facts, label, raw)
        elif isinstance(raw, list):
            texts = [item.strip() for item in raw if isinstance(item, str) and item.strip()]
            if texts:
                _add(facts, label, ", ".join(texts[:8]))
    address = node.get("address")
    if isinstance(address, dict):
        parts = [
            address.get(key)
            for key in ("streetAddress", "addressLocality", "addressRegion", "postalCode")
        ]
        text = ", ".join(part.strip() for part in parts if isinstance(part, str) and part.strip())
        _add(facts, "Address", text)
    elif isinstance(address, str):
        _add(facts, "Address", address)
    area = node.get("areaServed")
    if isinstance(area, str):
        _add(facts, "Area", area)
    elif isinstance(area, dict) and isinstance(area.get("name"), str):
        _add(facts, "Area", area["name"])
    services: list[str] = []
    for item in node.get("availableService") or []:
        if isinstance(item, dict) and isinstance(item.get("name"), str):
            services.append(item["name"].strip())
        elif isinstance(item, str):
            services.append(item.strip())
    if services:
        _add(facts, "Services", ", ".join(services[:8]))


def facts_from_html(html: str, page_url: str = "") -> tuple[list[dict[str, str]], str, list[str]]:
    page = _Page()
    try:
        page.feed(html)
    except Exception:
        page = _Page()
    facts: list[dict[str, str]] = []
    for blob in page.jsonld:
        try:
            _walk_jsonld(json.loads(blob), facts)
        except json.JSONDecodeError:
            continue
    for href in page.links:
        if href.lower().startswith("tel:"):
            _add(facts, "Phone", href[4:].split("?")[0])
        elif href.lower().startswith("mailto:"):
            _add(facts, "Email", href[7:].split("?")[0])
    title = re.split(r"\s+[|–—-]\s+", page.title, maxsplit=1)[0].strip()
    if title and len(title) <= 80:
        _add(facts, "Name", title)
    if page.h1 and len(page.h1) <= 80:
        _add(facts, "Name", page.h1)
    about = _meta(page, {"description", "og:description"})
    if about:
        _add(facts, "About", about[:280])
    phones = re.findall(r"(?:\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}", page.text)
    for phone in phones[:2]:
        _add(facts, "Phone", phone)
    emails = re.findall(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", page.text, re.I)
    for email in emails[:2]:
        _add(facts, "Email", email)
    same_host: list[str] = []
    host = urlparse(page_url).netloc
    if host:
        for href in page.links:
            if not any(hint in href.lower() for hint in ("contact", "about")):
                continue
            absolute = urljoin(page_url, href)
            parsed = urlparse(absolute)
            if parsed.netloc == host and parsed.scheme in {"http", "https"} and absolute not in same_host:
                same_host.append(absolute)
            if len(same_host) == 1:
                break
    return facts[:_MAX_FACTS], page.text[:_MAX_TEXT], same_host


_SKIP_IMAGE = (
    "sprite", "pixel", "tracking", "1x1", "blank.", "spacer", "icon-", "favicon", ".ico",
    "menu", "hamburger", "arrow", "chevron", "close-btn", "search",
    "hero-combined", "banner-", "/banner", "placeholder",
)


def images_from_html(html: str, page_url: str = "") -> list[dict[str, str]]:
    page = _Page()
    try:
        page.feed(html)
    except Exception:
        return []
    found: list[dict[str, str]] = []
    seen = set()
    og = ""
    for item in page.metas:
        key = (item.get("property") or item.get("name") or "").lower()
        if key in {"og:image", "twitter:image"} and item.get("content"):
            og = item.get("content") or ""
            break
    rows = ([{"src": og, "alt": "photo"}] if og else []) + page.images
    for item in rows:
        src = urljoin(page_url, item.get("src") or "")
        parsed = urlparse(src)
        if parsed.scheme not in {"http", "https"}:
            continue
        lowered = src.casefold()
        if any(skip in lowered for skip in _SKIP_IMAGE):
            continue
        if src in seen:
            continue
        seen.add(src)
        alt = _clean_image_alt(item.get("alt") or "")
        kind = "logo" if "logo" in f"{alt} {lowered}" else "photo"
        found.append({"url": src, "filename": parsed.path.rsplit("/", 1)[-1] or kind, "kind": kind, "alt": alt})
        if len(found) >= 12:
            break
    return found


def _clean_image_alt(value: str) -> str:
    return " ".join((value or "").split())[:80]


def _grounded(value: str, source: str) -> bool:
    folded_source = re.sub(r"\s+", " ", source).casefold()
    folded_value = re.sub(r"\s+", " ", value).casefold()
    if folded_value and folded_value in folded_source:
        return True
    digits = re.sub(r"\D", "", value)
    if len(digits) >= 8 and digits in re.sub(r"\D", "", source):
        return True
    words = re.findall(r"[a-z0-9]{3,}", folded_value)
    if not words:
        return False
    hits = sum(1 for word in words if word in folded_source)
    return hits / len(words) >= 0.8


_FACT_INSTRUCTIONS = (
    "Read the text and pull out facts a website builder should confirm with this person. "
    "Return JSON only: {\"facts\":[{\"label\":\"Occupation\",\"value\":\"software engineer\"}]}. "
    "Use a short plain label. Good labels include Name, Phone, Email, Occupation, Workplace, "
    "City, Address, What you do, Services, Hours. "
    "Include a fact only when the text states it. People mention different things, so do not force a fixed list. "
    "The name is only the person's name. Stop before words like and, my, or I. "
    "If they say their occupation, job, or where they work, give each its own fact. "
    "When a phone number is spoken as words, write the digits. "
    "Copy names and places as they are written. Do not correct spelling and do not guess. "
    "Skip menus and legal boilerplate. At most 12 facts."
)


def _spoken_digits(text: str) -> str:
    return re.sub(r"\D", "", _replace_number_words(_strip_echo_digits(text)))


def _accepted_fact(label: str, value: str, source: str) -> bool:
    if _grounded(value, source):
        return True
    if label.casefold() in {"phone", "mobile"}:
        digits = re.sub(r"\D", "", value)
        spoken = _spoken_digits(source)
        return 8 <= len(digits) <= 13 and digits in spoken
    return False


def _gemini_json(source_text: str) -> str:
    """Same fact prompt as the website form. Vertex Gemini reads the source."""
    from backend.bot.gemini_vertex import generate_json

    return generate_json(
        _FACT_INSTRUCTIONS,
        prompt=f"TEXT:\n{source_text[:_MAX_TEXT]}",
    )


async def _facts_from_model(source_text: str) -> list[dict[str, str]]:
    if len(source_text.strip()) < 12:
        return []
    try:
        raw = await asyncio.wait_for(asyncio.to_thread(_gemini_json, source_text), timeout=25)
        data = json.loads(raw)
    except Exception as exc:
        logger.warning("website facts model failed", error=type(exc).__name__)
        return []
    found: list[dict[str, str]] = []
    rows = data.get("facts") if isinstance(data, dict) else data
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        label = str(row.get("label") or "").strip()
        value = str(row.get("value") or "").strip()
        if label.casefold() == "name":
            value = re.sub(r"\s+\b(and|my|i|i'm|im)\b.*$", "", value, flags=re.I).strip(" .,")
            value = _tidy_name(value)
        if _accepted_fact(label, value, source_text):
            _add(found, label, value)
    return found


def _merge(base: list[dict[str, str]], extra: list[dict[str, str]]) -> list[dict[str, str]]:
    merged = list(base)
    for row in extra:
        _add(merged, row["label"], row["value"])
    return merged[:_MAX_FACTS]


def _unwrap_ddg(href: str) -> str:
    parsed = urlparse(href)
    if "duckduckgo.com" in (parsed.netloc or "") and parsed.path.startswith("/l/"):
        target = parse_qs(parsed.query).get("uddg", [""])[0]
        return target or href
    return href


_DIRECTORY_HOSTS = {
    "magicpin.in",
    "practo.com",
    "apollo247.com",
    "apollocradle.com",
    "healthfinder.in",
    "justdial.com",
    "lybrate.com",
    "facebook.com",
    "instagram.com",
}


def listing_candidates(urls: list[str]) -> list[dict[str, str]]:
    found = []
    seen = set()
    for url in urls:
        host = (urlparse(url).hostname or "").lower().removeprefix("www.")
        if not host or host in seen:
            continue
        seen.add(host)
        found.append({"url": url, "host": host})
    return found


_LISTING_CITIES = (
    "mumbai", "delhi", "chennai", "bengaluru", "bangalore", "hyderabad",
    "pune", "kolkata", "jaipur", "ahmedabad",
)
_LISTING_DETAILS = (
    "ortho", "orthopaedic", "orthopedic", "knee", "hip", "skin", "derma",
    "dental", "dentist", "clinic", "hospital", "centre", "center", "surgeon",
) + _LISTING_CITIES


def underspecified_listing(query: str) -> bool:
    folded = " ".join((query or "").casefold().split())
    tokens = re.findall(r"[a-z]+", folded)
    titles = {"dr", "doctor", "mr", "mrs", "ms", "prof"}
    name_tokens = [token for token in tokens if token not in titles]
    return 1 <= len(name_tokens) <= 3 and not any(detail in folded for detail in _LISTING_DETAILS)


def listing_ambiguous(snippets: str, candidates: list[dict[str, str]]) -> bool:
    text = (snippets or "").casefold()
    hosts = [item.get("host") or "" for item in candidates if item.get("host")]
    cities = [city for city in _LISTING_CITIES if city in text]
    if re.search(r"\bmultiple\b", text) and (len(hosts) > 1 or len(set(cities)) > 1):
        return True
    official = [host for host in hosts if host not in _DIRECTORY_HOSTS]
    return len(set(official)) > 1 and len(set(cities)) > 1


def search_blocked(html: str) -> bool:
    folded = (html or "").casefold()
    return (
        "bots use duckduckgo" in folded
        or "complete the following challenge" in folded
        or "confirm this search was made by a human" in folded
    )


def _citation_urls(response) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()
    for item in getattr(response, "output", []) or []:
        for part in getattr(item, "content", []) or []:
            for ann in getattr(part, "annotations", None) or []:
                url = getattr(ann, "url", None) or getattr(ann, "href", None)
                if url and url not in seen:
                    seen.add(url)
                    urls.append(url)
        action = getattr(item, "action", None)
        sources = getattr(action, "sources", None) or []
        for src in sources:
            url = getattr(src, "url", None) if not isinstance(src, dict) else src.get("url")
            if url and url not in seen:
                seen.add(url)
                urls.append(url)
    return urls


def openai_search(query: str, limit: int = 8) -> tuple[str, list[str]]:
    """Find public pages for a business name when HTML search is blocked."""
    from pathlib import Path

    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)
    api_key = (os.getenv("OPENAI_API_KEY") or "").strip()
    if not api_key or len((query or "").strip()) < 2:
        return "", []
    from openai import OpenAI

    client = OpenAI(api_key=api_key, timeout=60)
    response = client.responses.create(
        model=os.getenv("WEBSITE_BRIEF_SEARCH_MODEL") or "gpt-5.6-luna",
        tools=[{"type": "web_search", "user_location": {"type": "approximate", "country": "IN"}}],
        tool_choice={"type": "web_search"},
        input=(
            "Find the public website and Google Business listing for this business. "
            "Prefer the official site and pages that show name, city, phone, address, and services. "
            f"Business: {query}"
        ),
    )
    text = str(getattr(response, "output_text", "") or "").strip()
    urls = []
    for url in _citation_urls(response):
        host = (urlparse(url).hostname or "").lower()
        if not host or host in _SKIP_HOSTS or host.endswith(".wikipedia.org"):
            continue
        clean = url.split("?utm_source=openai")[0]
        if clean not in urls:
            urls.append(clean)
        if len(urls) >= limit:
            break
    return text[:_MAX_TEXT], urls


def public_search(query: str, limit: int = 8) -> tuple[str, list[str], bool]:
    """Return snippets, urls, and whether the HTML search itself was blocked."""
    blocked = False
    snippets, urls = "", []
    try:
        response = httpx.post(
            "https://html.duckduckgo.com/html/",
            data={"q": query},
            timeout=12,
            headers={"User-Agent": _UA},
        )
        blocked = search_blocked(response.text)
        if not blocked:
            snippets, urls = _search_hits(response.text, limit=limit)
    except Exception as exc:
        logger.info("html search failed", error=str(exc)[:300])
        blocked = True
    if urls:
        return snippets, urls, False
    try:
        snippets, urls = openai_search(query, limit=limit)
    except Exception as exc:
        logger.info("web search failed", error=str(exc)[:300])
    return snippets, urls, blocked and not urls


def _search_hits(html: str, limit: int = _MAX_PAGES) -> tuple[str, list[str]]:
    page = _Page()
    try:
        page.feed(html)
    except Exception:
        return "", []
    snippets = page.text[:_MAX_TEXT]
    urls: list[str] = []
    for href in page.links:
        absolute = _unwrap_ddg(urljoin("https://duckduckgo.com", href))
        parsed = urlparse(absolute)
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in {"http", "https"} or not host or host in _SKIP_HOSTS:
            continue
        if host == "wikipedia.org" or host.endswith(".wikipedia.org") or host.endswith(".wikipedia.com"):
            continue
        if absolute not in urls:
            urls.append(absolute)
        if len(urls) == limit:
            break
    return snippets, urls


async def _read_site(client: httpx.AsyncClient, url: str) -> tuple[list[dict[str, str]], str, list[dict[str, str]]]:
    html = await _get(client, url)
    facts, text, more = facts_from_html(html, url)
    images = images_from_html(html, url)
    chunks = [text]
    for extra in more[:1]:
        try:
            extra_html = await _get(client, extra)
        except Exception:
            continue
        extra_facts, extra_text, _ = facts_from_html(extra_html, extra)
        facts = _merge(facts, extra_facts)
        chunks.append(extra_text)
        images.extend(images_from_html(extra_html, extra))
    unique = []
    seen = set()
    for item in images:
        if item["url"] in seen:
            continue
        seen.add(item["url"])
        unique.append(item)
    return facts, "\n".join(chunks)[:_MAX_TEXT], unique[:8]


_DIGIT_WORDS = {
    "zero": "0",
    "oh": "0",
    "nought": "0",
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
}
_NUMBER_WORD = (
    r"(?:(?:double|triple)\s+)?"
    r"(?:zero|oh|nought|one|two|three|four|five|six|seven|eight|nine)"
)
_VOICE_CUES = (
    ("my name is", "Name"),
    ("my mobile number is", "Phone"),
    ("mobile number is", "Phone"),
    ("my mobile is", "Phone"),
    ("my phone number is", "Phone"),
    ("my phone is", "Phone"),
    ("my number is", "Phone"),
    ("my email is", "Email"),
    ("i am a", "What you do"),
    ("i'm a", "What you do"),
    ("we are a", "What you do"),
    ("we're a", "What you do"),
    ("located in", "City"),
    ("based in", "City"),
    ("clinic in", "City"),
)


def _strip_echo_digits(text: str) -> str:
    """Drop a digit the listener wrote twice, as in 'double eight 8'."""
    tokens = text.split()
    kept: list[str] = []
    index = 0
    while index < len(tokens):
        raw = tokens[index]
        word = raw.lower().strip(".,")
        if word in {"double", "triple"} and index + 1 < len(tokens):
            nxt = tokens[index + 1].lower().strip(".,")
            digit = _DIGIT_WORDS.get(nxt) or (nxt if len(nxt) == 1 and nxt.isdigit() else "")
            if digit:
                kept.extend((raw, tokens[index + 1]))
                index += 2
                repeat = 3 if word == "triple" else 2
                if index < len(tokens) and tokens[index].strip(".,") in {digit, digit * repeat}:
                    index += 1
                continue
        if word in _DIGIT_WORDS:
            kept.append(raw)
            index += 1
            if index < len(tokens) and tokens[index].strip(".,") == _DIGIT_WORDS[word]:
                index += 1
            continue
        kept.append(raw)
        index += 1
    return " ".join(kept)


def _tidy_name(value: str) -> str:
    small = {"dr": "Dr", "mr": "Mr", "mrs": "Mrs", "ms": "Ms", "prof": "Prof"}

    def one(part: str) -> str:
        bare = part.strip(".,")
        if bare.lower() in small:
            return small[bare.lower()]
        if bare[:1].islower():
            return bare[:1].upper() + bare[1:]
        return bare

    return " ".join(one(part) for part in value.split())


def _replace_number_words(text: str) -> str:
    def repl(match: re.Match[str]) -> str:
        digits: list[str] = []
        for part in re.finditer(
            r"(double|triple)?\s*(zero|oh|nought|one|two|three|four|five|six|seven|eight|nine)",
            match.group(0),
            re.I,
        ):
            kind = (part.group(1) or "").lower()
            digit = _DIGIT_WORDS[part.group(2).lower()]
            digits.append(digit * (3 if kind == "triple" else 2 if kind == "double" else 1))
        return "".join(digits)

    return re.sub(rf"\b(?:{_NUMBER_WORD})(?:\s+{_NUMBER_WORD})*\b", repl, text, flags=re.I)


def _phone_from_speech(value: str) -> str:
    digits = re.sub(r"\D", "", _replace_number_words(_strip_echo_digits(value)))
    if 8 <= len(digits) <= 13:
        return digits
    return " ".join(value.split())[:80]


def _voice_facts(text: str) -> list[dict[str, str]]:
    spoken = " ".join(text.split())
    folded = spoken.casefold()
    hits: list[tuple[int, int, str]] = []
    for phrase, label in _VOICE_CUES:
        start = 0
        while True:
            at = folded.find(phrase, start)
            if at < 0:
                break
            hits.append((at, at + len(phrase), label))
            start = at + len(phrase)
    hits.sort(key=lambda item: (item[0], item[0] - item[1]))
    kept: list[tuple[int, int, str]] = []
    covered_until = -1
    for start, end, label in hits:
        if start < covered_until:
            continue
        kept.append((start, end, label))
        covered_until = end
    facts: list[dict[str, str]] = []
    if kept and kept[0][0] > 0:
        prefix = spoken[: kept[0][0]].strip(" .,")
        if re.match(r"^(?:dr|doctor|mr|mrs|ms|prof)\.?\s+\S+", prefix, re.I):
            _add(facts, "Name", _tidy_name(prefix))
    for index, (start, end, label) in enumerate(kept):
        stop = kept[index + 1][0] if index + 1 < len(kept) else len(spoken)
        chunk = spoken[end:stop]
        if label != "Phone":
            chunk = re.split(r"[.!?]", chunk)[0]
        value = chunk.strip(" .,")
        if label == "Name":
            value = _tidy_name(value)
        if label == "Phone":
            value = _phone_from_speech(value)
        if value:
            _add(facts, label, value)
    for phone in re.findall(
        r"(?:\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}",
        _replace_number_words(_strip_echo_digits(spoken)),
    ):
        _add(facts, "Phone", re.sub(r"\D", "", phone) or phone)
    for email in re.findall(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", spoken, re.I):
        _add(facts, "Email", email)
    return facts


def _keep_model_fact(row: dict[str, str], source: str, voice: bool) -> bool:
    value = row["value"]
    if voice and len(value) > 70 and len(value) >= int(len(source) * 0.55):
        return False
    if voice and row["label"].casefold() == "name" and re.search(r"\b(mobile|phone)\b", value, re.I):
        return False
    return True


async def extract_facts(payload: dict) -> dict:
    source = str(payload.get("source") or "").strip()
    if source not in {"website", "google", "voice"}:
        raise ValueError("Choose how we should learn about you.")
    note = ""
    heuristic: list[dict[str, str]] = []
    source_text = ""
    candidates: list[dict[str, str]] = []
    images: list[dict[str, str]] = []
    ambiguous = False
    timeout = httpx.Timeout(8.0, connect=5.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False, headers={"User-Agent": _UA}) as client:
        if source == "website":
            url = _http_url(str(payload.get("website") or ""))
            try:
                heuristic, source_text, images = await _read_site(client, url)
            except Exception as exc:
                logger.info("website facts fetch failed", error=str(exc)[:300])
                note = "We couldn't open that website. Add the facts we should use."
        elif source == "google":
            listing = " ".join(str(payload.get("listing") or "").split())
            if len(listing) < 2:
                raise ValueError("Add the name people see on Google.")
            if listing.startswith("http://") or listing.startswith("https://"):
                try:
                    heuristic, source_text, images = await _read_site(client, _http_url(listing))
                except Exception as exc:
                    logger.info("listing link fetch failed", error=str(exc)[:300])
                    note = "We couldn't open that page. Add the facts we should use."
            else:
                try:
                    snippets, urls, blocked = await asyncio.to_thread(public_search, listing, 6)
                    source_text = snippets
                    candidates = listing_candidates(urls)
                    ambiguous = underspecified_listing(listing) or listing_ambiguous(snippets, candidates)
                    if ambiguous:
                        note = "Need a city, specialty, or clinic to know which business this is."
                    else:
                        primary = ""
                        for item in candidates:
                            host = item.get("host") or ""
                            if host and host not in _DIRECTORY_HOSTS:
                                primary = host
                                break
                        if not primary and candidates:
                            primary = candidates[0].get("host") or ""
                        read_pages = 0
                        for url in urls:
                            host = (urlparse(url).hostname or "").lower().removeprefix("www.")
                            if primary and host != primary:
                                continue
                            if not _public_host(urlparse(url).hostname or ""):
                                continue
                            try:
                                page_facts, page_text, page_images = await _read_site(client, url)
                            except Exception:
                                continue
                            images.extend(page_images)
                            heuristic = _merge(heuristic, page_facts)
                            source_text = f"{source_text}\n{page_text}"[:_MAX_TEXT]
                            read_pages += 1
                            if read_pages >= _MAX_PAGES:
                                break
                    if blocked and not urls:
                        note = "The public search was blocked, so the listing could not be read."
                    elif not urls and not snippets:
                        note = "No public listing pages were found for that name."
                except Exception as exc:
                    logger.info("listing lookup failed", error=str(exc)[:300])
                    note = "We couldn't look up that name. Add the facts we should use."
        else:
            source_text = " ".join(str(payload.get("transcript") or "").split())[:_MAX_TEXT]
            if len(source_text) < 8:
                raise ValueError("Tell us a little more first.")
            heuristic = _voice_facts(source_text)

    modeled = [] if ambiguous else await _facts_from_model(source_text)
    modeled = [row for row in modeled if _keep_model_fact(row, source_text, source == "voice")]
    # For a spoken note the model reads the whole thing. Page facts stay first, and the model only adds what is missing.
    facts = [] if ambiguous else (_merge(modeled, heuristic) if source == "voice" else _merge(heuristic, modeled))
    if not facts and not note:
        note = "We couldn't find clear facts there. Add what we should use."
    body = {"facts": facts, "note": note, "candidates": candidates, "ambiguous": ambiguous, "images": images[:8]}
    if payload.get("include_page"):
        body["text"] = source_text
    return body
