import subprocess
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import app as app_module
from core import editor, visuals, voice


class TestStep5EditorAndUI(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.client = TestClient(app_module.app)

    def tearDown(self):
        self._tmp.cleanup()

    def _make_audio(self, path: Path, duration: float = 1.5) -> None:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=24000:cl=mono",
                "-t",
                str(duration),
                "-q:a",
                "9",
                str(path),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def test_browser_ui_serves_with_500_word_limit(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        self.assertIn("ELI5 Explainer Video Agent", res.text)
        self.assertIn("0 / 500 words", res.text)
        self.assertIn("API Keys Settings", res.text)

    def test_real_ffmpeg_two_scene_mp4_build_and_ffprobe_verify(self):
        clips = []
        for idx, title in enumerate(["Isaac Newton & Apple", "Gravity = Earth's Hug"], start=1):
            img_path = self.tmp_dir / f"scene_{idx}.jpg"
            aud_path = self.tmp_dir / f"scene_{idx}.mp3"
            srt_path = self.tmp_dir / f"scene_{idx}.srt"
            clip_path = self.tmp_dir / f"clip_{idx}.mp4"

            visuals.render_motion_card(title, img_path, aspect_ratio="16:9", scene_number=idx)
            self._make_audio(aud_path, duration=1.5)
            voice.write_srt(
                [voice.WordTiming(title, 0.0, 1.4)],
                srt_path,
            )

            editor.render_scene_clip(
                editor.SceneAsset(
                    scene_number=idx,
                    image_path=img_path,
                    audio_path=aud_path,
                    srt_path=srt_path,
                    duration_sec=1.5,
                ),
                out_clip_path=clip_path,
                aspect_ratio="16:9",
            )
            clips.append(clip_path)

        final_mp4 = self.tmp_dir / "final_explainer.mp4"
        editor.concat_clips(clips, final_mp4)

        self.assertTrue(final_mp4.exists())
        self.assertGreater(final_mp4.stat().st_size, 5000)
        has_video, has_audio = editor.probe_video_streams(final_mp4)
        self.assertTrue(has_video)
        self.assertTrue(has_audio)


if __name__ == "__main__":
    unittest.main()
