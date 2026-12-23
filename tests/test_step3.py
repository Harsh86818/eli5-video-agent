import base64
import subprocess
import tempfile
import unittest
from pathlib import Path

import httpx

from core import voice


class TestStep3VoiceEngine(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _make_real_silent_mp3(self, path: Path, duration_sec: float = 2.0) -> None:
        """Create a real 2s silent MP3 using ffmpeg so ffprobe duration check is tested for real."""
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=24000:cl=mono",
                "-t",
                str(duration_sec),
                "-q:a",
                "9",
                str(path),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def test_alignment_to_words_groups_characters(self):
        alignment = {
            "characters": list("Hi boy"),
            "character_start_times_seconds": [0.0, 0.1, 0.2, 0.3, 0.4, 0.5],
            "character_end_times_seconds": [0.1, 0.2, 0.3, 0.4, 0.5, 0.65],
        }
        words = voice.alignment_to_words(alignment)
        self.assertEqual(len(words), 2)
        self.assertEqual(words[0].word, "Hi")
        self.assertAlmostEqual(words[0].start, 0.0)
        self.assertAlmostEqual(words[0].end, 0.2)
        self.assertEqual(words[1].word, "boy")
        self.assertAlmostEqual(words[1].start, 0.3)
        self.assertAlmostEqual(words[1].end, 0.65)

    def test_elevenlabs_primary_success_and_real_ffprobe_duration(self):
        sample_mp3 = self.tmp_dir / "sample.mp3"
        self._make_real_silent_mp3(sample_mp3, duration_sec=2.0)
        mp3_b64 = base64.b64encode(sample_mp3.read_bytes()).decode("ascii")

        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            captured["key"] = request.headers.get("xi-api-key")
            return httpx.Response(
                200,
                json={
                    "audio_base64": mp3_b64,
                    "alignment": {
                        "characters": list("Apples fall down"),
                        "character_start_times_seconds": [i * 0.1 for i in range(16)],
                        "character_end_times_seconds": [(i + 1) * 0.1 for i in range(16)],
                    },
                },
            )

        out_mp3 = self.tmp_dir / "out.mp3"
        out_srt = self.tmp_dir / "out.srt"
        with httpx.Client(transport=httpx.MockTransport(handler)) as mock_client:
            res = voice.generate_voiceover(
                text="Apples fall down",
                audio_path=out_mp3,
                srt_path=out_srt,
                elevenlabs_api_key="el-test-key",
                http_client=mock_client,
            )

        self.assertEqual(res.provider_used, "elevenlabs")
        self.assertIsNone(res.fallback_reason)
        self.assertIn("/with-timestamps", captured["url"])
        self.assertEqual(captured["key"], "el-test-key")
        self.assertTrue(out_mp3.exists())
        self.assertAlmostEqual(res.duration_sec, 2.0, delta=0.2)
        self.assertIn("Apples fall down", out_srt.read_text(encoding="utf-8"))

    def test_automatic_fallback_to_edge_tts_when_elevenlabs_quota_exhausted(self):
        def failing_elevenlabs(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(429, json={"detail": "Quota exceeded"})

        def fake_edge_tts(text: str, audio_path: Path, _voice: str):
            self._make_real_silent_mp3(audio_path, duration_sec=1.5)
            return [
                voice.WordTiming("Gravity", 0.0, 0.7),
                voice.WordTiming("pulls", 0.7, 1.4),
            ]

        out_mp3 = self.tmp_dir / "fallback.mp3"
        out_srt = self.tmp_dir / "fallback.srt"
        with httpx.Client(transport=httpx.MockTransport(failing_elevenlabs)) as mock_client:
            res = voice.generate_voiceover(
                text="Gravity pulls",
                audio_path=out_mp3,
                srt_path=out_srt,
                elevenlabs_api_key="el-exhausted-key",
                http_client=mock_client,
                edge_runner=fake_edge_tts,
            )

        self.assertEqual(res.provider_used, "edge_tts")
        self.assertIn("ElevenLabs failed", res.fallback_reason or "")
        self.assertAlmostEqual(res.duration_sec, 1.5, delta=0.2)
        srt_text = out_srt.read_text(encoding="utf-8")
        self.assertIn("00:00:00,000 --> 00:00:01,400", srt_text)
        self.assertIn("Gravity pulls", srt_text)

    def test_uses_edge_tts_directly_when_no_elevenlabs_key(self):
        def fake_edge_tts(text: str, audio_path: Path, _voice: str):
            audio_path.write_bytes(b"fake")
            return [voice.WordTiming("Hello", 0.0, 0.9)]

        out_mp3 = self.tmp_dir / "no_key.mp3"
        out_srt = self.tmp_dir / "no_key.srt"
        res = voice.generate_voiceover(
            text="Hello",
            audio_path=out_mp3,
            srt_path=out_srt,
            elevenlabs_api_key="",
            edge_runner=fake_edge_tts,
        )
        self.assertEqual(res.provider_used, "edge_tts")
        self.assertIn("No ElevenLabs key", res.fallback_reason or "")
        self.assertAlmostEqual(res.duration_sec, 0.9, delta=0.05)


if __name__ == "__main__":
    unittest.main()
