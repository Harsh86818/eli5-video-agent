import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.config import DB_PATH, ensure_dirs


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect(db_path: Optional[Path] = None) -> sqlite3.Connection:
    path = db_path or DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Optional[Path] = None) -> None:
    ensure_dirs()
    with _connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                input_text TEXT NOT NULL,
                word_count INTEGER NOT NULL,
                aspect_ratio TEXT NOT NULL,
                target_length INTEGER NOT NULL,
                status TEXT NOT NULL,
                progress_step TEXT NOT NULL,
                output_path TEXT,
                error_message TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )


def create_job(
    input_text: str,
    word_count: int,
    aspect_ratio: str,
    target_length: int,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    job_id = uuid.uuid4().hex[:10]
    now = _utc_now()
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO jobs (
                id, input_text, word_count, aspect_ratio, target_length,
                status, progress_step, output_path, error_message, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job_id,
                input_text,
                word_count,
                aspect_ratio,
                target_length,
                "queued",
                "Waiting to start",
                None,
                None,
                now,
                now,
            ),
        )
    return get_job(job_id, db_path=db_path)  # type: ignore[return-value]


def get_job(job_id: str, db_path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    with _connect(db_path) as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return dict(row) if row else None


def list_jobs(limit: int = 50, db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def update_job(
    job_id: str,
    *,
    status: Optional[str] = None,
    progress_step: Optional[str] = None,
    output_path: Optional[str] = None,
    error_message: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> Optional[Dict[str, Any]]:
    fields: Dict[str, Any] = {"updated_at": _utc_now()}
    if status is not None:
        fields["status"] = status
    if progress_step is not None:
        fields["progress_step"] = progress_step
    if output_path is not None:
        fields["output_path"] = output_path
    if error_message is not None:
        fields["error_message"] = error_message

    set_clause = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [job_id]
    with _connect(db_path) as conn:
        conn.execute(f"UPDATE jobs SET {set_clause} WHERE id = ?", values)
    return get_job(job_id, db_path=db_path)


def retry_job(job_id: str, db_path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    job = get_job(job_id, db_path=db_path)
    if not job:
        return None
    if job["status"] != "failed":
        raise ValueError("Only failed jobs can be retried.")
    with _connect(db_path) as conn:
        conn.execute(
            """
            UPDATE jobs
            SET status = ?, progress_step = ?, error_message = NULL, updated_at = ?
            WHERE id = ?
            """,
            ("queued", "Retrying from start", _utc_now(), job_id),
        )
    return get_job(job_id, db_path=db_path)
