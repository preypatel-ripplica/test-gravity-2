"""Gemini calls for the website brief, through the same Vertex client the form uses."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def workify_root() -> str:
    explicit = (os.getenv("WORKIFY_ROOT") or "").strip()
    if explicit and Path(explicit, "server/workflow/solve_captcha.py").is_file():
        return explicit
    checkout = Path("/Users/ripplica/NewRipplica/workify")
    if Path(checkout, "server/workflow/solve_captcha.py").is_file():
        return str(checkout)
    return ""


def chat_model() -> str:
    return (os.getenv("FACTS_MODEL") or os.getenv("WEBSITE_BRIEF_MODEL") or "gemini-3.5-flash-lite").strip()


def generate_json(system: str, history: list[dict] | None = None, prompt: str = "") -> str:
    """One JSON reply from Gemini. Raises when the model does not answer."""
    payload = {
        "system": system,
        "history": history or [],
        "prompt": prompt,
        "model": chat_model(),
    }
    last_error = "Gemini did not answer"
    for _attempt in range(3):
        try:
            text = _generate_once(payload)
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            print(f"WEBSITE BRIEF gemini failed: {last_error}", flush=True)
            continue
        if text.strip():
            return text
        last_error = "Gemini returned no text"
    raise RuntimeError(last_error)


def _generate_once(payload: dict) -> str:
    try:
        return _generate_in_process(payload)
    except Exception:
        return _generate_in_workify(payload)


def _generate_in_process(payload: dict) -> str:
    root = workify_root()
    if not root:
        raise RuntimeError("workify checkout is not available")
    if root not in sys.path:
        sys.path.insert(0, root)
    from dotenv import load_dotenv
    from google.genai import types
    from server.workflow.solve_captcha import get_genai_client

    load_dotenv(Path(root) / ".env", override=False)
    lines = []
    for turn in payload.get("history") or []:
        who = "Customer" if turn.get("role") == "user" else "You"
        lines.append(f"{who}: {turn.get('content') or ''}")
    contents = payload.get("system") or ""
    if lines:
        contents += "\n\nConversation:\n" + "\n".join(lines)
    if payload.get("prompt"):
        contents += "\n\n" + payload["prompt"]
    response = get_genai_client().models.generate_content(
        model=payload.get("model") or chat_model(),
        contents=contents,
        config=types.GenerateContentConfig(temperature=0.3, response_mime_type="application/json"),
    )
    return response.text or ""


def _generate_in_workify(payload: dict) -> str:
    root = workify_root()
    python = Path(root) / "venv/bin/python" if root else Path()
    if not root or not python.is_file():
        raise RuntimeError("workify Gemini runtime is not available")
    worker = Path(__file__).with_name("vertex_worker.py")
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        [str(Path(__file__).resolve().parents[2]), root, env.get("PYTHONPATH", "")]
    )
    completed = subprocess.run(
        [str(python), str(worker)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
        check=False,
    )
    if completed.returncode != 0:
        err = (completed.stderr or completed.stdout or "worker failed").strip().splitlines()
        raise RuntimeError(err[-1] if err else "worker failed")
    raw = completed.stdout or ""
    start, end = raw.find("{"), raw.rfind("}")
    data = json.loads(raw[start : end + 1] if start != -1 and end > start else "{}")
    text = str(data.get("text") or "")
    if not text.strip():
        raise RuntimeError("Gemini returned no text")
    return text
