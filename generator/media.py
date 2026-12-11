"""Voice-over, visuals, subtitles and final video assembly (ffmpeg)."""
import asyncio
import colorsys
import json
import os
import random
import subprocess
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFilter

W, H, FPS = 1080, 1920, 30


def run(cmd: list) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"Command failed: {' '.join(map(str, cmd))}\n{result.stderr[-2000:]}")


def duration_of(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout
    return float(json.loads(out)["format"]["duration"])


# ---------------------------------------------------------------- voice

async def _tts(text: str, voice: str, rate: str, out: Path) -> None:
    import edge_tts

    await edge_tts.Communicate(text, voice, rate=rate).save(str(out))


def make_voice(text: str, out_wav: Path, voice: str, rate: str, pause: float, offline: bool) -> float:
    """Speak one scene in Telugu. Returns the clip length in seconds."""
    if offline:
        # Test mode with no internet voice: silence of a realistic length.
        seconds = max(2.0, len(text) / 11.0)
        run(["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
             "-t", f"{seconds + pause:.2f}", str(out_wav)])
    else:
        mp3 = out_wav.with_suffix(".mp3")
        for attempt in range(3):
            try:
                asyncio.run(_tts(text, voice, rate, mp3))
                if mp3.exists() and mp3.stat().st_size > 1000:
                    break
            except Exception as e:  # network hiccup, retry
                if attempt == 2:
                    raise RuntimeError(f"Telugu voice failed: {e}")
        run(["ffmpeg", "-y", "-i", str(mp3), "-af", f"apad=pad_dur={pause}",
             "-ar", "24000", "-ac", "1", str(out_wav)])
    return duration_of(out_wav)


# ---------------------------------------------------------------- visuals

def _pexels_video(keywords: str, used: set, api_key: str, out: Path) -> bool:
    try:
        r = requests.get(
            "https://api.pexels.com/videos/search",
            headers={"Authorization": api_key},
            params={"query": keywords, "orientation": "portrait", "per_page": 15},
            timeout=30,
        )
        r.raise_for_status()
        for video in r.json().get("videos", []):
            if video["id"] in used:
                continue
            files = [f for f in video.get("video_files", [])
                     if f.get("height") and f["height"] >= 1280 and f.get("file_type") == "video/mp4"]
            if not files:
                continue
            best = min(files, key=lambda f: abs(f["height"] - H))
            data = requests.get(best["link"], timeout=120)
            data.raise_for_status()
            out.write_bytes(data.content)
            used.add(video["id"])
            return True
    except requests.RequestException as e:
        print(f"  Pexels search failed for '{keywords}': {e}")
    return False


def _gradient_image(out: Path, seed: int) -> None:
    """Fallback background: a moody blurred colour gradient."""
    rnd = random.Random(seed)
    hue = rnd.random()
    top = tuple(int(c * 255) for c in colorsys.hsv_to_rgb(hue, 0.65, 0.45))
    bottom = tuple(int(c * 255) for c in colorsys.hsv_to_rgb((hue + 0.12) % 1, 0.8, 0.12))
    small_w, small_h = W // 4, H // 4
    img = Image.new("RGB", (small_w, small_h))
    draw = ImageDraw.Draw(img)
    for y in range(small_h):
        t = y / small_h
        draw.line([(0, y), (small_w, y)],
                  fill=tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3)))
    for _ in range(6):
        r = rnd.randint(30, 90)
        x, y = rnd.randint(0, small_w), rnd.randint(0, small_h)
        light = tuple(min(255, c + 60) for c in top)
        draw.ellipse([x - r, y - r, x + r, y + r], fill=light)
    img = img.filter(ImageFilter.GaussianBlur(28)).resize((W, H), Image.BICUBIC)
    img.save(out)


def make_scene_clip(keywords: str, seconds: float, workdir: Path, index: int,
                    used: set, pexels_key: str | None) -> Path:
    """A silent 1080x1920 clip exactly `seconds` long for one scene."""
    out = workdir / f"clip_{index:02d}.mp4"
    common = ["-t", f"{seconds:.3f}", "-r", str(FPS), "-an", "-c:v", "libx264",
              "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", str(out)]
    src = workdir / f"stock_{index:02d}.mp4"
    if pexels_key and _pexels_video(keywords, used, pexels_key, src):
        vf = (f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
              f"fps={FPS},eq=brightness=-0.06:saturation=1.1,setsar=1")
        run(["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(src), "-vf", vf] + common)
    else:
        img = workdir / f"bg_{index:02d}.png"
        _gradient_image(img, seed=hash(keywords) + index)
        frames = int(seconds * FPS) + 1
        vf = (f"scale={W * 2}:{H * 2},zoompan=z='min(zoom+0.0006,1.12)':d={frames}:"
              f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={FPS},setsar=1")
        run(["ffmpeg", "-y", "-loop", "1", "-i", str(img), "-vf", vf] + common)
    return out


def fit_clip(src: Path, seconds: float, out: Path) -> Path:
    """Make an animated clip exactly `seconds` long and 1080x1920.
    A clip shorter than the narration is slowed down a little (max 1.5x),
    then looped if it is still too short."""
    have = duration_of(src)
    slow = min(max(seconds / have, 1.0), 1.5)
    vf = (f"setpts={slow:.3f}*PTS,scale={W}:{H}:force_original_aspect_ratio=increase,"
          f"crop={W}:{H},fps={FPS},setsar=1")
    run(["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(src), "-vf", vf,
         "-t", f"{seconds:.3f}", "-r", str(FPS), "-an", "-c:v", "libx264",
         "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", str(out)])
    return out


# ---------------------------------------------------------------- subtitles

def _chunks(text: str, max_chars: int) -> list[str]:
    words, chunks, line = text.split(), [], ""
    for w in words:
        if line and len(line) + 1 + len(w) > max_chars:
            chunks.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
        if line.endswith(("।", ".", "?", "!", ",")) and len(line) > max_chars * 0.5:
            chunks.append(line)
            line = ""
    if line:
        chunks.append(line)
    return chunks


def _ts(t: float) -> str:
    h, rem = divmod(max(t, 0), 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", " ")


def write_subtitles(scenes: list, timings: list, header_text: str, out: Path,
                    font: str, pause: float, max_chars: int = 26) -> None:
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}",
        "WrapStyle: 0", "", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Sub,{font},78,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,1,0,0,0,"
        "100,100,0,0,1,6,3,5,80,80,0,1",
        f"Style: Head,{font},58,&H0000E5FF,&H00FFFFFF,&H00000000,&H96000000,1,0,0,0,"
        "100,100,0,0,1,5,2,8,60,60,170,1",
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    total = sum(timings)
    lines.append(f"Dialogue: 0,{_ts(0)},{_ts(total)},Head,,0,0,0,,{_esc(header_text)}")
    t = 0.0
    for scene, seconds in zip(scenes, timings):
        speak = max(seconds - pause, 0.5)
        parts = _chunks(scene["text_te"], max_chars)
        weights = [len(p) for p in parts]
        start = t
        for part, wgt in zip(parts, weights):
            length = speak * wgt / sum(weights)
            # small pop-in animation on each caption
            text = r"{\fad(80,40)\t(0,120,\fscx108\fscy108)\t(120,220,\fscx100\fscy100)}" + _esc(part)
            lines.append(f"Dialogue: 1,{_ts(start)},{_ts(start + length)},Sub,,0,0,0,,{text}")
            start += length
        t += seconds
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- assembly

def assemble(clips: list, voices: list, subs: Path, out: Path, workdir: Path,
             fonts_dir: Path | None, music: Path | None, music_volume: float) -> None:
    clip_list = workdir / "clips.txt"
    clip_list.write_text("".join(f"file '{c.resolve()}'\n" for c in clips))
    video = workdir / "video_noaudio.mp4"
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(clip_list), "-c", "copy", str(video)])

    voice_list = workdir / "voices.txt"
    voice_list.write_text("".join(f"file '{v.resolve()}'\n" for v in voices))
    voice = workdir / "voice.wav"
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(voice_list), "-c", "copy", str(voice)])

    sub_filter = f"subtitles={subs.resolve()}"
    if fonts_dir and fonts_dir.exists() and any(fonts_dir.glob("*.ttf")):
        sub_filter += f":fontsdir={fonts_dir.resolve()}"

    cmd = ["ffmpeg", "-y", "-i", str(video), "-i", str(voice)]
    if music:
        cmd += ["-stream_loop", "-1", "-i", str(music)]
        fc = (f"[0:v]{sub_filter}[v];[2:a]volume={music_volume}[m];"
              "[1:a][m]amix=inputs=2:duration=first:normalize=0[a]")
    else:
        fc = f"[0:v]{sub_filter}[v];[1:a]anull[a]"
    cmd += ["-filter_complex", fc, "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-shortest",
            "-movflags", "+faststart", str(out)]
    run(cmd)
"""Voice-over, visuals, subtitles and final video assembly (ffmpeg)."""
import asyncio
import colorsys
import json
import os
import random
import subprocess
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFilter

W, H, FPS = 1080, 1920, 30


def run(cmd: list) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"Command failed: {' '.join(map(str, cmd))}\n{result.stderr[-2000:]}")


def duration_of(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout
    return float(json.loads(out)["format"]["duration"])


# ---------------------------------------------------------------- voice

async def _tts(text: str, voice: str, rate: str, out: Path) -> None:
    import edge_tts

    await edge_tts.Communicate(text, voice, rate=rate).save(str(out))


def make_voice(text: str, out_wav: Path, voice: str, rate: str, pause: float, offline: bool) -> float:
    """Speak one scene in Telugu. Returns the clip length in seconds."""
    if offline:
        # Test mode with no internet voice: silence of a realistic length.
        seconds = max(2.0, len(text) / 11.0)
        run(["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
             "-t", f"{seconds + pause:.2f}", str(out_wav)])
    else:
        mp3 = out_wav.with_suffix(".mp3")
        for attempt in range(3):
            try:
                asyncio.run(_tts(text, voice, rate, mp3))
                if mp3.exists() and mp3.stat().st_size > 1000:
                    break
            except Exception as e:  # network hiccup, retry
                if attempt == 2:
                    raise RuntimeError(f"Telugu voice failed: {e}")
        run(["ffmpeg", "-y", "-i", str(mp3), "-af", f"apad=pad_dur={pause}",
             "-ar", "24000", "-ac", "1", str(out_wav)])
    return duration_of(out_wav)


# ---------------------------------------------------------------- visuals

def _pexels_video(keywords: str, used: set, api_key: str, out: Path) -> bool:
    try:
        r = requests.get(
            "https://api.pexels.com/videos/search",
            headers={"Authorization": api_key},
            params={"query": keywords, "orientation": "portrait", "per_page": 15},
            timeout=30,
        )
        r.raise_for_status()
        for video in r.json().get("videos", []):
            if video["id"] in used:
                continue
            files = [f for f in video.get("video_files", [])
                     if f.get("height") and f["height"] >= 1280 and f.get("file_type") == "video/mp4"]
            if not files:
                continue
            best = min(files, key=lambda f: abs(f["height"] - H))
            data = requests.get(best["link"], timeout=120)
            data.raise_for_status()
            out.write_bytes(data.content)
            used.add(video["id"])
            return True
    except requests.RequestException as e:
        print(f"  Pexels search failed for '{keywords}': {e}")
    return False


def _gradient_image(out: Path, seed: int) -> None:
    """Fallback background: a moody blurred colour gradient."""
    rnd = random.Random(seed)
    hue = rnd.random()
    top = tuple(int(c * 255) for c in colorsys.hsv_to_rgb(hue, 0.65, 0.45))
    bottom = tuple(int(c * 255) for c in colorsys.hsv_to_rgb((hue + 0.12) % 1, 0.8, 0.12))
    small_w, small_h = W // 4, H // 4
    img = Image.new("RGB", (small_w, small_h))
    draw = ImageDraw.Draw(img)
    for y in range(small_h):
        t = y / small_h
        draw.line([(0, y), (small_w, y)],
                  fill=tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3)))
    for _ in range(6):
        r = rnd.randint(30, 90)
        x, y = rnd.randint(0, small_w), rnd.randint(0, small_h)
        light = tuple(min(255, c + 60) for c in top)
        draw.ellipse([x - r, y - r, x + r, y + r], fill=light)
    img = img.filter(ImageFilter.GaussianBlur(28)).resize((W, H), Image.BICUBIC)
    img.save(out)


def make_scene_clip(keywords: str, seconds: float, workdir: Path, index: int,
                    used: set, pexels_key: str | None) -> Path:
    """A silent 1080x1920 clip exactly `seconds` long for one scene."""
    out = workdir / f"clip_{index:02d}.mp4"
    common = ["-t", f"{seconds:.3f}", "-r", str(FPS), "-an", "-c:v", "libx264",
              "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", str(out)]
    src = workdir / f"stock_{index:02d}.mp4"
    if pexels_key and _pexels_video(keywords, used, pexels_key, src):
        vf = (f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
              f"fps={FPS},eq=brightness=-0.06:saturation=1.1,setsar=1")
        run(["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(src), "-vf", vf] + common)
    else:
        img = workdir / f"bg_{index:02d}.png"
        _gradient_image(img, seed=hash(keywords) + index)
        frames = int(seconds * FPS) + 1
        vf = (f"scale={W * 2}:{H * 2},zoompan=z='min(zoom+0.0006,1.12)':d={frames}:"
              f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={FPS},setsar=1")
        run(["ffmpeg", "-y", "-loop", "1", "-i", str(img), "-vf", vf] + common)
    return out


# ---------------------------------------------------------------- subtitles

def _chunks(text: str, max_chars: int) -> list[str]:
    words, chunks, line = text.split(), [], ""
    for w in words:
        if line and len(line) + 1 + len(w) > max_chars:
            chunks.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
        if line.endswith(("।", ".", "?", "!", ",")) and len(line) > max_chars * 0.5:
            chunks.append(line)
            line = ""
    if line:
        chunks.append(line)
    return chunks


def _ts(t: float) -> str:
    h, rem = divmod(max(t, 0), 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", " ")


def write_subtitles(scenes: list, timings: list, header_text: str, out: Path,
                    font: str, pause: float, max_chars: int = 26) -> None:
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}",
        "WrapStyle: 0", "", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Sub,{font},78,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,1,0,0,0,"
        "100,100,0,0,1,6,3,5,80,80,0,1",
        f"Style: Head,{font},58,&H0000E5FF,&H00FFFFFF,&H00000000,&H96000000,1,0,0,0,"
        "100,100,0,0,1,5,2,8,60,60,170,1",
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    total = sum(timings)
    lines.append(f"Dialogue: 0,{_ts(0)},{_ts(total)},Head,,0,0,0,,{_esc(header_text)}")
    t = 0.0
    for scene, seconds in zip(scenes, timings):
        speak = max(seconds - pause, 0.5)
        parts = _chunks(scene["text_te"], max_chars)
        weights = [len(p) for p in parts]
        start = t
        for part, wgt in zip(parts, weights):
            length = speak * wgt / sum(weights)
            # small pop-in animation on each caption
            text = r"{\fad(80,40)\t(0,120,\fscx108\fscy108)\t(120,220,\fscx100\fscy100)}" + _esc(part)
            lines.append(f"Dialogue: 1,{_ts(start)},{_ts(start + length)},Sub,,0,0,0,,{text}")
            start += length
        t += seconds
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- assembly

def assemble(clips: list, voices: list, subs: Path, out: Path, workdir: Path,
             fonts_dir: Path | None, music: Path | None, music_volume: float) -> None:
    clip_list = workdir / "clips.txt"
    clip_list.write_text("".join(f"file '{c.resolve()}'\n" for c in clips))
    video = workdir / "video_noaudio.mp4"
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(clip_list), "-c", "copy", str(video)])

    voice_list = workdir / "voices.txt"
    voice_list.write_text("".join(f"file '{v.resolve()}'\n" for v in voices))
    voice = workdir / "voice.wav"
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(voice_list), "-c", "copy", str(voice)])

    sub_filter = f"subtitles={subs.resolve()}"
    if fonts_dir and fonts_dir.exists() and any(fonts_dir.glob("*.ttf")):
        sub_filter += f":fontsdir={fonts_dir.resolve()}"

    cmd = ["ffmpeg", "-y", "-i", str(video), "-i", str(voice)]
    if music:
        cmd += ["-stream_loop", "-1", "-i", str(music)]
        fc = (f"[0:v]{sub_filter}[v];[2:a]volume={music_volume}[m];"
              "[1:a][m]amix=inputs=2:duration=first:normalize=0[a]")
    else:
        fc = f"[0:v]{sub_filter}[v];[1:a]anull[a]"
    cmd += ["-filter_complex", fc, "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-shortest",
            "-movflags", "+faststart", str(out)]
    run(cmd)
