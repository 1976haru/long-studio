"""Export a small import kit that references the source video."""

import os
import shutil
from datetime import datetime
from tempfile import TemporaryDirectory

from .. import fonts, paths, projects
from ..errors import StudioError
from ..settings import load_settings
from ..subtitles import ass, model, srt

HOW_TO = """1. CapCut에서 새 프로젝트를 만들고 source_video.txt의 영상을 가져옵니다.
2. 자막 파일 가져오기로 합본 SRT를 추가합니다. 언어별 트랙을 쓰려면 각 언어의 SRT를 따로 가져옵니다.
3. 자막 스타일 일괄 적용에서 fonts_needed.txt의 폰트를 선택합니다.
4. 영상과 글자를 확인하고 내보냅니다.

메뉴 이름은 CapCut 버전에 따라 다를 수 있습니다.
"""


def style_name(project):
    if project["kind"] == "short":
        return "short_vertical_ko_en"
    return "lesson_ko_roman_en" if "roman" in project["subtitle_languages"] else "lesson_ko_en"


def font_list(project, settings):
    style = ass.load_style(style_name(project))
    all_faces = fonts.get_index(settings)
    lines = style["lines"]
    specs = [lines[lang] if lang in lines else lines["*"] for lang in project["subtitle_languages"]]
    specs.extend([style["key"], style["note"]])
    system = [f for f in all_faces if f.source in ("system", "user")]
    report = []
    seen = set()
    for spec in specs:
        family, weight, italic = spec["font"], spec["weight"], spec.get("italic", False)
        if (family, weight, italic) in seen:
            continue
        seen.add((family, weight, italic))
        try:
            face = fonts.resolve(family, weight, italic, faces=all_faces)
            path = face.path
        except StudioError as exc:
            if exc.code != "font_not_found":
                raise
            path = "파일 미확인"
        installed = any(family.casefold() in {name.casefold() for name in f.names()}
                        and f.weight == fonts.weight_value(weight) and f.italic == italic for f in system)
        report.append(f"{family} / {weight}{' Italic' if italic else ''} / {path} / "
                      + ("Windows 설치됨" if installed else "Windows 미확인. INSTALL_FONTS_FOR_CAPCUT.bat 실행"))
    return "\n".join(report) + "\n"


def export(project_id):
    settings = load_settings()
    project = projects.load_raw(project_id, settings)
    source = paths.resolve_input(project["source"]["path"], settings)
    doc = model.load_doc(project_id)
    languages = project["subtitle_languages"]
    folder = paths.resolve_output_dir(project_id, settings)
    out = paths.unique_path(folder, f"capcut_kit_{datetime.now():%Y%m%d_%H%M%S_%f}")
    basename = paths.safe_name(source.stem) or "source"
    with TemporaryDirectory(prefix=".kit-part-", dir=folder) as work:
        from pathlib import Path

        stage = Path(work) / "kit"
        stage.mkdir()
        for group in [[lang] for lang in languages] + ([languages] if len(languages) > 1 else []):
            srt.write_srt(doc["segments"], group, stage / f"{basename}.{ '_'.join(group)}.srt")
        for item in reversed(project.get("outputs", [])):
            if item["type"] != "thumbnail":
                continue
            try:
                thumbnail = paths.resolve_input(item["path"], settings)
            except StudioError:
                continue
            if thumbnail.is_file():
                shutil.copy2(thumbnail, stage / ("thumbnail" + thumbnail.suffix))
                break
        (stage / "fonts_needed.txt").write_text(font_list(project, settings), encoding="utf-8")
        (stage / "source_video.txt").write_text(str(source) + "\n", encoding="utf-8")
        (stage / "HOW_TO_KO.txt").write_text(HOW_TO, encoding="utf-8")
        filenames = sorted(p.name for p in stage.iterdir())
        os.rename(stage, out)
    projects.add_output(project_id, "kit", out, settings=settings)
    return {"ok": True, "folder": str(out), "files": filenames}
