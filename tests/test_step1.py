import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import app as app_module
from core import database


class TestStep1Backend(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_db_path = database.DB_PATH
        self._orig_bg = os.environ.get("ELI5_DISABLE_BG_WORKER")
        os.environ["ELI5_DISABLE_BG_WORKER"] = "1"
        database.DB_PATH = Path(self._tmp.name) / "test_history.db"
        database.init_db()
        self.client = TestClient(app_module.app)

    def tearDown(self):
        database.DB_PATH = self._orig_db_path
        if self._orig_bg is None:
            os.environ.pop("ELI5_DISABLE_BG_WORKER", None)
        else:
            os.environ["ELI5_DISABLE_BG_WORKER"] = self._orig_bg
        self._tmp.cleanup()

    def test_health_check(self):
        res = self.client.get("/api/health")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["max_words"], 500)
        self.assertTrue(data["ffmpeg_installed"])

    def test_accepts_exactly_500_words(self):
        text_500 = " ".join(["apple"] * 500)
        res = self.client.post(
            "/api/jobs",
            json={"input_text": text_500, "aspect_ratio": "9:16", "target_length": 30},
        )
        self.assertEqual(res.status_code, 201)
        job = res.json()
        self.assertEqual(job["word_count"], 500)
        self.assertEqual(job["aspect_ratio"], "9:16")
        self.assertEqual(job["target_length"], 30)
        self.assertEqual(job["status"], "queued")

    def test_blocks_501_words(self):
        text_501 = " ".join(["apple"] * 501)
        res = self.client.post("/api/jobs", json={"input_text": text_501})
        self.assertEqual(res.status_code, 422)
        self.assertIn("500 words", res.text)

    def test_blocks_empty_text(self):
        res = self.client.post("/api/jobs", json={"input_text": "   "})
        self.assertEqual(res.status_code, 422)

    def test_blocks_sneaky_single_word_spam(self):
        spam = "a" * 6000
        res = self.client.post("/api/jobs", json={"input_text": spam})
        self.assertEqual(res.status_code, 422)
        self.assertIn("5000 characters", res.text)

    def test_blocks_invalid_aspect_ratio(self):
        res = self.client.post(
            "/api/jobs",
            json={"input_text": "Gravity pulls apples down.", "aspect_ratio": "4:3"},
        )
        self.assertEqual(res.status_code, 422)

    def test_history_and_one_click_retry(self):
        res = self.client.post(
            "/api/jobs", json={"input_text": "Gravity is discovered by Isaac Newton."}
        )
        self.assertEqual(res.status_code, 201)
        job_id = res.json()["id"]

        bad_retry = self.client.post(f"/api/jobs/{job_id}/retry")
        self.assertEqual(bad_retry.status_code, 400)

        database.update_job(job_id, status="failed", error_message="Network dropped")
        ok_retry = self.client.post(f"/api/jobs/{job_id}/retry")
        self.assertEqual(ok_retry.status_code, 200)
        retried = ok_retry.json()
        self.assertEqual(retried["status"], "queued")
        self.assertIsNone(retried["error_message"])

        hist = self.client.get("/api/jobs").json()["jobs"]
        self.assertEqual(len(hist), 1)
        self.assertEqual(hist[0]["id"], job_id)


if __name__ == "__main__":
    unittest.main()
