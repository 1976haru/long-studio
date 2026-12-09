"""Frame candidates for thumbnails (`suggest_frames`, S02 part D)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from ..errors import StudioError
from ..settings import Settings
from .render import extract_frame

PER_FRAME_TIMEOUT = 5.0
BUDGET = 25.0
THUMB_W = 480
COLUMNS = 4


def candidate_times(duration: float, count: int, skip_start: float) -> list[float]:
    end = max(0.0, duration - 1.0)
    start = min(max(0.0, skip_start), end)
    if count <= 1 or end <= start:
        return [round(start, 2)]
    step = (end - start) / (count - 1)
    return [round(start + i * step, 2) for i in range(count)]


def score(img) -> dict[str, Any]:
    """Sharpness (variance after edge detection) + exposure (distance from 0.45 mean luminance)."""
    from PIL import ImageFilter, ImageStat

    gray = img.convert("L")
    mean = ImageStat.Stat(gray).mean[0] / 255.0
    edges = gray.filter(ImageFilter.FIND_EDGES)
    var = ImageStat.Stat(edges).var[0]
    sharp = var / (var + 400.0)  # 0..1
    exposure = abs(mean - 0.45)
    excluded = mean < 0.06 or mean > 0.94
    total = 0.0 if excluded else round(sharp - 1.2 * exposure, 4)
    return {"score": total, "sharpness": round(sharp, 4), "luminance": round(mean, 3), "excluded": excluded}


def mmss(t: float) -> str:
    t = int(t)
    return f"{t // 60:02d}:{t % 60:02d}"


def contact_sheet(items: list[dict], cols: int = COLUMNS):
    """4 columns; under each frame `mm:ss` and its rank."""
    from PIL import Image, ImageDraw, ImageFont

    tw = THUMB_W // 2
    first = items[0]["image"]
    th = round(first.height * tw / first.width)
    label_h = 26
    rows = (len(items) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (tw + 8) + 8, rows * (th + label_h + 8) + 8), (24, 24, 24))
    d = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.load_default(size=18)
    except TypeError:  # very old Pillow
        font = ImageFont.load_default()
    for i, it in enumerate(items):
        r, c = divmod(i, cols)
        x, y = 8 + c * (tw + 8), 8 + r * (th + label_h + 8)
        sheet.paste(it["image"].resize((tw, th)), (x, y))
        rank = f"#{it['rank']}" if it.get("rank") else "x"
        d.text((x + 4, y + th + 3), f"{mmss(it['time'])}  {rank}", fill=(230, 230, 230), font=font)
    return sheet


def suggest(src: Path, duration: float, count: int, skip_start: float, settings: Settings | None) -> dict[str, Any]:
    if not 1 <= count <= 48:
        raise StudioError("invalid_params", "count는 1~48이어야 합니다.")
    times = candidate_times(duration, count, skip_start)
    warnings: list[str] = []
    items: list[dict] = []
    t0 = time.monotonic()
    i = 0
    while i < len(times):
        if i == 2:  # estimate the whole run from the first two frames
            per = (time.monotonic() - t0) / 2
            if per * len(times) > BUDGET:
                keep = max(2, int(BUDGET / max(per, 0.01)) - 1)
                warnings.append(f"프레임 추출이 느려 {len(times)}개 중 {keep}개만 확인합니다.")
                rest = [x for x in candidate_times(duration, keep, skip_start) if x > times[1]]
                times = times[:2] + rest[:keep - 2]
                if i >= len(times):
                    break
        if time.monotonic() - t0 > BUDGET:
            warnings.append(f"25초 제한으로 {len(items)}개만 확인했습니다.")
            break
        img = extract_frame(src, times[i], settings, width=THUMB_W, timeout=PER_FRAME_TIMEOUT)
        items.append({"time": times[i], "image": img, **score(img)})
        i += 1
    ranked = sorted((it for it in items if not it["excluded"]), key=lambda it: -it["score"])
    for r, it in enumerate(ranked, 1):
        it["rank"] = r
    return {"items": items, "warnings": warnings, "elapsed_sec": round(time.monotonic() - t0, 2)}
