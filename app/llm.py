"""Optional Gemini layer. The platform is fully functional without it (rule-based narratives);
with GEMINI_API_KEY set, narratives and the analyst chat are rewritten by Gemini from the same
verified numbers (the model is instructed never to invent figures)."""
from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from functools import lru_cache

from .config import GEMINI_API_KEY, GEMINI_MODEL, PARAMS

log = logging.getLogger("medpulse.llm")
SYSTEM = ("You are a hospital supply-chain analyst. Answer ONLY from the JSON context provided. "
          "Never invent numbers, facilities or medicines. Be concise (max 120 words), plain language, "
          "name concrete actions. Transfers need approval by authorised personnel.")


def enabled() -> bool:
    return bool(GEMINI_API_KEY)


@lru_cache(maxsize=256)
def _call(prompt: str, context: str) -> str | None:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    body = json.dumps({
        "systemInstruction": {"parts": [{"text": SYSTEM}]},
        "contents": [{"role": "user", "parts": [{"text": f"CONTEXT:\n{context}\n\nTASK:\n{prompt}"}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 400},
    }).encode()
    req = urllib.request.Request(url, body, {"Content-Type": "application/json", "x-goog-api-key": GEMINI_API_KEY})
    try:
        with urllib.request.urlopen(req, timeout=PARAMS.gemini_timeout_s) as r:  # noqa: S310 (fixed https host)
            data = json.load(r)
        return data["candidates"][0]["content"]["parts"][0]["text"].strip()
    except (urllib.error.URLError, TimeoutError, KeyError, IndexError, json.JSONDecodeError) as exc:
        log.warning("Gemini call failed: %s", exc)
        return None


def generate(prompt: str, context: dict) -> str | None:
    if not enabled():
        return None
    return _call(prompt[:600], json.dumps(context, sort_keys=True, default=str)[:12000])
