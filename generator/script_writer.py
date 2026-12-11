"""Writes the next Telugu episode script with the Claude API.

The script continues the series stored in series/state.json, so every
episode follows on from the one before and ends on a cliffhanger.
"""
import json
import os
import re

SYSTEM_PROMPT = """You write viral 1-minute vertical micro-drama episodes in Telugu \
for YouTube Shorts, Instagram Reels and TikTok.

Rules:
- Write natural, spoken, everyday Telugu (the way people talk in Hyderabad/Andhra), \
not bookish Telugu. English words that Telugu speakers really use (salary, EMI, \
phone, office, loan) are fine.
- Narration is read by a single narrator voice. Dialogue may appear inside \
narration, e.g.  రవి అన్నాడు: "ఇది ఎలా జరిగింది?"
- Total narration must be 45 to 58 seconds when spoken: about 110 to 140 Telugu words.
- Scene 1 is the HOOK: a shocking or emotional first line that stops scrolling \
in under 2 seconds. Never start with greetings.
- The middle scenes tell the story and teach ONE practical lesson about money, \
work or daily life, shown through what happens, not lectured.
- The last scene is a CLIFFHANGER that makes people want the next part, followed \
by a short line asking them to follow for the next part.
- Keep it family-friendly, original, and do not use real people or brands.
- 6 to 8 scenes. Each scene's narration is 1 or 2 short sentences.
- The video is a 3D animated film. For each scene also give, in ENGLISH:
  - "characters": names (English) of the main characters visible in the shot, 0 to 2 \
of them, chosen only from the character list.
  - "shot_en": one vivid sentence describing the still frame: who, where, what they \
are doing, facial expression, camera angle (close-up, wide, over-the-shoulder), \
lighting and mood. Settings are Indian (Hyderabad flat, office, street, village \
home). Make shots varied and cinematic.
  - "motion_en": one short sentence describing what moves in the next 5-10 seconds \
(the character's action and expression change, plus a simple camera move).
  - "visual_keywords_en": 2 to 4 simple keywords, used as a backup stock-video search.
- Never show readable text, logos, real brands or real people in shots.

Reply with JSON only, no markdown, in exactly this shape:
{
  "title_te": "short Telugu episode title",
  "scenes": [
    {"text_te": "Telugu narration", "characters": ["Ravi"],
     "shot_en": "close-up of ...", "motion_en": "Ravi slowly ...",
     "visual_keywords_en": "english keywords"}
  ],
  "lesson_en": "the lesson in one English sentence",
  "summary_en": "2-3 English sentences: what happened, for continuity",
  "youtube_title": "catchy title, Telugu + a few English words, under 90 characters, ends with | Part N",
  "description": "2-3 line Telugu description for the post",
  "hashtags": ["#telugu", "..."]
}"""


def _build_user_prompt(state: dict) -> str:
    episode_no = len(state.get("episodes", [])) + 1
    lines = [
        f"Series name: {state['series_name_te']} ({state['series_name_en']})",
        f"Series idea: {state['premise_en']}",
        "Main characters:",
    ]
    for c in state.get("characters", []):
        lines.append(f"- {c['name_te']} ({c['name_en']}): {c['about_en']}. Looks: {c.get('look_en', '')}")
    previous = state.get("episodes", [])[-8:]
    if previous:
        lines.append("\nWhat happened in recent episodes (oldest first):")
        for ep in previous:
            lines.append(f"Part {ep['episode']}: {ep['summary_en']} (lesson: {ep['lesson_en']})")
    else:
        lines.append("\nThis is the very first episode. Introduce the main character fast.")
    used = [ep["lesson_en"] for ep in state.get("episodes", [])]
    if used:
        lines.append("\nDo NOT repeat these lessons: " + "; ".join(used[-20:]))
    if previous:
        lines.append(f"\nWrite Part {episode_no}. It must continue the story from the last cliffhanger.")
    else:
        lines.append("\nWrite Part 1.")
    return "\n".join(lines)


def _extract_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("The model did not return JSON:\n" + text[:500])
    return json.loads(text[start : end + 1])


def _validate(ep: dict) -> None:
    if not isinstance(ep.get("scenes"), list) or not (3 <= len(ep["scenes"]) <= 12):
        raise ValueError("Script must have between 3 and 12 scenes")
    for s in ep["scenes"]:
        if not s.get("text_te") or not s.get("visual_keywords_en"):
            raise ValueError(f"Scene is missing text or keywords: {s}")
    for key in ("title_te", "summary_en", "lesson_en", "youtube_title"):
        if not ep.get(key):
            raise ValueError(f"Script is missing '{key}'")


def _ask(prompt: str, model: str, gemini_model: str) -> str:
    """Claude if ANTHROPIC_API_KEY is set (paid), otherwise a free AI."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        import anthropic

        client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
        msg = client.messages.create(model=model, max_tokens=4000, system=SYSTEM_PROMPT,
                                     messages=[{"role": "user", "content": prompt}])
        return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    from generator.free_ai import write_text

    return write_text(SYSTEM_PROMPT, prompt, gemini_model)


def write_episode(state: dict, model: str, gemini_model: str = "gemini-flash-latest",
                  retries: int = 2) -> dict:
    prompt = _build_user_prompt(state)
    last_error = None
    for _ in range(retries + 1):
        text = _ask(prompt, model, gemini_model)
        try:
            ep = _extract_json(text)
            _validate(ep)
            return ep
        except (ValueError, json.JSONDecodeError) as e:  # ask again
            last_error = e
    raise RuntimeError(f"Could not get a valid script: {last_error}")
