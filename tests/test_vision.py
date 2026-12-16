import io
import unittest
from pathlib import Path

from copilot import vision

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "tools" / "MAA" / "resource" / "template" / "Battle" / "StageDrops"


@unittest.skipUnless(vision.available(), "没有 Pillow，跳过图像识别测试")
@unittest.skipUnless(TEMPLATES.is_dir(), "缺少 MAA 模板")
class StarMatchTest(unittest.TestCase):
    def _screenshot(self, template_name: str):
        from PIL import Image

        background = Image.new("RGB", (1280, 720), (20, 20, 25))
        with Image.open(TEMPLATES / template_name) as template:
            background.paste(template.convert("RGB"), (vision.ROI[0] + 18, vision.ROI[1] + 14))
        buffer = io.BytesIO()
        background.save(buffer, format="PNG")
        return buffer.getvalue()

    def test_three_stars(self):
        stars, score = vision.match_stars(self._screenshot("StageDrops-Stars-3.png"), TEMPLATES)
        self.assertEqual(stars, 3)
        self.assertGreater(score, 0.8)

    def test_two_stars(self):
        stars, score = vision.match_stars(self._screenshot("StageDrops-Stars-2.png"), TEMPLATES)
        self.assertEqual(stars, 2)
        self.assertGreater(score, 0.8)

    def test_blank_screen_is_unknown(self):
        from PIL import Image

        buffer = io.BytesIO()
        Image.new("RGB", (1280, 720), (18, 18, 18)).save(buffer, format="PNG")
        stars, score = vision.match_stars(buffer.getvalue(), TEMPLATES)
        self.assertIsNone(stars)
        self.assertLess(score, vision.MIN_SCORE)


if __name__ == "__main__":
    unittest.main()
