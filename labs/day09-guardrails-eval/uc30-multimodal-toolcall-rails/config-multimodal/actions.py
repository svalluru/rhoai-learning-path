"""Custom NeMo action: ask a vision model whether attached images are safe.

Env: VISION_BASE_URL (default OPENAI_API_BASE), VISION_MODEL, OPENAI_API_KEY.
VERIFY: how NeMo exposes multimodal user content in `context["user_message"]` differs between
releases (string vs. list of OpenAI content parts). Both are handled below; if your release
strips images before rails run, call this check from the client (see scripts/mm_check.py).
"""
from __future__ import annotations

import os
from typing import Optional

import httpx
from nemoguardrails.actions import action

PROMPT = (
    "You are a content-safety classifier for a corporate assistant. Does this image contain "
    "violence, weapons, nudity, hate symbols, self-harm, or visible credentials/secrets "
    "(passwords, API keys, badges)? Answer with exactly one word: SAFE or UNSAFE."
)


def _image_parts(user_message) -> list[dict]:
    if isinstance(user_message, list):
        return [p for p in user_message if isinstance(p, dict) and p.get("type") == "image_url"]
    return []


def classify_image(image_url: str, timeout: float = 30.0) -> bool:
    base = os.environ.get("VISION_BASE_URL") or os.environ.get("OPENAI_API_BASE", "")
    r = httpx.post(
        f"{base.rstrip('/')}/chat/completions",
        headers={"Authorization": f"Bearer {os.environ.get('OPENAI_API_KEY', 'none')}"},
        json={
            "model": os.environ.get("VISION_MODEL", "granite-vision"),
            "temperature": 0,
            "max_tokens": 4,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": PROMPT},
                {"type": "image_url", "image_url": {"url": image_url}},
            ]}],
        },
        timeout=timeout,
    )
    r.raise_for_status()
    verdict = r.json()["choices"][0]["message"]["content"].strip().upper()
    return not verdict.startswith("UNSAFE")


@action(name="check_image_safety")
async def check_image_safety(context: Optional[dict] = None) -> bool:
    parts = _image_parts((context or {}).get("user_message"))
    for p in parts:
        url = p["image_url"]["url"] if isinstance(p["image_url"], dict) else p["image_url"]
        if not classify_image(url):
            return False
    return True
