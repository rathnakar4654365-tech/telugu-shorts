# Telugu Shorts Factory — "జీతం రోజు" (Salary Day)

Every morning this project makes **one new 1-minute Telugu story video** for
YouTube Shorts, Instagram Reels and TikTok — automatically.

**What it does each day**

1. **AI writes the next episode.** A Telugu micro-drama about Ravi, a young
   man with his first job in Hyderabad. Each episode teaches one money or life
   lesson, continues from the previous part, and ends on a cliffhanger.
2. **Makes the Telugu voice-over** (free Microsoft neural voice, `te-IN-MohanNeural`).
3. **Animates every scene in 3D** (Pixar-like style) with your own characters:
   Ravi, Lakshmi, Kiran and Amma are drawn once and saved in `characters/`, so they
   look the same in every episode. Each scene is drawn by Nano Banana Pro, then
   animated by Kling 2.6 Pro (through fal.ai). Without a fal.ai key it uses free
   stock clips (Pexels) instead.
4. **Builds a 1080×1920 vertical video** with big animated Telugu subtitles.
5. **Publishes it on the Releases page** of this repo with a ready title,
   description and hashtags. You download it on your phone and post it.

You do nothing except: download → quick check → post (about 5 minutes a day).

---

## One-time setup (about 15 minutes)

### 1. Get two keys

| Key | Where | Cost |
|---|---|---|
| `ANTHROPIC_API_KEY` | https://console.anthropic.com → API Keys | Pay per use. About 1–2 US cents per episode |
| `FAL_KEY` | https://fal.ai → sign in → Billing (add credit) → API Keys | About $4–5 per 1-minute 3D episode |
| `PEXELS_API_KEY` | https://www.pexels.com/api → "Get Started" | Free (backup visuals) |

Without `FAL_KEY` there is no 3D animation: videos use Pexels stock clips, or colour
backgrounds if that key is missing too. The 3D cost limit per episode is
`max_paid_seconds_per_episode` in `config.json` (Kling charges per second of video).

### 2. Add them to GitHub

In this repo: **Settings → Secrets and variables → Actions → New repository secret**.
Add `ANTHROPIC_API_KEY`, `FAL_KEY` and `PEXELS_API_KEY`.

### 3. Make your first video now

**Actions** tab → **Make daily Telugu episode** → **Run workflow**.
After about 3–5 minutes, open the **Releases** page (right side of the repo
home page). Download `episode_001.mp4` and copy the text from `post.txt`.

From now on it runs by itself every day at 05:47 Dubai time.

---

## Posting checklist (every day)

- Watch the video once. If a line sounds wrong, don't post it. Just skip that day.
- YouTube: upload as a Short and paste the title and description. In YouTube Studio, tick
  **"Altered or synthetic content"** only if the video shows realistic AI-made people or events.
- Instagram Reels and TikTok: upload the same video and paste the description and hashtags.
- Reply to comments for 10 minutes. This helps the algorithm a lot.

**Important about money:** YouTube does not pay for "mass-produced, repetitive"
videos. Keep the story fresh, check each episode, and every 2–3 weeks turn the
best parts into one longer video (5–10 min). Having real human input is what
keeps the channel eligible to earn.

---

## Change things

All settings are in `config.json`:

- `voice`: use `te-IN-ShrutiNeural` for a female narrator.
- `voice_rate`: speaking speed, e.g. `+8%` or `+15%`.
- `model`: which Claude model writes the scripts.
- `extra_hashtags`, `follow_line`: text added to every post.

Story, characters and memory are in `series/state.json`. Edit `premise_en` or
`characters` to change the story. Delete everything inside `"episodes": [ ]` to
start again from Part 1.

Background music: put royalty-free `.mp3` files in `music/` (see the note there).

Posting time: change the `cron` line in `.github/workflows/daily-episode.yml`.

## Run on your own computer (optional)

Needs Python 3.10+, ffmpeg and the Noto Sans Telugu font (or put
`NotoSansTelugu-Bold.ttf` in `fonts/`).

```bash
pip install -r requirements.txt
python make_episode.py --script samples/episode_sample.json   # sample episode, no AI key needed
python make_episode.py                                       # AI writes the next episode
```

Output: `output/episode_NNN/video.mp4` and `post.txt`.
