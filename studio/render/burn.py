"""Burning subtitles with FFmpeg's `subtitles` filter (S03 part E).

FFmpeg runs with `cwd=workdir` and the filter uses *relative* paths only
(`subtitles=subs.ass:fontsdir=fonts`), so Windows drive letters (`C:`) never need escaping.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from ..errors import StudioError
from ..fonts import FontFace
from . import fontcheck

ASS_NAME = "subs.ass"
FONTS_DIR = "fonts"


def prepare_fonts(faces: list[FontFace], workdir: Path) -> str:
    """Copy only the used font files into `workdir/fonts/` (a TTC is copied whole).
    Returns the fontsdir path relative to workdir ("fonts")."""
    dest = Path(workdir) / FONTS_DIR
    dest.mkdir(parents=True, exist_ok=True)
    copied: dict[str, str] = {}
    for f in faces:
        src = Path(f.path)
        key = os.path.normcase(str(src.resolve()))
        if key in copied:
            continue
        name = src.name
        n = 1
        while (dest / name).exists() and os.path.normcase(name) not in {os.path.normcase(v) for v in copied.values()}:
            n += 1
            name = f"{src.stem}_{n}{src.suffix}"
        if not (dest / name).exists():
            try:
                shutil.copyfile(src, dest / name)
            except OSError as exc:
                raise StudioError("font_not_found", f"폰트 파일을 복사하지 못했습니다: {src.as_posix()}: {exc}") from exc
        copied[key] = name
    return FONTS_DIR


def subtitle_filter(ass_name: str, fontsdir: str) -> str:
    """`subtitles=subs.ass:fontsdir=fonts` (relative names only)."""
    for part in (ass_name, fontsdir):
        if ":" in part or "\\" in part or "'" in part or part.startswith("/"):
            raise StudioError("invalid_params", f"자막 필터에는 작업 폴더 기준 상대경로만 씁니다: {part}")
    return f"subtitles={ass_name}:fontsdir={fontsdir}"


def write_ass(workdir: Path, ass_text: str, name: str = ASS_NAME) -> Path:
    p = Path(workdir) / name
    with open(p, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(ass_text)
    return p


def raise_on_font_problems(problems: list[dict]) -> None:
    errs = fontcheck.errors_of(problems)
    if not errs:
        return
    code = "glyph_missing" if any(p["type"] == "glyph_missing" for p in errs) else "font_fallback"
    msg = "; ".join(p["message"] for p in errs[:5])
    hint = ("글자를 지원하는 폰트로 스타일을 바꾸거나 해당 글자를 고치세요." if code == "glyph_missing"
            else "fonts 폴더의 폰트 파일과 스타일의 font/weight를 확인하세요(list_fonts).")
    raise StudioError(code, f"폰트가 지정한 대로 적용되지 않았습니다: {msg}", hint, problems=errs[:20])


# ------------------------------------------------------------------ shared preparation
def frame_size(project: dict) -> tuple[int, int]:
    probe = (project.get("source") or {}).get("probe") or {}
    w, h = int(probe.get("width") or 0), int(probe.get("height") or 0)
    if w <= 0 or h <= 0:
        raise StudioError("invalid_params", "원본 영상의 해상도를 알 수 없습니다(영상 스트림 없음?).")
    return w, h


def source_path(project: dict) -> Path:
    p = Path((project.get("source") or {}).get("path") or "")
    if not p.is_file():
        raise StudioError("input_not_found", f"원본 영상을 찾지 못했습니다: {p.as_posix()}",
                          "원본 파일이 이동·삭제되었는지 확인하세요.")
    return p


def prepare(project: dict, style, workdir: Path, *, settings=None, strict: bool = True) -> dict:
    """Load the subtitle document, check it, write `subs.ass` + `fonts/` into workdir.
    strict: rule errors (overlap, range...) and missing glyphs stop here (render).
    Returns {"doc", "faces", "ass_text", "warnings", "issues", "style_name"}."""
    from ..subtitles import ass, model

    doc = model.load_doc(project["id"])
    segs = doc.get("segments") or []
    w, h = frame_size(project)
    langs = list(project.get("subtitle_languages") or ["ko"])
    style_data = ass.load_style(style)
    warnings: list[str] = []
    issues = model.validate_segments(segs, model.source_duration(project))
    issues += ass.check_layout(segs, style_data, langs, w, h, settings=settings)
    errors = [i for i in issues if i["severity"] == "error"]
    if strict and errors:
        code = "glyph_missing" if all(e["type"] == "glyph_missing" for e in errors) else "subtitle_invalid"
        raise StudioError(code, f"자막 검사 오류 {len(errors)}건: " + "; ".join(e["message"] for e in errors[:5]),
                          "validate_subtitles로 문제 구간을 확인해 고친 뒤 다시 실행하세요.", issues=errors[:30])
    warnings += [i["message"] for i in issues if i["severity"] == "warning"][:30]
    ass_text, faces = ass.build_ass(segs, style_data, langs, w, h, settings=settings)
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    write_ass(workdir, ass_text)
    prepare_fonts(faces, workdir)
    return {"doc": doc, "faces": faces, "ass_text": ass_text, "warnings": warnings, "issues": issues,
            "style_name": style_data.get("name") or "style", "languages": langs}


def aligned_filter(start: float, ass_name: str = ASS_NAME, fontsdir: str = FONTS_DIR) -> str:
    """Input seeking (`-ss T` before `-i`) restarts timestamps at 0. Shift them back to source time
    for the subtitles filter, then restart at 0 for the output (method (b) of S03 part F)."""
    t = f"{float(start):.3f}"
    return f"setpts=PTS+{t}/TB,{subtitle_filter(ass_name, fontsdir)},setpts=PTS-STARTPTS"
