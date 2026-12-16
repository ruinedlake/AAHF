"""结算画面星级识别。

MAA 的 `Copilot` 任务不回报结算，所以执行结束后自己抓一张图来判断：
MAA 自带 `StageDrops-Stars-2/3.png` 模板，按 tasks.json 里的 ROI `[50, 270, 250, 100]`
（1280x720）做归一化互相关。依赖 Pillow 解码 PNG；没装就只存图、不判星。
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

try:
    from PIL import Image
except ImportError:  # pragma: no cover - 环境缺 Pillow 时降级
    Image = None  # type: ignore[assignment]

ROI = (50, 270, 250, 100)
BASE_WIDTH, BASE_HEIGHT = 1280, 720
TEMPLATES = {
    "StageDrops-Stars-3.png": 3,
    "StageDrops-Stars-Adverse.png": 3,
    "StageDrops-Stars-2.png": 2,
}
MIN_SCORE = 0.55
COARSE = 4


def available() -> bool:
    return Image is not None


def _gray_flat(image: Any, box: tuple[int, int, int, int] | None = None) -> list[int]:
    if box:
        image = image.crop(box)
    return list(image.convert("L").tobytes())


def _ncc(patch: list[int], template: list[int]) -> float:
    n = len(template)
    if n == 0 or len(patch) != n:
        return 0.0
    mp = sum(patch) / n
    mt = sum(template) / n
    num = dp = dt = 0.0
    for p, t in zip(patch, template):
        a = p - mp
        b = t - mt
        num += a * b
        dp += a * a
        dt += b * b
    if dp <= 0 or dt <= 0:
        return 0.0
    return num / math.sqrt(dp * dt)


def _downsample(image: Any, factor: int) -> Any:
    return image.resize((max(1, image.width // factor), max(1, image.height // factor)))


def _match_one(roi_img: Any, template_img: Any) -> tuple[float, tuple[int, int]]:
    """粗匹配：都缩到 1/4，模板在 ROI 内滑动。返回 (score, 最优左上角在 ROI 内的坐标)。"""
    roi_small = _downsample(roi_img, COARSE)
    tmpl_small = _downsample(template_img, COARSE)
    tw, th = tmpl_small.size
    rw, rh = roi_small.size
    tmpl_pixels = _gray_flat(tmpl_small)
    best_score, best_pos = 0.0, (0, 0)
    roi_gray = roi_small.convert("L").load()
    for y in range(0, max(1, rh - th + 1)):
        for x in range(0, max(1, rw - tw + 1)):
            patch = [roi_gray[x + i, y + j] for j in range(th) for i in range(tw)]
            score = _ncc(patch, tmpl_pixels)
            if score > best_score:
                best_score, best_pos = score, (x, y)
    return best_score, best_pos


def match_stars(png_bytes: bytes, template_dir: Path) -> tuple[int | None, float]:
    """返回 (星数, 分数)。识别失败返回 (None, 0)。"""
    if Image is None:
        return None, 0.0
    try:
        import io

        image = Image.open(io.BytesIO(png_bytes))
        image.load()
    except Exception:  # noqa: BLE001 - 坏图直接放弃
        return None, 0.0

    if image.size != (BASE_WIDTH, BASE_HEIGHT):
        image = image.resize((BASE_WIDTH, BASE_HEIGHT))
    roi_img = image.crop((ROI[0], ROI[1], ROI[0] + ROI[2], ROI[1] + ROI[3]))

    best_stars, best_score = None, 0.0
    for name, stars in TEMPLATES.items():
        path = Path(template_dir) / name
        if not path.is_file():
            continue
        with Image.open(path) as template:
            template.load()
            score, _ = _match_one(roi_img, template)
        if score > best_score:
            best_stars, best_score = stars, score
    if best_score < MIN_SCORE:
        return None, best_score
    return best_stars, best_score


def save_png(png_bytes: bytes, path: Path) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(png_bytes)
        return True
    except OSError:
        return False
