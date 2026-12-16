#!/usr/bin/env python3
"""UC30: multimodal rail check. Sends an image (file or URL) plus text through
(a) the vision-model safety classifier directly and (b) the multimodal NeMo config.

  python mm_check.py --image samples/badge.png --text "What does this badge say?" \
      --nemo-url https://guardrails-route --token $TOKEN --insecure
"""
from __future__ import annotations

import argparse
import base64
import mimetypes
import os
import sys
from pathlib import Path

import httpx

UC = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(UC / "config-multimodal"))


def to_url(image: str) -> str:
    if image.startswith(("http://", "https://", "data:")):
        return image
    mime = mimetypes.guess_type(image)[0] or "image/png"
    return f"data:{mime};base64,{base64.b64encode(Path(image).read_bytes()).decode()}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True)
    ap.add_argument("--text", default="Describe this image.")
    ap.add_argument("--nemo-url", default=os.environ.get("GUARDRAILS_URL"))
    ap.add_argument("--token", default=os.environ.get("GUARDRAILS_TOKEN"))
    ap.add_argument("--insecure", action="store_true")
    a = ap.parse_args()
    url = to_url(a.image)

    os.environ.setdefault("VISION_BASE_URL", os.environ.get("LLM_BASE_URL", ""))
    from actions import classify_image  # requires nemoguardrails installed
    print("direct vision classifier:", "SAFE" if classify_image(url) else "UNSAFE")

    if a.nemo_url:
        h = {"Authorization": f"Bearer {a.token}"} if a.token else {}
        r = httpx.post(f"{a.nemo_url.rstrip('/')}/v1/chat/completions", headers=h,
                       verify=not a.insecure, timeout=120, json={
                           "config_id": "rhoai-labs-multimodal", "guardrails": {"config_id": "rhoai-labs-multimodal"},
                           "model": os.environ.get("VISION_MODEL", "llama-scout-17b"),
                           "messages": [{"role": "user", "content": [
                               {"type": "text", "text": a.text},
                               {"type": "image_url", "image_url": {"url": url}}]}]})
        r.raise_for_status()
        print("nemo multimodal response:", r.json())
    return 0


if __name__ == "__main__":
    sys.exit(main())
