import asyncio
import base64
from dataclasses import dataclass
from pathlib import Path
import subprocess
from typing import Any, Callable, Dict, List, Optional

import httpx

# Official ElevenLabs REST endpoint:
# https://elevenlabs.io/docs/api-reference/text-to-speech/convert-with-timestamps
ELEVENLABS_BASE = "https://api.elevenlabs.io/v1/text-to-speech"
DEFAULT_ELEVENLABS_VOICE_ID = "21m00Tcm4TlvDq8ikWAM"  # Rachel
DEFAULT_ELEVENLABS_MODEL = "eleven_flash_v2_5"        # 0.5 credits/char -> 2x free tier mileage
DEFAULT_EDGE_VOICE = "en-US-EmmaMultilingualNeural"


@dataclass
class WordTiming:
    word: str
    start: float
    end: float


@dataclass
class VoiceResult:
    audio_path: Path
    srt_path: Path
    duration_sec: float
    provider_used: str          # "elevenlabs" or "edge_tts"
    fallback_reason: Optional[str] = None
    word_timings: Optional[List[WordTiming]] = None


def alignment_to_words(alignment: Optional[Dict[str, Any]]) -> List[WordTiming]:
    """Convert ElevenLabs character-level alignment into word-level timings."""
    if not alignment:
        return []
    chars = alignment.get("characters") or []
    starts = alignment.get("character_start_times_seconds") or []
    ends = alignment.get("character_end_times_seconds") or []
    n = min(len(chars), len(starts), len(ends))

    words: List[WordTiming] = []
    buf: List[str] = []
    w_start: Optional[float] = None
    w_end: float = 0.0

    for i in range(n):
        ch = chars[i]
        if ch.isspace():
            if buf and w_start is not None:
                words.append(WordTiming("".join(buf), w_start, w_end))
                buf = []
                w_start = None
        else:
            if w_start is None:
                w_start = float(starts[i])
            buf.append(ch)
            w_end = float(ends[i])

    if buf and w_start is not None:
        words.append(WordTiming("".join(buf), w_start, w_end))
    return words


def _fmt_srt_time(seconds: float) -> str:
    ms = max(0, int(round(seconds * 1000)))
    hrs, rem = divmod(ms, 3_600_000)
    mins, rem = divmod(rem, 60_000)
    secs, millis = divmod(rem, 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{millis:03d}"


def write_srt(
    word_timings: List[WordTiming],
    srt_path: Path,
    fallback_text: str = "",
    fallback_duration: float = 3.0,
    words_per_caption: int = 5,
) -> Path:
    """Write punchy 4-5 word subtitle chunks into an SRT file."""
    srt_path.parent.mkdir(parents=True, exist_ok=True)
    lines: List[str] = []

    if word_timings:
        idx = 1
        for i in range(0, len(word_timings), words_per_caption):
            chunk = word_timings[i : i + words_per_caption]
            text = " ".join(w.word for w in chunk)
            lines.append(
                f"{idx}\n{_fmt_srt_time(chunk[0].start)} --> {_fmt_srt_time(chunk[-1].end)}\n{text}\n"
            )
            idx += 1
    elif fallback_text.strip():
        lines.append(
            f"1\n{_fmt_srt_time(0.0)} --> {_fmt_srt_time(fallback_duration)}\n{fallback_text.strip()}\n"
        )

    srt_path.write_text("\n".join(lines), encoding="utf-8")
    return srt_path


def probe_audio_duration(audio_path: Path) -> Optional[float]:
    """Read exact audio length in seconds using ffprobe so video never desyncs."""
    try:
        out = subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(audio_path),
            ],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=10,
        ).strip()
        return float(out) if out else None
    except Exception:
        return None


def _synthesize_elevenlabs(
    text: str,
    api_key: str,
    audio_path: Path,
    voice_id: str,
    model_id: str,
    client: httpx.Client,
) -> List[WordTiming]:
    url = f"{ELEVENLABS_BASE}/{voice_id}/with-timestamps"
    resp = client.post(
        url,
        headers={"xi-api-key": api_key, "Content-Type": "application/json"},
        json={"text": text, "model_id": model_id},
        timeout=30.0,
    )
    resp.raise_for_status()
    data = resp.json()
    audio_b64 = data.get("audio_base64")
    if not audio_b64:
        raise ValueError("ElevenLabs response missing audio_base64.")
    audio_path.parent.mkdir(parents=True, exist_ok=True)
    audio_path.write_bytes(base64.b64decode(audio_b64))
    return alignment_to_words(data.get("alignment"))


async def _synthesize_edge_tts_async(text: str, audio_path: Path, voice: str) -> List[WordTiming]:
    import edge_tts  # Lazy import so missing optional package gives a clear error only when needed

    audio_path.parent.mkdir(parents=True, exist_ok=True)
    communicate = edge_tts.Communicate(text, voice)
    timings: List[WordTiming] = []
    with open(audio_path, "wb") as f:
        async for chunk in communicate.stream():
            ctype = chunk.get("type")
            if ctype == "audio":
                f.write(chunk["data"])
            elif ctype == "WordBoundary":
                # Edge-TTS offsets/durations are in 100-nanosecond ticks (10,000,000 ticks/sec)
                start = float(chunk["offset"]) / 10_000_000.0
                end = start + (float(chunk["duration"]) / 10_000_000.0)
                timings.append(WordTiming(str(chunk["text"]), start, end))
    return timings


def _synthesize_edge_tts(text: str, audio_path: Path, voice: str) -> List[WordTiming]:
    return asyncio.run(_synthesize_edge_tts_async(text, audio_path, voice))


def generate_voiceover(
    text: str,
    audio_path: Path,
    srt_path: Path,
    elevenlabs_api_key: str = "",
    elevenlabs_voice_id: str = DEFAULT_ELEVENLABS_VOICE_ID,
    elevenlabs_model: str = DEFAULT_ELEVENLABS_MODEL,
    edge_voice: str = DEFAULT_EDGE_VOICE,
    http_client: Optional[httpx.Client] = None,
    edge_runner: Optional[Callable[[str, Path, str], List[WordTiming]]] = None,
) -> VoiceResult:
    cleaned = text.strip()
    if not cleaned:
        raise ValueError("Narration text cannot be empty.")

    fallback_reason: Optional[str] = None
    provider_used = "edge_tts"
    timings: List[WordTiming] = []

    if elevenlabs_api_key.strip():
        close_client = http_client is None
        client = http_client or httpx.Client()
        try:
            timings = _synthesize_elevenlabs(
                cleaned,
                elevenlabs_api_key.strip(),
                audio_path,
                elevenlabs_voice_id,
                elevenlabs_model,
                client,
            )
            provider_used = "elevenlabs"
        except Exception as exc:
            fallback_reason = f"ElevenLabs failed ({exc}); switched to free Edge-TTS."
        finally:
            if close_client:
                client.close()
    else:
        fallback_reason = "No ElevenLabs key provided; using free Edge-TTS."

    if provider_used != "elevenlabs":
        runner = edge_runner or _synthesize_edge_tts
        timings = runner(cleaned, audio_path, edge_voice)

    probed = probe_audio_duration(audio_path)
    if probed and probed > 0:
        duration = probed
    elif timings:
        duration = max(0.5, timings[-1].end)
    else:
        duration = max(1.5, len(cleaned.split()) * 0.4)

    write_srt(timings, srt_path, fallback_text=cleaned, fallback_duration=duration)
    return VoiceResult(
        audio_path=audio_path,
        srt_path=srt_path,
        duration_sec=round(duration, 2),
        provider_used=provider_used,
        fallback_reason=fallback_reason,
        word_timings=timings,
    )
