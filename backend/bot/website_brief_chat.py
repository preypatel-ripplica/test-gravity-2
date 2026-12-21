"""Talk to the website brief agent in the terminal. No WhatsApp is sent.

python -m backend.bot.website_brief_chat
"""

from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv

from backend.bot import website_brief

load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)


class MemoryLeads:
    """One in-memory lead. The terminal chat does not write the live database."""

    def __init__(self, doc: dict):
        self.doc = doc

    def find_one(self, query: dict):
        if query.get("id") and query.get("id") != self.doc.get("id"):
            return None
        return self.doc

    def update_one(self, query: dict, update: dict):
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
    opening = website_brief._template_body({"contact": {"name": "Prey Patel"}})
    return {
        "id": "wlead:terminal",
        "last_step": "paid",
        "contact": {
            "name": "Prey Patel",
            "phone": "8238899373",
            "country_code": "+91",
            "email": "prey@example.com",
        },
        "about": {},
        "extracted": [],
        "confirmed": [],
        "resources": [],
        "design": {},
        "whatsapp": {
            "stage": "awaiting_reply",
            "history": [{"role": "assistant", "content": opening}],
        },
    }


def main() -> None:
    store = MemoryLeads(_fresh_lead())
    website_brief._leads = lambda: store
    print(store.doc["whatsapp"]["history"][0]["content"])
    print("\nType a customer message. Type quit to stop.\n")
    while True:
        try:
            text = input("You: ").strip()
        except EOFError:
            print()
            return
        if not text:
            continue
        if text.casefold() in {"quit", "exit"}:
            return
        history = store.doc.setdefault("whatsapp", {}).setdefault("history", [])
        history.append({"role": "user", "content": text})
        try:
            reply = website_brief._agent_turn(store.doc, text, "text", None)
        except Exception as exc:
            print(f"Agent failed: {type(exc).__name__}: {exc}")
            continue
        shown = website_brief._reply_text(reply)
        history.append({"role": "assistant", "content": shown})
        print(f"\nAgent: {shown}")
        if isinstance(reply, dict):
            titles = [str(button.get("title") or "") for button in (reply.get("buttons") or [])]
            if titles:
                print("Options: " + " | ".join(titles))
        print()


if __name__ == "__main__":
    main()
