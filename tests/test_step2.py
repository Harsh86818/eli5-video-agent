import json
import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

import app as app_module
from core import config, writer


SAMPLE_PLAN_JSON = json.dumps(
    {
        "title": "Why Apples Fall Down",
        "scenes": [
            {
                "scene_number": 1,
                "narration": "Long ago, a smart man named Isaac Newton saw an apple fall from a tree.",
                "on_screen_text": "Isaac Newton & The Apple",
                "needs_photo": True,
                "search_query": "Isaac Newton portrait",
                "visual_source_hint": "wikipedia",
            },
            {
                "scene_number": 2,
                "narration": "Earth has an invisible pull called gravity that hugs everything down!",
                "on_screen_text": "Gravity = Earth's Hug",
                "needs_photo": False,
                "search_query": "should be cleared",
                "visual_source_hint": "pexels",
            },
        ],
    }
)


class TestStep2WriterAndSettings(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_keys_file = config.KEYS_FILE
        config.KEYS_FILE = Path(self._tmp.name) / "keys.local.json"
        self.client = TestClient(app_module.app)

    def tearDown(self):
        config.KEYS_FILE = self._orig_keys_file
        self._tmp.cleanup()

    def test_private_keys_saved_and_never_exposed_raw(self):
        res = self.client.post(
            "/api/settings",
            json={"llm_provider": "gemini", "gemini_api_key": "AIzaSy-secret-key-9876"},
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["has_gemini_key"])
        self.assertEqual(data["gemini_masked"], "****9876")
        self.assertNotIn("AIzaSy-secret-key-9876", res.text)

    def test_eli5_prompt_includes_5yo_and_entity_rules(self):
        prompt = writer.build_eli5_prompt("Gravity is discovered by Isaac Newton.", 30)
        self.assertIn("5-year-old boy", prompt)
        self.assertIn("Isaac Newton", prompt)
        self.assertIn("needs_photo", prompt)
        self.assertIn("3 to 4", prompt)

    def test_parser_strips_fences_and_enforces_photo_consistency(self):
        fenced = f"```json\n{SAMPLE_PLAN_JSON}\n```"
        plan = writer.parse_script_plan(fenced)
        self.assertEqual(plan.title, "Why Apples Fall Down")
        self.assertEqual(len(plan.scenes), 2)
        # Scene 1 keeps photo
        self.assertTrue(plan.scenes[0].needs_photo)
        self.assertEqual(plan.scenes[0].visual_source_hint, "wikipedia")
        # Scene 2 had needs_photo=False -> query & hint auto-cleared
        self.assertFalse(plan.scenes[1].needs_photo)
        self.assertIsNone(plan.scenes[1].search_query)
        self.assertEqual(plan.scenes[1].visual_source_hint, "none")

    def test_empty_query_auto_flips_needs_photo_to_false(self):
        bad_scene = json.dumps(
            {
                "title": "Test",
                "scenes": [
                    {
                        "scene_number": 1,
                        "narration": "Simple idea.",
                        "on_screen_text": "Simple Idea",
                        "needs_photo": True,
                        "search_query": "   ",
                        "visual_source_hint": "pexels",
                    }
                ],
            }
        )
        plan = writer.parse_script_plan(bad_scene)
        self.assertFalse(plan.scenes[0].needs_photo)
        self.assertIsNone(plan.scenes[0].search_query)

    def test_gemini_request_structure_and_parsing(self):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            captured["api_key"] = request.headers.get("x-goog-api-key")
            captured["body"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                200,
                json={"candidates": [{"content": {"parts": [{"text": SAMPLE_PLAN_JSON}]}}]},
            )

        with httpx.Client(transport=httpx.MockTransport(handler)) as mock_client:
            plan = writer.generate_script_plan(
                input_text="Gravity is discovered by Isaac Newton.",
                target_length=30,
                provider="gemini",
                api_key="test-gemini-key",
                http_client=mock_client,
            )

        self.assertIn("gemini-3.5-flash-lite:generateContent", captured["url"])
        self.assertEqual(captured["api_key"], "test-gemini-key")
        self.assertEqual(
            captured["body"]["generationConfig"]["responseMimeType"], "application/json"
        )
        self.assertEqual(len(plan.scenes), 2)

    def test_groq_request_structure_and_parsing(self):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            captured["auth"] = request.headers.get("Authorization")
            captured["body"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": SAMPLE_PLAN_JSON}}]},
            )

        with httpx.Client(transport=httpx.MockTransport(handler)) as mock_client:
            plan = writer.generate_script_plan(
                input_text="Gravity is discovered by Isaac Newton.",
                target_length=60,
                provider="groq",
                api_key="test-groq-key",
                http_client=mock_client,
            )

        self.assertEqual(captured["url"], writer.GROQ_CHAT_URL)
        self.assertEqual(captured["auth"], "Bearer test-groq-key")
        self.assertEqual(captured["body"]["model"], config.DEFAULT_GROQ_MODEL)
        self.assertEqual(captured["body"]["response_format"], {"type": "json_object"})
        self.assertEqual(len(plan.scenes), 2)

    def test_missing_api_key_raises_clear_error(self):
        with self.assertRaises(ValueError):
            writer.generate_script_plan("Hello", 30, "gemini", "")


if __name__ == "__main__":
    unittest.main()
