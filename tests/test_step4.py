import io
import json
import tempfile
import unittest
from pathlib import Path

import httpx
from PIL import Image

from core import visuals
from core.writer import Scene


def _make_png_bytes(color: tuple[int, int, int], size=(640, 480)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


class TestStep4VisualsSystem(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_idea_only_scene_renders_motion_card_without_network(self):
        scene = Scene(
            scene_number=2,
            narration="Gravity is Earth's invisible hug.",
            on_screen_text="Gravity = Earth's Hug",
            needs_photo=False,
        )
        out = self.tmp_dir / "scene2.jpg"
        res = visuals.resolve_scene_visual(
            scene=scene,
            out_image_path=out,
            collage_path=self.tmp_dir / "unused.jpg",
            aspect_ratio="9:16",
        )
        self.assertEqual(res.mode, "motion_graphics")
        self.assertTrue(out.exists())
        with Image.open(out) as im:
            self.assertEqual(im.size, (720, 1280))

    def test_wiki_plus_pexels_collage_and_vision_pick(self):
        wiki_img = _make_png_bytes((200, 40, 40), (800, 600))
        pexels_img = _make_png_bytes((40, 180, 90), (800, 600))
        vision_calls = {"count": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if "wikipedia.org/w/api.php" in url:
                return httpx.Response(
                    200,
                    json={
                        "query": {
                            "pages": {
                                "1": {
                                    "title": "Isaac Newton",
                                    "thumbnail": {"source": "https://img.test/newton.png"},
                                }
                            }
                        }
                    },
                )
            if "api.pexels.com/v1/search" in url:
                return httpx.Response(
                    200,
                    json={
                        "photos": [
                            {"alt": "Red apple", "src": {"large": "https://img.test/apple.png"}}
                        ]
                    },
                )
            if url == "https://img.test/newton.png":
                return httpx.Response(200, content=wiki_img)
            if url == "https://img.test/apple.png":
                return httpx.Response(200, content=pexels_img)
            if "generateContent" in url:
                vision_calls["count"] += 1
                return httpx.Response(
                    200,
                    json={"candidates": [{"content": {"parts": [{"text": '{"choice": 1}'}]}}]},
                )
            return httpx.Response(404)

        scene = Scene(
            scene_number=1,
            narration="Isaac Newton saw an apple fall.",
            on_screen_text="Isaac Newton",
            needs_photo=True,
            search_query="Isaac Newton portrait",
            visual_source_hint="wikipedia",
        )
        out = self.tmp_dir / "scene1.jpg"
        collage = self.tmp_dir / "collage1.jpg"

        with httpx.Client(transport=httpx.MockTransport(handler)) as mock_client:
            res = visuals.resolve_scene_visual(
                scene=scene,
                out_image_path=out,
                collage_path=collage,
                aspect_ratio="16:9",
                gemini_api_key="test-gemini-key",
                pexels_api_key="test-pexels-key",
                http_client=mock_client,
            )

        self.assertEqual(res.mode, "photo")
        self.assertEqual(res.source, "wikipedia")
        self.assertEqual(vision_calls["count"], 1)  # Strictly 1 collage call!
        self.assertTrue(collage.exists())
        with Image.open(out) as im:
            self.assertEqual(im.size, (1280, 720))

    def test_vision_none_falls_back_to_motion_graphics(self):
        wiki_img = _make_png_bytes((90, 90, 200), (640, 480))

        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if "wikipedia.org/w/api.php" in url:
                return httpx.Response(
                    200,
                    json={
                        "query": {
                            "pages": {
                                "1": {
                                    "title": "Random",
                                    "thumbnail": {"source": "https://img.test/wrong.png"},
                                }
                            }
                        }
                    },
                )
            if url == "https://img.test/wrong.png":
                return httpx.Response(200, content=wiki_img)
            if "generateContent" in url:
                return httpx.Response(
                    200,
                    json={"candidates": [{"content": {"parts": [{"text": '{"choice": 0}'}]}}]},
                )
            return httpx.Response(404)

        scene = Scene(
            scene_number=3,
            narration="Time moves forward.",
            on_screen_text="Time Moves Forward",
            needs_photo=True,
            search_query="time clock",
            visual_source_hint="wikipedia",
        )
        out = self.tmp_dir / "scene3.jpg"
        with httpx.Client(transport=httpx.MockTransport(handler)) as mock_client:
            res = visuals.resolve_scene_visual(
                scene=scene,
                out_image_path=out,
                collage_path=self.tmp_dir / "collage3.jpg",
                aspect_ratio="16:9",
                gemini_api_key="test-gemini-key",
                http_client=mock_client,
            )

        self.assertEqual(res.mode, "motion_graphics")
        self.assertIn("NONE", res.reason)
        self.assertTrue(out.exists())


if __name__ == "__main__":
    unittest.main()
