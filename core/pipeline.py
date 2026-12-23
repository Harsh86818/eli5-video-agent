import shutil
import tempfile
import threading
from pathlib import Path
from typing import List

from core import config, database, editor, visuals, voice, writer

# Local-first 1-at-a-time render lock so mid-range PC CPU never chokes
_RENDER_LOCK = threading.Lock()


def run_video_pipeline(job_id: str) -> None:
    """Execute full architecture flow: Writer -> Voice -> Smart Visuals -> FFmpeg -> Local Save."""
    with _RENDER_LOCK:
        job = database.get_job(job_id)
        if not job:
            return

        temp_dir = Path(tempfile.mkdtemp(prefix=f"eli5_{job_id}_"))
        try:
            keys = config.load_keys()
            provider = keys["llm_provider"]
            llm_key = keys["gemini_api_key"] if provider == "gemini" else keys["groq_api_key"]
            if not llm_key:
                raise ValueError(
                    f"Please add your free {provider.title()} API key in Settings before generating."
                )

            # 1. AI Writer (5-year-old boy script + entity check)
            database.update_job(
                job_id, status="processing", progress_step="Step 1/4: Writing 5-year-old story & scenes..."
            )
            plan = writer.generate_script_plan(
                input_text=job["input_text"],
                target_length=job["target_length"],
                provider=provider,  # type: ignore[arg-type]
                api_key=llm_key,
            )

            total = len(plan.scenes)
            clip_paths: List[Path] = []

            for idx, scene in enumerate(plan.scenes, start=1):
                # 2. Voice + Subtitles (ElevenLabs primary + Edge-TTS backup)
                database.update_job(
                    job_id,
                    progress_step=f"Step 2/4: Recording voice for scene {idx}/{total}...",
                )
                audio_path = temp_dir / f"scene_{idx}.mp3"
                srt_path = temp_dir / f"scene_{idx}.srt"
                voice_res = voice.generate_voiceover(
                    text=scene.narration,
                    audio_path=audio_path,
                    srt_path=srt_path,
                    elevenlabs_api_key=keys["elevenlabs_api_key"],
                )

                # 3. Smart Photo System (Meaning -> Wiki/Pexels -> Collage Vision -> Motion Fallback)
                database.update_job(
                    job_id,
                    progress_step=f"Step 3/4: Picking & checking visual for scene {idx}/{total}...",
                )
                img_path = temp_dir / f"scene_{idx}.jpg"
                collage_path = temp_dir / f"collage_{idx}.jpg"
                vis_res = visuals.resolve_scene_visual(
                    scene=scene,
                    out_image_path=img_path,
                    collage_path=collage_path,
                    aspect_ratio=job["aspect_ratio"],
                    gemini_api_key=keys["gemini_api_key"],
                    pexels_api_key=keys["pexels_api_key"],
                )

                # 4. Render individual scene clip
                database.update_job(
                    job_id,
                    progress_step=f"Step 4/4: Rendering scene {idx}/{total} ({vis_res.mode})...",
                )
                clip_path = temp_dir / f"clip_{idx}.mp4"
                editor.render_scene_clip(
                    editor.SceneAsset(
                        scene_number=idx,
                        image_path=vis_res.image_path,
                        audio_path=voice_res.audio_path,
                        srt_path=voice_res.srt_path,
                        duration_sec=voice_res.duration_sec,
                    ),
                    out_clip_path=clip_path,
                    aspect_ratio=job["aspect_ratio"],
                )
                clip_paths.append(clip_path)

            # 5. Stitch final MP4 into user's local outputs/ folder
            database.update_job(job_id, progress_step="Finishing: Stitching final MP4 video...")
            config.ensure_dirs()
            final_mp4 = config.OUTPUTS_DIR / f"{job_id}.mp4"
            editor.concat_clips(clip_paths, final_mp4)

            database.update_job(
                job_id,
                status="done",
                progress_step=f"Done! Video ready ({plan.title})",
                output_path=f"/outputs/{final_mp4.name}",
            )
        except Exception as exc:
            database.update_job(
                job_id,
                status="failed",
                progress_step="Failed — click Retry after fixing the issue",
                error_message=str(exc),
            )
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
