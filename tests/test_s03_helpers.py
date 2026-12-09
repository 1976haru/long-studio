"""Shared helpers for the S03 tests (no tests in this module).

Test fonts (tests/fixtures/s03/fonts, OFL): "StudioTest Sans" Regular/Bold (ASCII + 2350 Hangul)
and "LatinOnly Test" (ASCII only). Tests use the `s03_test` style below instead of the real
templates, so they run on machines without Pretendard (CI).
"""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
from pathlib import Path

from conftest import FFMPEG_PAIR, IS_WINDOWS

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "s03"
TEST_FONTS = FIXTURES / "fonts"

TEST_STYLE = {
    "schema": "subtitle_style.v1",
    "name": "s03_test",
    "description": "test style with the StudioTest Sans fixture fonts",
    "ref_height": 1080,
    "lines": {
        "ko": {"font": "StudioTest Sans", "weight": "Bold", "size": 64, "color": "#FFFFFF",
               "outline": 4, "outline_color": "#000000", "shadow": 1, "shadow_color": "#00000080"},
        "roman": {"font": "StudioTest Sans", "weight": "Regular", "italic": True, "size": 36, "color": "#CFE8FF",
                  "outline": 3, "outline_color": "#000000", "shadow": 0},
        "en": {"font": "StudioTest Sans", "weight": "Regular", "size": 42, "color": "#FFE27A",
               "outline": 3, "outline_color": "#000000", "shadow": 0},
        "*": {"font": "StudioTest Sans", "weight": "Regular", "size": 42, "color": "#FFFFFF",
              "outline": 3, "outline_color": "#000000", "shadow": 0},
    },
    "dialogue": {"align": "bottom", "margin_v": 56, "margin_h": 96, "max_lines_per_language": 2,
                 "box": {"enabled": False, "color": "#000000", "opacity": 0.5, "padding": 16}},
    "key": {"align": "top", "margin_v": 48, "margin_h": 96, "font": "StudioTest Sans", "weight": "Bold",
            "size": 54, "color": "#111111", "sub_size": 34,
            "box": {"enabled": True, "color": "#FFE27A", "opacity": 1.0, "padding": 20}},
    "note": {"align": "top", "margin_v": 48, "margin_h": 96, "font": "StudioTest Sans", "weight": "Regular",
             "size": 36, "color": "#FFFFFF", "box": {"enabled": True, "color": "#000000", "opacity": 0.55,
                                                       "padding": 14}},
}


def style_with(**changes) -> dict:
    st = copy.deepcopy(TEST_STYLE)
    st.update(changes)
    return st


def install_test_fonts(env) -> None:
    for f in TEST_FONTS.glob("*.otf"):
        shutil.copy(f, env.fonts / f.name)


def use_test_style(env, monkeypatch, styles: list[dict] | None = None) -> Path:
    """Fonts into the env font dir + a templates folder holding the test style(s)."""
    from studio.subtitles import ass

    install_test_fonts(env)
    d = env.root / "templates_subtitle"
    d.mkdir(exist_ok=True)
    for st in styles or [TEST_STYLE]:
        (d / f"{st['name']}.json").write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(ass, "style_dir", lambda: d)
    return d


def fake_project(env, *, duration: float = 60.0, width: int = 1920, height: int = 1080,
                 langs=("ko", "en"), pid: str = "20261210_s03_test", acodec: str = "aac") -> dict:
    """A project without probing (no FFmpeg needed). The source file is a dummy."""
    s = env.settings()
    src = env.inbox / "가짜 원본 (1).mp4"
    src.write_bytes(b"\0" * 16)
    d = s.projects_dir / pid
    (d / "work").mkdir(parents=True, exist_ok=True)
    (d / "out").mkdir(exist_ok=True)
    proj = {"schema": "project.v1", "id": pid, "name": "S03 테스트", "kind": "lesson",
            "created_at": "2026-12-10T00:00:00+09:00",
            "source": {"path": src.as_posix(), "probe": {"duration": duration, "width": width, "height": height,
                                                        "fps": 30.0, "vcodec": "h264", "acodec": acodec,
                                                        "has_audio": True, "size": 16}},
            "spoken_language": "ko", "subtitle_languages": list(langs), "glossary": [], "outputs": []}
    (d / "project.json").write_text(json.dumps(proj, ensure_ascii=False), encoding="utf-8")
    return proj


def run_ff(args: list[str], cwd: Path, timeout: float = 300) -> subprocess.CompletedProcess:
    assert FFMPEG_PAIR, "ffmpeg required"
    cp = subprocess.run([str(FFMPEG_PAIR[0]), "-hide_banner", "-loglevel", "error", "-y", *args], cwd=str(cwd),
                        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                        creationflags=0x08000000 if IS_WINDOWS else 0)
    assert cp.returncode == 0, cp.stderr.decode("utf-8", "replace")
    return cp


def make_video(path: Path, seconds: float, *, size: str = "640x360", color: str | None = None,
               audio: str | None = "aac", rate: int = 30) -> Path:
    """lavfi video: a flat colour (sync tests) or testsrc2; audio aac / mp3 / None."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    vsrc = f"color=c={color}:size={size}:rate={rate}" if color else f"testsrc2=size={size}:rate={rate}"
    args = ["-f", "lavfi", "-i", vsrc]
    if audio:
        args += ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000"]
    args += ["-t", f"{seconds}", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    if audio == "aac":
        args += ["-c:a", "aac", "-b:a", "96k"]
    elif audio == "mp3":
        args += ["-c:a", "libmp3lame", "-b:a", "96k"]
    if audio:
        args += ["-shortest"]
    run_ff([*args, path.name], cwd=path.parent)
    return path


def real_project(env, video: Path, langs=("ko", "en"), name: str = "S03 실제 (테스트)") -> dict:
    from studio import projects

    return projects.create(str(video), name, "lesson", "ko", list(langs))
