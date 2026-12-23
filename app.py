from contextlib import asynccontextmanager
import os
from pathlib import Path
import shutil
from typing import Literal, Optional

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from core import config, database, pipeline
from core.config import MAX_INPUT_CHARS, MAX_INPUT_WORDS

STATIC_DIR = Path(__file__).resolve().parent / "static"


class CreateJobRequest(BaseModel):
    input_text: str = Field(..., description="Paragraph to explain like a 5-year-old")
    aspect_ratio: Literal["16:9", "9:16"] = "16:9"
    target_length: Literal[30, 60] = 60

    @field_validator("input_text")
    @classmethod
    def validate_input_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Input text cannot be empty.")
        if len(cleaned) > MAX_INPUT_CHARS:
            raise ValueError(
                f"Input is too long ({len(cleaned)} characters). Max allowed is {MAX_INPUT_CHARS} characters."
            )
        words = cleaned.split()
        if len(words) > MAX_INPUT_WORDS:
            raise ValueError(
                f"Input has {len(words)} words. Max allowed is {MAX_INPUT_WORDS} words."
            )
        return cleaned


class SettingsUpdateRequest(BaseModel):
    llm_provider: Optional[Literal["gemini", "groq"]] = None
    gemini_api_key: Optional[str] = None
    groq_api_key: Optional[str] = None
    elevenlabs_api_key: Optional[str] = None
    pexels_api_key: Optional[str] = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    config.ensure_dirs()
    database.init_db()
    yield


app = FastAPI(title="ELI5 Explainer Video Agent", lifespan=lifespan)

config.ensure_dirs()
app.mount("/outputs", StaticFiles(directory=str(config.OUTPUTS_DIR)), name="outputs")


def _should_auto_run() -> bool:
    return os.getenv("ELI5_DISABLE_BG_WORKER", "0") != "1"


@app.get("/")
def serve_ui():
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="UI not found.")
    return FileResponse(str(index_file))


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "ffmpeg_installed": shutil.which("ffmpeg") is not None,
        "max_words": MAX_INPUT_WORDS,
        "max_chars": MAX_INPUT_CHARS,
    }


@app.get("/api/settings")
def get_settings():
    return config.get_public_key_status()


@app.post("/api/settings")
def update_settings(req: SettingsUpdateRequest):
    config.save_keys(req.model_dump(exclude_none=True))
    return config.get_public_key_status()


@app.post("/api/jobs", status_code=201)
def create_job(req: CreateJobRequest, background_tasks: BackgroundTasks):
    word_count = len(req.input_text.split())
    job = database.create_job(
        input_text=req.input_text,
        word_count=word_count,
        aspect_ratio=req.aspect_ratio,
        target_length=req.target_length,
    )
    if _should_auto_run():
        background_tasks.add_task(pipeline.run_video_pipeline, job["id"])
    return job


@app.get("/api/jobs")
def list_jobs():
    return {"jobs": database.list_jobs()}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    job = database.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job


@app.post("/api/jobs/{job_id}/retry")
def retry_job(job_id: str, background_tasks: BackgroundTasks):
    try:
        job = database.retry_job(job_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    if _should_auto_run():
        background_tasks.add_task(pipeline.run_video_pipeline, job["id"])
    return job
