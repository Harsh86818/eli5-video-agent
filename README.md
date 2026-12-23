# ELI5 Explainer Video Agent (Open Source, $0 Budget)

Paste any paragraph (up to **500 words**) and turn it into a simple, fun **5-year-old-style explainer MP4 video** right on your own PC — with **$0 server cost** and **no heavy GPU required**.

## How It Works (Architecture)

1. **Browser UI + Double Lock:** Live 500-word counter in the browser + strict 500-word / 5,000-character lock on the Python backend.
2. **AI Writer (BYOK):** Uses your free **Google Gemini** (`gemini-3.5-flash-lite`) or **Groq** (`llama-3.3-70b-versatile`) API key to turn hard text into a 5-year-old story + scene list.
3. **Voice & Subtitles:** Uses your free **ElevenLabs** API key (`eleven_flash_v2_5` for 2x free-tier mileage) as primary voice, and automatically switches to free **Edge-TTS** if no key is provided or credits run out.
4. **Smart Photo System:** Understands each scene's meaning first. For real people/objects, fetches candidates from **Wikipedia + Pexels**, stitches 1 numbered 2x2 collage, and asks **AI Vision** once to pick the most accurate photo. If no photo matches (or the scene is an abstract idea), renders a clean **Motion Graphics Story Card** instead of forcing a wrong photo.
5. **CPU-Friendly FFmpeg Editor:** Adds smooth zoom + synced subtitles + voice and saves the final MP4 into `outputs/`.
6. **1-File SQLite History:** Tracks live progress and lets you retry failed videos in 1 click.

## Quick Start (2 Minutes)

### Prerequisites
- **Python 3.10+** ([python.org](https://python.org))
- **FFmpeg** (Windows: `winget install Gyan.FFmpeg` | Mac: `brew install ffmpeg` | Linux: `sudo apt install ffmpeg`)

### Run on Windows
Double-click **`run.bat`** — it sets up a virtual environment, installs packages, opens `http://127.0.0.1:8000`, and starts the app.

### Run on Mac / Linux
```bash
chmod +x run.sh
./run.sh
```

### Add Your Free API Keys
1. Click **API Keys Settings** in the top-right corner.
2. Paste your free **Gemini API key** (used for Writer + Photo Vision check).
3. *(Optional)* Add your free **ElevenLabs key** (leave blank to use free Edge-TTS automatically) and **Pexels key** (leave blank to use Wikipedia + Motion Cards).
4. Keys are saved locally in `data/keys.local.json` (ignored by `.gitignore` so they never leak to GitHub).

## Run Automated Tests
```bash
python3 -m unittest discover -s tests -v
```
