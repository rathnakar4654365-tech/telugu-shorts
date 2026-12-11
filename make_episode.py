"""Make the next Telugu micro-drama episode as a ready-to-post vertical video.

    python make_episode.py                       # AI writes the next episode
    python make_episode.py --script samples/episode_sample.json   # use a script you wrote
    python make_episode.py --script samples/episode_sample.json --offline-voice   # test with no internet

Output goes to output/episode_NNN/: video.mp4, post.txt (title, description,
hashtags to copy-paste) and script.json.
"""
import argparse
import json
import os
import random
import shutil
from datetime import date
from pathlib import Path

from generator import animate, free_ai, media
from generator.script_writer import write_episode

ROOT = Path(__file__).parent


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def free_picture_prompt(scene: dict, state: dict, style: str) -> str:
    wanted = {n.strip().lower() for n in scene.get("characters", [])}
    looks = " ".join(f"{c['name_en']} is a {c['look_en']}." for c in state.get("characters", [])
                     if c["name_en"].lower() in wanted)
    shot = scene.get("shot_en") or scene["visual_keywords_en"]
    return (f"{style}. Vertical 9:16 movie frame. {shot}. {looks} "
            f"No text, no letters, no watermark, no logo.")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--script", type=Path, help="use this episode JSON instead of asking the AI")
    p.add_argument("--offline-voice", action="store_true", help="silent voice track, for testing without internet")
    p.add_argument("--save-state", action="store_true", help="record a --script episode in the series memory")
    p.add_argument("--keep-work", action="store_true", help="keep the temporary files")
    p.add_argument("--no-animation", action="store_true", help="skip 3D animation even if FAL_KEY is set")
    args = p.parse_args()

    config = load_json(ROOT / "config.json")
    state_path = ROOT / "series" / "state.json"
    state = load_json(state_path)
    episode_no = len(state.get("episodes", [])) + 1

    # 1. Script
    if args.script:
        print(f"Using script {args.script}")
        ep = load_json(args.script)
    else:
        writer = ("Claude" if os.environ.get("ANTHROPIC_API_KEY") else
                  "Gemini (free)" if os.environ.get("GEMINI_API_KEY") else "Pollinations (free)")
        print(f"Writing Part {episode_no} of {state['series_name_en']} with {writer}...")
        ep = write_episode(state, config["model"], config.get("gemini_model", "gemini-flash-latest"))
    ep["episode"] = episode_no

    out_dir = ROOT / "output" / f"episode_{episode_no:03d}"
    work = out_dir / "work"
    work.mkdir(parents=True, exist_ok=True)
    save_json(out_dir / "script.json", ep)

    # 2. Voice + 3. visuals, scene by scene
    pexels_key = os.environ.get("PEXELS_API_KEY")
    fal_key = None if args.no_animation else os.environ.get("FAL_KEY")
    anim = config["animation"]
    if fal_key:
        print("FAL_KEY found: making 3D animated scenes.")
        new_sheets = animate.ensure_characters(state, anim, fal_key, ROOT)
        if new_sheets:
            print("  New character sheets:", ", ".join(new_sheets))
    else:
        print("FAL_KEY not set: FREE mode, 3D-style pictures with camera movement.")
    free_images = config.get("free_images", True) and not args.offline_voice
    episode_seed = random.randint(1, 10_000_000)
    pause = config["pause_between_scenes"]
    timings, voices, clips, used = [], [], [], set()
    paid_seconds, budget = 0, anim["max_paid_seconds_per_episode"]
    for i, scene in enumerate(ep["scenes"]):
        print(f"Scene {i + 1}/{len(ep['scenes'])}: {scene.get('shot_en') or scene['visual_keywords_en']}")
        wav = work / f"voice_{i:02d}.wav"
        seconds = media.make_voice(scene["text_te"], wav, config["voice"], config["voice_rate"],
                                   pause, args.offline_voice)
        voices.append(wav)
        timings.append(seconds)
        clip = None
        if fal_key and paid_seconds + 10 <= budget:
            try:
                key_url = animate.make_keyframe(scene, state, anim, fal_key, ROOT)
                raw, paid = animate.make_animated_clip(scene, key_url, seconds, anim, fal_key,
                                                       work / f"anim_{i:02d}.mp4")
                paid_seconds += paid
                clip = media.fit_clip(raw, seconds, work / f"clip_{i:02d}.mp4")
            except Exception as e:  # keep going with a stock clip for this scene
                print(f"  3D animation failed for this scene, using backup visuals: {e}")
        if clip is None and free_images:
            try:
                img = free_ai.free_image(free_picture_prompt(scene, state, anim["style"]),
                                         work / f"pic_{i:02d}.jpg", seed=episode_seed + i)
                clip = media.still_clip(img, seconds, work / f"clip_{i:02d}.mp4",
                                        media.MOVES[i % len(media.MOVES)])
            except Exception as e:
                print(f"  Free picture failed for this scene, using backup visuals: {e}")
        clips.append(clip or media.make_scene_clip(scene["visual_keywords_en"], seconds, work, i,
                                                   used, pexels_key))
    if fal_key:
        print(f"Animated video seconds paid for: {paid_seconds}")

    # 4. Subtitles + final video
    header = f"{state['series_name_te']} • Part {episode_no}"
    subs = work / "subs.ass"
    media.write_subtitles(ep["scenes"], timings, header, subs, config["font"], pause)
    music_files = sorted((ROOT / "music").glob("*.mp3")) + sorted((ROOT / "music").glob("*.m4a"))
    music = random.choice(music_files) if music_files else None
    video = out_dir / "video.mp4"
    media.assemble(clips, voices, subs, video, work, ROOT / "fonts", music, config["music_volume"])

    # 5. Text to paste when posting
    tags = " ".join(ep.get("hashtags", []) + config.get("extra_hashtags", []))
    title = ep["youtube_title"]
    if "#shorts" not in title.lower() and len(title) < 90:
        title += " #shorts"
    post = (f"TITLE:\n{title}\n\nDESCRIPTION:\n{ep.get('description', '')}\n\n"
            f"{config.get('follow_line', '')}\n\n{tags}\n\n"
            f"--- Lesson: {ep['lesson_en']}\n"
            f"--- AI disclosure: voice is synthetic. In YouTube Studio tick "
            f"'Altered or synthetic content' if it looks realistic.\n")
    (out_dir / "post.txt").write_text(post, encoding="utf-8")

    if not args.keep_work:
        shutil.rmtree(work, ignore_errors=True)

    # 6. Remember the story for the next episode
    if not args.script or args.save_state:
        state.setdefault("episodes", []).append({
            "episode": episode_no, "date": date.today().isoformat(),
            "title_te": ep["title_te"], "summary_en": ep["summary_en"], "lesson_en": ep["lesson_en"],
        })
        save_json(state_path, state)

    total = sum(timings)
    print(f"\nDone: {video}  ({total:.0f} seconds)")
    if total > 60:
        print("Warning: longer than 60 s. Still fine as a YouTube Short (up to 3 min), "
              "but under 60 s works best.")


if __name__ == "__main__":
    main()
