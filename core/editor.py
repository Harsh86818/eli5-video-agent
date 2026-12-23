from dataclasses import dataclass
from pathlib import Path
import subprocess
from typing import List, Tuple

from core.visuals import canvas_size


@dataclass
class SceneAsset:
    scene_number: int
    image_path: Path
    audio_path: Path
    srt_path: Path
    duration_sec: float


def render_scene_clip(
    asset: SceneAsset,
    out_clip_path: Path,
    aspect_ratio: str = "16:9",
) -> Path:
    """Render one scene (image + subtle zoom + audio + burned-in SRT subtitles) into MP4."""
    w, h = canvas_size(aspect_ratio)
    fps = 24
    dur = max(1.0, asset.duration_sec)
    frames = max(fps, int(round(dur * fps)))

    # Subtle CPU-friendly Ken Burns zoom (1.0 -> 1.06) + burned-in subtitles.
    # Running ffmpeg with cwd=srt_path.parent avoids Windows drive-letter escaping bugs (C:\...).
    srt_name = asset.srt_path.name
    font_size = 22 if aspect_ratio == "16:9" else 20
    vf = (
        f"scale={w}:{h}:force_original_aspect_ratio=increase,"
        f"crop={w}:{h},"
        f"zoompan=z='min(zoom+0.0005,1.06)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
        f":d={frames}:s={w}x{h}:fps={fps},"
        f"subtitles='{srt_name}':force_style='FontName=DejaVu Sans,FontSize={font_size},"
        f"PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=2,Alignment=2,MarginV=36'"
    )

    out_clip_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-loop",
        "1",
        "-i",
        str(asset.image_path.resolve()),
        "-i",
        str(asset.audio_path.resolve()),
        "-vf",
        vf,
        "-t",
        f"{dur:.2f}",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-shortest",
        str(out_clip_path.resolve()),
    ]
    res = subprocess.run(
        cmd,
        cwd=str(asset.srt_path.resolve().parent),
        capture_output=True,
        text=True,
        timeout=120,
    )
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg scene {asset.scene_number} failed: {res.stderr[-400:]}")
    return out_clip_path


def concat_clips(clip_paths: List[Path], final_mp4_path: Path) -> Path:
    """Stitch all rendered scene MP4 clips into the final explainer video."""
    if not clip_paths:
        raise ValueError("No scene clips provided to stitch.")

    final_mp4_path.parent.mkdir(parents=True, exist_ok=True)
    list_file = final_mp4_path.parent / f"{final_mp4_path.stem}_concat.txt"
    lines = [f"file '{p.resolve().as_posix()}'" for p in clip_paths]
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    try:
        cmd = [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_file.resolve()),
            "-c",
            "copy",
            str(final_mp4_path.resolve()),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if res.returncode != 0:
            raise RuntimeError(f"FFmpeg concat failed: {res.stderr[-400:]}")
    finally:
        if list_file.exists():
            list_file.unlink()
    return final_mp4_path


def probe_video_streams(mp4_path: Path) -> Tuple[bool, bool]:
    """Verify final MP4 has valid video and audio streams using ffprobe."""
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(mp4_path),
        ],
        text=True,
        timeout=15,
    )
    streams = {line.strip() for line in out.splitlines() if line.strip()}
    return ("video" in streams, "audio" in streams)
