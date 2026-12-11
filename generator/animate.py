"""3D animated scenes with fal.ai.

1. Character sheets: each main character is drawn once in the 3D style and
   saved in characters/, so they look the same in every episode.
2. Keyframe: for each scene, an image-edit model draws the shot using the
   character sheets as references.
3. Clip: Kling turns the keyframe into a 5 or 10 second animated clip.

Model names and the visual style are in config.json ("animation").
"""
import base64
import time
from pathlib import Path

import requests

QUEUE = "https://queue.fal.run"


class FalError(RuntimeError):
    pass


def fal_run(model: str, arguments: dict, key: str, timeout: int = 900) -> dict:
    """Submit a job to fal's queue and wait for the result."""
    headers = {"Authorization": f"Key {key}", "Content-Type": "application/json"}
    r = requests.post(f"{QUEUE}/{model}", headers=headers, json=arguments, timeout=60)
    if r.status_code >= 400:
        raise FalError(f"{model} refused the job ({r.status_code}): {r.text[:500]}")
    job = r.json()
    status_url, response_url = job["status_url"], job["response_url"]
    deadline = time.time() + timeout
    while time.time() < deadline:
        s = requests.get(status_url, headers=headers, timeout=60)
        if s.status_code >= 400:
            raise FalError(f"{model} status error ({s.status_code}): {s.text[:300]}")
        state = s.json().get("status")
        if state == "COMPLETED":
            break
        if state not in ("IN_QUEUE", "IN_PROGRESS"):
            raise FalError(f"{model} job ended with status {state}: {s.text[:300]}")
        time.sleep(5)
    else:
        raise FalError(f"{model} took longer than {timeout} seconds")
    res = requests.get(response_url, headers=headers, timeout=60)
    if res.status_code >= 400:
        raise FalError(f"{model} failed ({res.status_code}): {res.text[:500]}")
    return res.json()


def _download(url: str, out: Path) -> Path:
    data = requests.get(url, timeout=300)
    data.raise_for_status()
    out.write_bytes(data.content)
    return out


def _data_uri(path: Path) -> str:
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()


def _first_image_url(result: dict) -> str:
    images = result.get("images") or []
    if images and images[0].get("url"):
        return images[0]["url"]
    if result.get("image", {}).get("url"):
        return result["image"]["url"]
    raise FalError(f"No image in result: {str(result)[:300]}")


def character_file(root: Path, character: dict) -> Path:
    return root / "characters" / f"{character['name_en'].lower()}.png"


def ensure_characters(state: dict, anim: dict, key: str, root: Path) -> list[str]:
    """Draw a reference sheet for every character that doesn't have one yet."""
    made = []
    (root / "characters").mkdir(exist_ok=True)
    for c in state.get("characters", []):
        path = character_file(root, c)
        if path.exists():
            continue
        print(f"  Drawing character sheet for {c['name_en']}...")
        prompt = (f"{anim['style']}. Character design reference: one character only, full body, "
                  f"front view, standing, neutral friendly pose, plain light grey studio background. "
                  f"{c['look_en']}")
        result = fal_run(anim["image_model"], {"prompt": prompt, "aspect_ratio": "9:16",
                                               "num_images": 1}, key)
        _download(_first_image_url(result), path)
        made.append(str(path.relative_to(root)))
    return made


def _scene_characters(scene: dict, state: dict) -> list[dict]:
    wanted = {n.strip().lower() for n in scene.get("characters", [])}
    return [c for c in state.get("characters", [])
            if c["name_en"].lower() in wanted or c["name_te"] in wanted]


def make_keyframe(scene: dict, state: dict, anim: dict, key: str, root: Path) -> str:
    """Returns a URL of the scene's first frame, drawn in the 3D style."""
    chars = _scene_characters(scene, state)
    shot = scene.get("shot_en") or scene["visual_keywords_en"]
    if chars:
        looks = " ".join(f"{c['name_en']}: {c['look_en']}." for c in chars)
        prompt = (f"{anim['style']}. Vertical 9:16 film still. {shot}. Keep every character "
                  f"exactly as they look in the reference images (same face, hair, clothes, "
                  f"colours). {looks} No text, no captions, no watermark.")
        args = {"prompt": prompt, "num_images": 1, "aspect_ratio": "9:16",
                "image_urls": [_data_uri(character_file(root, c)) for c in chars]}
        result = fal_run(anim["edit_model"], args, key)
    else:
        prompt = f"{anim['style']}. Vertical 9:16 film still. {shot}. No text, no watermark."
        result = fal_run(anim["image_model"], {"prompt": prompt, "num_images": 1,
                                               "aspect_ratio": "9:16"}, key)
    return _first_image_url(result)


def make_animated_clip(scene: dict, keyframe_url: str, seconds_needed: float, anim: dict,
                       key: str, out: Path) -> tuple[Path, int]:
    """Animate the keyframe with Kling. Returns (file, seconds paid for)."""
    duration = 5 if seconds_needed <= anim.get("use_5s_clip_up_to", 6.5) else 10
    motion = scene.get("motion_en") or "subtle natural movement, slow cinematic camera push-in"
    args = {
        "prompt": f"{motion}. Smooth high quality 3D animation, consistent characters, "
                  f"expressive faces, cinematic lighting.",
        "start_image_url": keyframe_url,
        "duration": str(duration),
        "negative_prompt": "blur, distortion, extra limbs, deformed face, low quality, text, "
                           "subtitles, watermark",
        "generate_audio": False,
    }
    result = fal_run(anim["video_model"], args, key, timeout=1200)
    url = (result.get("video") or {}).get("url")
    if not url:
        raise FalError(f"No video in result: {str(result)[:300]}")
    return _download(url, out), duration
