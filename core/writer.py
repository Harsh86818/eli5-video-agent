import json
import re
from typing import List, Literal, Optional

import httpx
from pydantic import BaseModel, Field, model_validator

from core.config import DEFAULT_GEMINI_MODEL, DEFAULT_GROQ_MODEL

# Official REST endpoints:
# Gemini: https://ai.google.dev/api/generate-content
# Groq:   https://console.groq.com/docs/structured-outputs
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"


class Scene(BaseModel):
    scene_number: int = Field(..., ge=1)
    narration: str = Field(..., min_length=1)
    on_screen_text: str = Field(..., min_length=1)
    needs_photo: bool
    search_query: Optional[str] = None
    visual_source_hint: Literal["wikipedia", "pexels", "none"] = "none"

    @model_validator(mode="after")
    def enforce_photo_consistency(self) -> "Scene":
        query = (self.search_query or "").strip()
        if not self.needs_photo or not query:
            self.needs_photo = False
            self.search_query = None
            self.visual_source_hint = "none"
        else:
            self.search_query = query
            if self.visual_source_hint == "none":
                self.visual_source_hint = "pexels"
        return self


class ScriptPlan(BaseModel):
    title: str = Field(..., min_length=1)
    scenes: List[Scene] = Field(..., min_length=1)


def build_eli5_prompt(input_text: str, target_length: int) -> str:
    scene_count = "3 to 4" if target_length == 30 else "5 to 7"
    return (
        "You are an expert kids' science & story explainer.\n"
        "Explain the user's text as if talking to a curious 5-year-old boy: "
        "use tiny everyday words, fun simple examples, and zero hard jargon.\n\n"
        f"Target video length: ~{target_length} seconds ({scene_count} short scenes).\n\n"
        "VISUAL ENTITY RULE (VERY IMPORTANT):\n"
        "- For each scene, read the meaning and ignore filler/helping words (like 'is', 'the', 'was').\n"
        "- Decide if there is a real, visible person, place, or physical object to show.\n"
        "- Example: If the text says 'gravity is discovered by Isaac Newton', 'gravity' is an invisible idea "
        "(cannot be photographed), while 'Isaac Newton' is a real person -> set needs_photo=true, "
        "search_query='Isaac Newton portrait', visual_source_hint='wikipedia'.\n"
        "- If a scene is purely an abstract idea with no clear real object/person, set needs_photo=false, "
        "search_query=null, visual_source_hint='none' (we will show animated motion-graphics text instead).\n"
        "- Use visual_source_hint='wikipedia' for famous/historical people, landmarks, or science diagrams; "
        "use 'pexels' for everyday objects/nature (like 'red apple falling').\n\n"
        "Return ONLY valid JSON matching this exact shape:\n"
        "{\n"
        '  "title": "Short fun title",\n'
        '  "scenes": [\n'
        "    {\n"
        '      "scene_number": 1,\n'
        '      "narration": "Simple 1-2 sentence spoken line for a 5-year-old boy.",\n'
        '      "on_screen_text": "3-6 punchy words for screen",\n'
        '      "needs_photo": true,\n'
        '      "search_query": "Isaac Newton portrait",\n'
        '      "visual_source_hint": "wikipedia"\n'
        "    }\n"
        "  ]\n"
        "}\n\n"
        f"USER TEXT:\n{input_text}"
    )


def parse_script_plan(raw_text: str) -> ScriptPlan:
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError(f"AI returned invalid JSON: {exc}") from exc
    return ScriptPlan.model_validate(data)


def _call_gemini(prompt: str, api_key: str, model: str, client: httpx.Client) -> str:
    url = f"{GEMINI_API_BASE}/{model}:generateContent"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    resp = client.post(
        url,
        headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
        json=payload,
        timeout=30.0,
    )
    resp.raise_for_status()
    body = resp.json()
    try:
        return body["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError) as exc:
        raise ValueError("Unexpected Gemini response format.") from exc


def _call_groq(prompt: str, api_key: str, model: str, client: httpx.Client) -> str:
    payload = {
        "model": model,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "Return strictly valid JSON only."},
            {"role": "user", "content": prompt},
        ],
    }
    resp = client.post(
        GROQ_CHAT_URL,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json=payload,
        timeout=30.0,
    )
    resp.raise_for_status()
    body = resp.json()
    try:
        return body["choices"][0]["message"]["content"]
    except (KeyError, IndexError) as exc:
        raise ValueError("Unexpected Groq response format.") from exc


def generate_script_plan(
    input_text: str,
    target_length: int,
    provider: Literal["gemini", "groq"],
    api_key: str,
    model: Optional[str] = None,
    http_client: Optional[httpx.Client] = None,
) -> ScriptPlan:
    if not api_key.strip():
        raise ValueError(f"Missing API key for provider '{provider}'.")

    prompt = build_eli5_prompt(input_text, target_length)
    close_client = http_client is None
    client = http_client or httpx.Client()
    try:
        if provider == "gemini":
            raw = _call_gemini(prompt, api_key, model or DEFAULT_GEMINI_MODEL, client)
        elif provider == "groq":
            raw = _call_groq(prompt, api_key, model or DEFAULT_GROQ_MODEL, client)
        else:
            raise ValueError(f"Unsupported LLM provider: {provider}")
    finally:
        if close_client:
            client.close()

    return parse_script_plan(raw)
