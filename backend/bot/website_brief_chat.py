"""Talk to the website agent in the terminal. No WhatsApp is sent.

PYTHONPATH=. .venv/bin/python -m backend.bot.website_brief_chat
"""

from __future__ import annotations

import mimetypes
import shutil
import threading
import time
from pathlib import Path

from dotenv import load_dotenv

from backend.bot import website_brief
from backend.website_build.local_preview import start_local_preview, stop_local_previews
from backend.website_build.paths import preview_dir

load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)

HELP = """
Local website-flow tester. No WhatsApp is sent. Nothing is written to the live database.

Commands:
  help                 Show this help
  status               Show the current step and preview URL
  file /path/logo.png  Attach a local logo or photo
  preview              Open or reprint the local preview URL
  quit                 Stop
""".strip()


class MemoryLeads:
    """One in-memory lead. The terminal chat does not write the live database."""

    def __init__(self, doc: dict):
        self.doc = doc
        self.lock = threading.Lock()

    def find_one(self, query: dict):
        with self.lock:
            if query.get("id") and query.get("id") != self.doc.get("id"):
                return None
            return self.doc

    def update_one(self, query: dict, update: dict):
        with self.lock:
            if query.get("id") and query.get("id") != self.doc.get("id"):
                return
            for key, value in (update.get("$set") or {}).items():
                parts = key.split(".")
                target = self.doc
                for part in parts[:-1]:
                    target = target.setdefault(part, {})
                target[parts[-1]] = value
            pushed = update.get("$push") or {}
            for key, value in pushed.items():
                parts = key.split(".")
                target = self.doc
                for part in parts[:-1]:
                    target = target.setdefault(part, {})
                bucket = target.setdefault(parts[-1], [])
                if isinstance(value, dict) and "$each" in value:
                    bucket.extend(value.get("$each") or [])
                    slice_at = value.get("$slice")
                    if isinstance(slice_at, int):
                        target[parts[-1]] = bucket[slice_at:]
                else:
                    bucket.append(value)


def _fresh_lead() -> dict:
    opening = (
        "Hi. This is Plug. We've started building your website, and we need a few more details to complete it. "
        "Please send the current website, the Google Business name, or a short description of the business."
    )
    return {
        "id": "wlead:localchat",
        "last_step": "paid",
        "contact": {
            "name": "Local Tester",
            "phone": "0000000000",
            "country_code": "+91",
            "email": "local-tester@example.com",
        },
        "about": {},
        "extracted": [],
        "confirmed": [],
        "resources": [],
        "design": {},
        "whatsapp": {
            "stage": "source",
            "history": [{"role": "assistant", "content": opening}],
        },
    }


def attach_local_file(lead: dict, raw_path: str) -> str:
    path = Path(raw_path).expanduser()
    if not path.is_file():
        return f"File not found: {path}"
    uploads = preview_dir(lead["id"]) / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    safe = "".join(char if char.isalnum() or char in {".", "-", "_"} else "-" for char in path.name) or "upload"
    dest = uploads / safe
    shutil.copy2(path, dest)
    mime = mimetypes.guess_type(dest.name)[0] or "application/octet-stream"
    kind = "clip" if mime.startswith("video/") else "logo" if "logo" in safe.lower() else "photo"
    resource = {
        "url": "",
        "local_path": str(dest),
        "filename": safe,
        "content_type": mime,
        "kind": kind,
    }
    lead.setdefault("resources", []).append(resource)
    lead["whatsapp"] = lead.get("whatsapp") or {}
    lead["whatsapp"]["resources_done"] = True
    return f"Attached {safe} as {kind}."


def _print_status(lead: dict) -> None:
    build = lead.get("build") or {}
    print(f"Step: {website_brief.next_need(lead)}")
    print(f"Build: {build.get('status') or 'not_started'}")
    if build.get("preview_url"):
        print(f"Preview: {build.get('preview_url')}")
    files = lead.get("resources") or []
    if files:
        print("Files: " + ", ".join(str(item.get("filename") or "") for item in files))


def _maybe_serve_preview(lead: dict) -> None:
    build = lead.get("build") or {}
    if build.get("status") != "preview_ready":
        return
    published = str(build.get("preview_url") or "")
    if published.startswith("https://") and ".pages.dev" in published:
        print(f"\nPreview: {published}")
        if build.get("repo_url"):
            print(f"Repo: {build.get('repo_url')}")
        print("No WhatsApp was sent.")
        return
    local = start_local_preview(lead["id"])
    build["preview_url"] = local
    lead["build"] = build
    print(f"\nLocal preview: {local}")
    print("No WhatsApp was sent.")


def _watch_build(store: MemoryLeads, stop: threading.Event) -> None:
    seen = ""
    last_poll = 0.0
    while not stop.wait(0.4):
        now = time.time()
        if now - last_poll >= 30:
            last_poll = now
            try:
                from backend.website_build.jobs import poll_builds

                poll_builds(website_brief._notify_build_result, lead_id=store.doc["id"])
            except Exception as exc:
                print(f"\nBuild check failed: {type(exc).__name__}: {exc}")
        with store.lock:
            build = store.doc.get("build") or {}
            notice = str(build.get("pending_notice") or "").strip()
            wants_human = bool((store.doc.get("whatsapp") or {}).get("wants_human"))
            ready = build.get("status") == "preview_ready"
        if not notice or notice == seen:
            continue
        seen = notice
        with store.lock:
            current = store.doc.setdefault("build", {})
            if str(current.get("pending_notice") or "").strip() == notice:
                current["pending_notice"] = ""
        print(f"\nAgent: {notice}")
        if ready:
            _maybe_serve_preview(store.doc)
        if wants_human:
            print("This chat is paused. A Plug team member will contact you soon.")
        print("\nYou: ", end="", flush=True)


def main() -> None:
    store = MemoryLeads(_fresh_lead())
    website_brief._leads = lambda: store
    print(HELP)
    print()
    print(store.doc["whatsapp"]["history"][0]["content"])
    print("\nType a customer message. Type help for commands.\n")
    stop = threading.Event()
    watcher = threading.Thread(target=_watch_build, args=(store, stop), daemon=True)
    watcher.start()
    try:
        while True:
            try:
                text = input("You: ").strip()
            except EOFError:
                print()
                return
            if not text:
                continue
            lowered = text.casefold()
            if lowered in {"quit", "exit"}:
                return
            if lowered == "help":
                print(HELP)
                continue
            if lowered == "status":
                _print_status(store.doc)
                continue
            if lowered == "preview":
                _maybe_serve_preview(store.doc)
                if (store.doc.get("build") or {}).get("status") != "preview_ready":
                    print("Preview is not ready yet.")
                continue
            if (store.doc.get("whatsapp") or {}).get("wants_human"):
                print("This chat is paused. A Plug team member will contact you soon.")
                print("Type quit to stop.\n")
                continue
            history = store.doc.setdefault("whatsapp", {}).setdefault("history", [])
            if lowered.startswith("file "):
                attached = attach_local_file(store.doc, text[5:].strip())
                print(attached)
                if attached.startswith("File not found"):
                    continue
                text = attached
            history.append({"role": "user", "content": text})
            try:
                reply = website_brief._agent_turn(store.doc, text, "text", None)
            except Exception as exc:
                print(f"Agent failed: {type(exc).__name__}: {exc}")
                continue
            shown = website_brief._reply_text(reply)
            history.append({"role": "assistant", "content": shown})
            print(f"\nAgent: {shown}")
            if (store.doc.get("whatsapp") or {}).get("wants_human"):
                print("This chat is paused. A Plug team member will contact you soon.")
            _maybe_serve_preview(store.doc)
            print()
    finally:
        stop.set()
        stop_local_previews()


if __name__ == "__main__":
    main()
