"""Does this FFmpeg's libass draw one box around the whole event (ASS BorderStyle 4)?

libass 0.17 paints, for BorderStyle 4, a single rectangle (BackColour, padded by Outline) around all
lines of an event; older libass falls back to a plain outline. We find out once by rendering a
two-line drawing (no fonts needed) and checking a pixel that only the event-wide box covers.
Measured: docs/evidence/S03-fix1.md. Cached per FFmpeg path + size + mtime in memory and in
`<data_root>/cache/libass.json`.
"""

from __future__ import annotations

import subprocess
import tempfile
import time
from pathlib import Path

from .. import ffmpeg as ff

from ..logging_setup import get_logger
from ..settings import Settings, load_settings, read_json, write_json_atomic

log = get_logger("render.boxcaps")

W, H = 200, 100
# two drawn lines: 100x10 at (20,20) and 20x10 below it; BorderStyle 4 fills their bounding box.
PROBE_ASS = """[Script Info]
ScriptType: v4.00+
PlayResX: 200
PlayResY: 100

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, \
Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, \
MarginV, Encoding
Style: P,Arial,20,&H00FFFFFF,&H00FFFFFF,&HFF000000,&H000000FF,0,0,0,0,100,100,0,0,4,6,0,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:05.00,P,,0,0,0,,{\\pos(20,20)\\p1}m 0 0 l 100 0 100 10 0 10{\\p0}\\N{\\p1}m 0 0 l 20 0 20 10 0 10
"""
# Inside the event box but outside both drawings (right of the short second line).
PROBE_POINT = (100, 38)

_memo: dict[tuple, bool] = {}


def _key(ffmpeg: Path) -> tuple:
    try:
        st = ffmpeg.stat()
        return (str(ffmpeg), st.st_size, st.st_mtime)
    except OSError:
        return (str(ffmpeg), 0, 0.0)


def _cache_file(settings: Settings) -> Path:
    return settings.cache_dir / "libass.json"


def probe(ffmpeg: Path) -> bool:
    """Render the probe once. True if the pixel at PROBE_POINT is the red event box."""
    with tempfile.TemporaryDirectory(prefix="ls_bs4_") as tmp:
        (Path(tmp) / "probe.ass").write_text(PROBE_ASS, encoding="utf-8", newline="\n")
        cp = ff.run_quick([str(ffmpeg), "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                           "-i", f"color=c=black:s={W}x{H}:d=0.1", "-vf", "subtitles=probe.ass",
                           "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
                          timeout=20, cwd=Path(tmp))
    raw = cp.stdout or b""
    if cp.returncode != 0 or len(raw) < W * H * 3:
        log.warning("BorderStyle 4 probe failed (rc %s): %s", cp.returncode,
                    (cp.stderr or b"").decode("utf-8", "replace")[-300:])
        return False
    x, y = PROBE_POINT
    i = (y * W + x) * 3
    r, g, b = raw[i], raw[i + 1], raw[i + 2]
    return r > 200 and g < 60 and b < 60


def event_box_supported(settings: Settings | None = None, force: bool = False) -> bool | None:
    """True/False once known; None when FFmpeg is not available (nothing can render then)."""
    s = settings or load_settings()
    pair = ff.discover_ffmpeg(s)
    if not pair:
        return None
    key = _key(pair[0])
    if not force and key in _memo:
        return _memo[key]
    cache = _cache_file(s)
    if not force and cache.exists():
        try:
            c = read_json(cache)
            if [c.get("ffmpeg"), c.get("size"), c.get("mtime")] == list(key) and "border_style_4" in c:
                _memo[key] = bool(c["border_style_4"])
                return _memo[key]
        except (OSError, ValueError):
            log.warning("unreadable %s", cache, exc_info=True)
    try:
        ok = probe(pair[0])
    except (OSError, subprocess.TimeoutExpired):
        log.warning("BorderStyle 4 probe could not run", exc_info=True)
        ok = False
    _memo[key] = ok
    try:
        write_json_atomic(cache, {"ffmpeg": key[0], "size": key[1], "mtime": key[2], "border_style_4": ok,
                                  "checked_at": time.time()})
    except OSError:
        log.warning("could not write %s", cache, exc_info=True)
    return ok
