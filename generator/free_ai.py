"""Free AI services: story writing (Gemini free tier or Pollinations) and
3D-style pictures (Pollinations). No payment needed."""
import os
import time
import urllib.parse
from pathlib import Path

import requests

_last_image_call = 0.0


def write_text(system: str, user: str, gemini_model: str) -> str:
    """Ask a free AI for text. Uses Gemini if GEMINI_API_KEY is set (free key
    from aistudio.google.com), otherwise Pollinations (no key)."""
    key = os.environ.get("GEMINI_API_KEY")
    if key:
        url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
               f"{gemini_model}:generateContent")
        body = {
            "system_instruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.9},
        }
        for attempt in range(4):
            r = requests.post(url, params={"key": key}, json=body, timeout=180)
            if r.status_code == 429 and attempt < 3:  # free-tier rate limit: wait and retry
                time.sleep(30 * (attempt + 1))
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"Gemini error {r.status_code}: {r.text[:400]}")
            parts = r.json()["candidates"][0]["content"]["parts"]
            return "".join(p.get("text", "") for p in parts)
    # Pollinations: free, no key
    headers = {}
    if os.environ.get("POLLINATIONS_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['POLLINATIONS_TOKEN']}"
    for attempt in range(4):
        r = requests.post("https://text.pollinations.ai/openai", headers=headers, timeout=300,
                          json={"model": "openai", "messages": [
                              {"role": "system", "content": system},
                              {"role": "user", "content": user}]})
        if r.status_code < 400:
            return r.json()["choices"][0]["message"]["content"]
        time.sleep(20 * (attempt + 1))
    raise RuntimeError(f"Pollinations text error {r.status_code}: {r.text[:300]}")


def free_image(prompt: str, out: Path, seed: int, width: int = 1080, height: int = 1920) -> Path:
    """Draw a picture with Pollinations (free). Waits between calls because the
    no-signup tier allows about one picture every 15 seconds."""
    global _last_image_call
    token = os.environ.get("POLLINATIONS_TOKEN")
    gap = 3 if token else 16
    url = "https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt[:1500], safe="")
    params = {"width": width, "height": height, "seed": seed, "model": "flux",
              "nologo": "true", "private": "true"}
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    last = None
    for attempt in range(4):
        wait = _last_image_call + gap - time.time()
        if wait > 0:
            time.sleep(wait)
        _last_image_call = time.time()
        try:
            r = requests.get(url, params=params, headers=headers, timeout=180)
            if r.status_code == 200 and r.headers.get("content-type", "").startswith("image"):
                out.write_bytes(r.content)
                return out
            last = f"{r.status_code}: {r.text[:200]}"
        except requests.RequestException as e:
            last = str(e)
        time.sleep(15 * (attempt + 1))
    raise RuntimeError(f"Free picture failed: {last}")
