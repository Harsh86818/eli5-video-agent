import base64
from dataclasses import dataclass
import io
import json
from pathlib import Path
import textwrap
from typing import List, Optional, Tuple

import httpx
from PIL import Image, ImageDraw, ImageFont

from core.config import DEFAULT_GEMINI_MODEL
from core.writer import GEMINI_API_BASE, Scene

# Official APIs:
# Pexels:    https://www.pexels.com/api/documentation/
# Wikipedia: https://en.wikipedia.org/w/api.php (MediaWiki Action API - pageimages)
PEXELS_SEARCH_URL = "https://api.pexels.com/v1/search"
WIKIPEDIA_API_URL = "https://en.wikipedia.org/w/api.php"
WIKI_USER_AGENT = "ELI5ExplainerAgent/1.0 (open-source educational demo)"

# Soft, kid-friendly high-contrast palettes for motion-graphics fallback cards
CARD_PALETTES = (
    ((22, 33, 62), (15, 52, 96), (233, 69, 96)),      # Deep Navy + Coral accent
    ((20, 45, 56), (34, 87, 122), (87, 204, 153)),    # Ocean Teal + Mint accent
    ((44, 27, 71), (81, 45, 109), (255, 195, 0)),     # Royal Indigo + Sunny Yellow
    ((35, 41, 49), (57, 62, 70), (0, 173, 181)),      # Slate + Cyan accent
)


@dataclass
class PhotoCandidate:
    url: str
    source: str
    label: str
    image: Image.Image


@dataclass
class VisualResult:
    image_path: Path
    mode: str                 # "photo" or "motion_graphics"
    source: str               # "wikipedia", "pexels", or "motion_graphics"
    reason: str


def canvas_size(aspect_ratio: str) -> Tuple[int, int]:
    return (1280, 720) if aspect_ratio == "16:9" else (720, 1280)


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _cover_crop(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    """Resize and center-crop without stretching or squashing."""
    rgb = img.convert("RGB")
    src_w, src_h = rgb.size
    scale = max(target_w / src_w, target_h / src_h)
    new_w, new_h = int(round(src_w * scale)), int(round(src_h * scale))
    resized = rgb.resize((new_w, new_h), Image.Resampling.LANCZOS)
    left = (new_w - target_w) // 2
    top = (new_h - target_h) // 2
    return resized.crop((left, top, left + target_w, top + target_h))


def render_motion_card(
    on_screen_text: str,
    out_path: Path,
    aspect_ratio: str = "16:9",
    scene_number: int = 1,
) -> Path:
    """Create a clean, vibrant motion-graphics card for idea-only or fallback scenes."""
    w, h = canvas_size(aspect_ratio)
    bg_top, bg_bot, accent = CARD_PALETTES[(scene_number - 1) % len(CARD_PALETTES)]
    img = Image.new("RGB", (w, h), bg_top)
    draw = ImageDraw.Draw(img)

    # Vertical gradient bands (fast on CPU)
    steps = 36
    band_h = max(1, h // steps)
    for i in range(steps):
        t = i / max(1, steps - 1)
        col = tuple(int(bg_top[c] + (bg_bot[c] - bg_top[c]) * t) for c in range(3))
        draw.rectangle([0, i * band_h, w, (i + 1) * band_h + 2], fill=col)

    # Subtle decorative geometric circles
    draw.ellipse([-w // 6, -h // 6, w // 3, h // 3], fill=bg_bot)
    draw.ellipse([w - w // 3, h - h // 3, w + w // 6, h + h // 6], fill=bg_top)

    # Center card frame
    pad_x = int(w * 0.08)
    pad_y = int(h * 0.20)
    draw.rounded_rectangle(
        [pad_x, pad_y, w - pad_x, h - pad_y],
        radius=36,
        fill=(18, 22, 34),
        outline=accent,
        width=5,
    )

    # Scene badge
    badge_font = _load_font(26 if aspect_ratio == "16:9" else 30)
    badge_text = f"IDEA #{scene_number}"
    draw.rounded_rectangle([pad_x + 36, pad_y + 32, pad_x + 210, pad_y + 78], radius=22, fill=accent)
    draw.text((pad_x + 56, pad_y + 42), badge_text, fill=(15, 18, 28), font=badge_font)

    # Main punchy text
    title_font = _load_font(56 if aspect_ratio == "16:9" else 54)
    wrap_chars = 22 if aspect_ratio == "16:9" else 14
    wrapped = textwrap.wrap(on_screen_text.strip(), width=wrap_chars)[:4]
    line_h = 72
    total_h = len(wrapped) * line_h
    start_y = (h - total_h) // 2 + 16
    for idx, line in enumerate(wrapped):
        bbox = draw.textbbox((0, 0), line, font=title_font)
        tw = bbox[2] - bbox[0]
        draw.text(((w - tw) // 2, start_y + idx * line_h), line, fill=(248, 250, 252), font=title_font)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="JPEG", quality=92)
    return out_path


def search_wikipedia_images(query: str, client: httpx.Client, limit: int = 3) -> List[Tuple[str, str]]:
    """Fetch free Wikipedia page thumbnail URLs matching query."""
    try:
        resp = client.get(
            WIKIPEDIA_API_URL,
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": query,
                "gsrnamespace": 0,
                "gsrlimit": limit,
                "prop": "pageimages",
                "piprop": "thumbnail",
                "pithumbsize": 1000,
                "format": "json",
            },
            headers={"User-Agent": WIKI_USER_AGENT},
            timeout=15.0,
        )
        resp.raise_for_status()
        pages = resp.json().get("query", {}).get("pages", {})
        results: List[Tuple[str, str]] = []
        for page in pages.values():
            thumb = (page.get("thumbnail") or {}).get("source")
            if thumb:
                results.append((thumb, str(page.get("title", query))))
        return results
    except Exception:
        return []


def search_pexels_images(
    query: str, pexels_api_key: str, aspect_ratio: str, client: httpx.Client, limit: int = 3
) -> List[Tuple[str, str]]:
    """Fetch free stock photos from Pexels matching query and orientation."""
    if not pexels_api_key.strip():
        return []
    orientation = "landscape" if aspect_ratio == "16:9" else "portrait"
    try:
        resp = client.get(
            PEXELS_SEARCH_URL,
            params={"query": query, "orientation": orientation, "per_page": limit},
            headers={"Authorization": pexels_api_key.strip()},
            timeout=15.0,
        )
        resp.raise_for_status()
        photos = resp.json().get("photos", [])
        results: List[Tuple[str, str]] = []
        for p in photos:
            src = (p.get("src") or {}).get("large") or (p.get("src") or {}).get("medium")
            if src:
                results.append((src, str(p.get("alt") or query)))
        return results
    except Exception:
        return []


def _download_candidates(
    raw_items: List[Tuple[str, str, str]], client: httpx.Client, max_items: int = 4
) -> List[PhotoCandidate]:
    candidates: List[PhotoCandidate] = []
    seen_urls = set()
    for url, source, label in raw_items:
        if len(candidates) >= max_items or url in seen_urls:
            continue
        seen_urls.add(url)
        try:
            resp = client.get(url, headers={"User-Agent": WIKI_USER_AGENT}, timeout=15.0)
            resp.raise_for_status()
            img = Image.open(io.BytesIO(resp.content)).convert("RGB")
            if img.width < 200 or img.height < 200:
                continue
            candidates.append(PhotoCandidate(url=url, source=source, label=label, image=img))
        except Exception:
            continue
    return candidates


def build_numbered_collage(candidates: List[PhotoCandidate], out_path: Path) -> Path:
    """Stitch up to 4 candidates into 1 numbered 2x2 collage JPEG (saves 4x Vision API calls)."""
    tile_w, tile_h = 400, 300
    collage = Image.new("RGB", (tile_w * 2, tile_h * 2), (20, 20, 24))
    draw = ImageDraw.Draw(collage)
    font = _load_font(36)

    for idx, cand in enumerate(candidates[:4]):
        row, col = divmod(idx, 2)
        x0, y0 = col * tile_w, row * tile_h
        tile = _cover_crop(cand.image, tile_w, tile_h)
        collage.paste(tile, (x0, y0))
        # High-contrast number badge [1]..[4]
        draw.rounded_rectangle([x0 + 12, y0 + 12, x0 + 72, y0 + 66], radius=12, fill=(255, 214, 10))
        draw.text((x0 + 30, y0 + 18), str(idx + 1), fill=(15, 15, 20), font=font)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    collage.save(out_path, format="JPEG", quality=85)
    return out_path


def judge_collage_with_vision(
    collage_path: Path,
    scene: Scene,
    num_candidates: int,
    gemini_api_key: str,
    client: httpx.Client,
    model: str = DEFAULT_GEMINI_MODEL,
) -> Optional[int]:
    """Send 1 collage image to Gemini Vision. Returns 1..N or None if no photo matches."""
    if not gemini_api_key.strip():
        return None

    img_b64 = base64.b64encode(collage_path.read_bytes()).decode("ascii")
    prompt = (
        f"You are judging photos for a kids' explainer video scene.\n"
        f"Scene narration: {scene.narration}\n"
        f"Intended subject: {scene.search_query}\n"
        f"This collage has {num_candidates} numbered photos (1 to {num_candidates}).\n"
        "Pick the ONE number that most accurately matches the scene's meaning.\n"
        "If NONE of the photos accurately match, return 0.\n"
        'Return ONLY JSON: {"choice": 0}'
    )
    url = f"{GEMINI_API_BASE}/{model}:generateContent"
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": "image/jpeg", "data": img_b64}},
                ]
            }
        ],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    try:
        resp = client.post(
            url,
            headers={"x-goog-api-key": gemini_api_key.strip(), "Content-Type": "application/json"},
            json=payload,
            timeout=30.0,
        )
        resp.raise_for_status()
        raw_text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
        choice = int(json.loads(raw_text).get("choice", 0))
        return choice if 1 <= choice <= num_candidates else None
    except Exception:
        return None


def resolve_scene_visual(
    scene: Scene,
    out_image_path: Path,
    collage_path: Path,
    aspect_ratio: str = "16:9",
    gemini_api_key: str = "",
    pexels_api_key: str = "",
    http_client: Optional[httpx.Client] = None,
) -> VisualResult:
    """Director's Sahi Photo System: Meaning Check -> Wiki+Pexels -> 1 Collage Vision -> Motion Fallback."""
    if not scene.needs_photo or not scene.search_query:
        render_motion_card(scene.on_screen_text, out_image_path, aspect_ratio, scene.scene_number)
        return VisualResult(
            image_path=out_image_path,
            mode="motion_graphics",
            source="motion_graphics",
            reason="Idea-only scene (needs_photo=False); rendered motion-graphics card.",
        )

    close_client = http_client is None
    client = http_client or httpx.Client()
    try:
        raw_items: List[Tuple[str, str, str]] = []
        if scene.visual_source_hint == "wikipedia":
            for u, lbl in search_wikipedia_images(scene.search_query, client, limit=3):
                raw_items.append((u, "wikipedia", lbl))
            for u, lbl in search_pexels_images(scene.search_query, pexels_api_key, aspect_ratio, client, limit=2):
                raw_items.append((u, "pexels", lbl))
        else:
            for u, lbl in search_pexels_images(scene.search_query, pexels_api_key, aspect_ratio, client, limit=3):
                raw_items.append((u, "pexels", lbl))
            for u, lbl in search_wikipedia_images(scene.search_query, client, limit=2):
                raw_items.append((u, "wikipedia", lbl))

        candidates = _download_candidates(raw_items, client, max_items=4)
        if not candidates:
            render_motion_card(scene.on_screen_text, out_image_path, aspect_ratio, scene.scene_number)
            return VisualResult(
                image_path=out_image_path,
                mode="motion_graphics",
                source="motion_graphics",
                reason="No usable photos found; fell back to motion-graphics card.",
            )

        if not gemini_api_key.strip():
            render_motion_card(scene.on_screen_text, out_image_path, aspect_ratio, scene.scene_number)
            return VisualResult(
                image_path=out_image_path,
                mode="motion_graphics",
                source="motion_graphics",
                reason="No Gemini Vision key to verify accuracy; fell back safely to motion-graphics card.",
            )

        build_numbered_collage(candidates, collage_path)
        winner_idx = judge_collage_with_vision(
            collage_path, scene, len(candidates), gemini_api_key, client
        )
        if winner_idx is None:
            render_motion_card(scene.on_screen_text, out_image_path, aspect_ratio, scene.scene_number)
            return VisualResult(
                image_path=out_image_path,
                mode="motion_graphics",
                source="motion_graphics",
                reason="AI Vision judged no photo accurate (NONE); fell back to motion-graphics card.",
            )

        winner = candidates[winner_idx - 1]
        w, h = canvas_size(aspect_ratio)
        final_img = _cover_crop(winner.image, w, h)
        out_image_path.parent.mkdir(parents=True, exist_ok=True)
        final_img.save(out_image_path, format="JPEG", quality=92)
        return VisualResult(
            image_path=out_image_path,
            mode="photo",
            source=winner.source,
            reason=f"AI Vision picked photo #{winner_idx} from {winner.source} ({winner.label}).",
        )
    finally:
        if close_client:
            client.close()
