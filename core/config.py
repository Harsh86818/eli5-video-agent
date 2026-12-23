import json
import os
from pathlib import Path
from typing import Dict

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
OUTPUTS_DIR = BASE_DIR / "outputs"
DB_PATH = DATA_DIR / "history.db"
KEYS_FILE = DATA_DIR / "keys.local.json"

MAX_INPUT_WORDS = 500
MAX_INPUT_CHARS = 5000  # Blocks sneaky 1-word spam with no spaces
VALID_ASPECT_RATIOS = ("16:9", "9:16")
VALID_LENGTHS = (30, 60)

# Verified official model IDs (ai.google.dev/docs/models & console.groq.com/docs)
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_GROQ_MODEL = "llama-3.3-70b-versatile"

KEY_NAMES = (
    "llm_provider",
    "gemini_api_key",
    "groq_api_key",
    "elevenlabs_api_key",
    "pexels_api_key",
)


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)


def load_keys(keys_file: Path | None = None) -> Dict[str, str]:
    path = keys_file or KEYS_FILE
    ensure_dirs()
    stored: Dict[str, str] = {}
    if path.exists():
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            stored = {}

    keys: Dict[str, str] = {}
    for name in KEY_NAMES:
        env_val = os.getenv(name.upper(), "").strip()
        file_val = str(stored.get(name, "")).strip()
        keys[name] = env_val or file_val

    if keys["llm_provider"] not in ("gemini", "groq"):
        keys["llm_provider"] = "gemini"
    return keys


def save_keys(updates: Dict[str, str | None], keys_file: Path | None = None) -> Dict[str, str]:
    path = keys_file or KEYS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    current = load_keys(keys_file=path)
    for name in KEY_NAMES:
        if name in updates and updates[name] is not None:
            val = str(updates[name]).strip()
            if val and not val.startswith("****"):
                current[name] = val
            elif val == "":
                current[name] = ""

    if current["llm_provider"] not in ("gemini", "groq"):
        current["llm_provider"] = "gemini"

    path.write_text(json.dumps(current, indent=2), encoding="utf-8")
    return current


def mask_key(val: str) -> str:
    if not val:
        return ""
    return "****" if len(val) <= 8 else f"****{val[-4:]}"


def get_public_key_status(keys_file: Path | None = None) -> Dict[str, object]:
    keys = load_keys(keys_file=keys_file)
    return {
        "llm_provider": keys["llm_provider"],
        "has_gemini_key": bool(keys["gemini_api_key"]),
        "has_groq_key": bool(keys["groq_api_key"]),
        "has_elevenlabs_key": bool(keys["elevenlabs_api_key"]),
        "has_pexels_key": bool(keys["pexels_api_key"]),
        "gemini_masked": mask_key(keys["gemini_api_key"]),
        "groq_masked": mask_key(keys["groq_api_key"]),
        "elevenlabs_masked": mask_key(keys["elevenlabs_api_key"]),
        "pexels_masked": mask_key(keys["pexels_api_key"]),
    }
