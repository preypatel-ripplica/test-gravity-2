"""Run one Vertex Gemini call in the Workify environment."""

from __future__ import annotations

import json
import sys

from backend.bot.gemini_vertex import _generate_in_process


def main() -> None:
    payload = json.loads(sys.stdin.read() or "{}")
    text = _generate_in_process(payload)
    sys.stdout.write(json.dumps({"text": text}))


if __name__ == "__main__":
    main()
