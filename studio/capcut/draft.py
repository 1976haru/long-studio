"""Write new drafts only, with explicit version and process checks."""

import argparse
import os
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from .. import ffmpeg, paths
from ..errors import StudioError
from ..settings import load_settings, read_json, update_settings
from . import detect


def require_ready(report, *, smoke=False):
    if report["running"] is not False:
        raise StudioError("capcut_running", "CapCut 종료 상태를 확인할 수 없습니다.", "CapCut을 닫고 다시 시도하세요.")
    if not report["drafts_root"]:
        raise StudioError("capcut_not_found", "CapCut 초안 폴더를 찾지 못했습니다.")
    if report["draft_write"] == "blocked":
        raise StudioError("capcut_unsupported", report["reasons"][0])
    if not smoke and report["draft_write"] != "enabled":
        raise StudioError("capcut_draft_disabled", report["reasons"][0],
                          "CAPCUT_DRAFT_TEST.bat으로 현재 버전을 확인하세요.")


def write_new(root, name, source, segments, languages, info):
    try:
        import pycapcut as cap
    except (ImportError, OSError) as exc:
        raise StudioError("capcut_unsupported", "초안 라이브러리를 사용할 수 없습니다.",
                          "requirements-capcut.txt를 설치하세요.") from exc

    def timerange(start, end):
        return cap.Timerange(round(start * 1_000_000), round((end - start) * 1_000_000))

    with TemporaryDirectory(prefix=".ls-draft-part-", dir=root) as folder:
        stage = Path(folder)
        unfinished = stage / name
        try:
            script = cap.DraftFolder(str(stage)).create_draft(name, info["width"], info["height"],
                                                              fps=round(info["fps"] or 30))
            script.add_track(cap.TrackType.video)
            material = cap.VideoMaterial(str(source))
            script.add_segment(cap.VideoSegment(material, cap.Timerange(0, material.duration)))
            for language in languages:
                script.add_track(cap.TrackType.text, language)
                for segment in segments:
                    text = segment["text"].get(language)
                    if segment.get("kind", "dialogue") == "dialogue" and text:
                        script.add_segment(cap.TextSegment(text, timerange(segment["start"], segment["end"])),
                                           track_name=language)
            script.save()
            for filename in ("draft_content.json", "draft_meta_info.json"):
                if not isinstance(read_json(unfinished / filename), dict):
                    raise ValueError(f"Invalid {filename}")
        except (OSError, ValueError, TypeError, RuntimeError) as exc:
            raise StudioError("capcut_unsupported", f"CapCut 초안 생성 실패: {exc}") from exc
        target = root / name
        if target.exists():
            raise StudioError("capcut_unsupported", "같은 이름의 초안 폴더가 이미 있습니다.")
        if detect.running() is not False:
            raise StudioError("capcut_running", "CapCut이 실행 중이거나 종료 상태를 확인할 수 없습니다.")
        os.rename(unfinished, target)
    return target


def draft_name(title):
    return f"LS_{paths.safe_name(title)}_{datetime.now():%Y%m%d_%H%M%S}_{uuid4().hex[:8]}"


def smoke(settings):
    report = detect.check(settings)
    require_ready(report, smoke=True)
    exe, probe = ffmpeg.require_ffmpeg(settings)
    source = settings.cache_dir / f"{draft_name('SMOKE')}.mp4"
    partial = source.with_suffix(".part.mp4")
    try:
        cp = ffmpeg.run_quick([str(exe), "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=10",
                              "-c:v", "libx264", "-pix_fmt", "yuv420p", str(partial)], timeout=25)
        if cp.returncode:
            raise StudioError("ffmpeg_failed", cp.stderr.decode("utf-8", "replace")[-500:])
        info = ffmpeg.probe(partial, probe)
        if abs(info["duration"] - 10) > .1:
            raise StudioError("ffmpeg_failed", "스모크 원본 길이가 10초가 아닙니다.")
        os.replace(partial, source)
    finally:
        partial.unlink(missing_ok=True)
    segments = [{"start": start, "end": start + 1.5, "text": {"en": text}}
                for start, text in zip((.25, 2.5, 5, 7.5),
                                       ("Long Studio test", "Subtitle one", "Subtitle two", "Subtitle three"))]
    return write_new(Path(report["drafts_root"]), draft_name("SMOKE"), source, segments, ["en"], info)


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--smoke", action="store_true")
    group.add_argument("--enable", action="store_true")
    group.add_argument("--disable", action="store_true")
    args = parser.parse_args()
    settings = load_settings()
    try:
        if args.smoke:
            target = smoke(settings)
            print(f"Draft: {target}")
            print("Open CapCut and check that the draft opens, plays and shows text. Then run CAPCUT_DRAFT_ENABLE.bat.")
        else:
            config = dict(settings.get("capcut"))
            if args.enable:
                report = detect.check(settings)
                if not report["app_version"] or report["draft_write"] == "blocked":
                    raise StudioError("capcut_unsupported", "설치 버전 또는 평문 초안을 확인할 수 없습니다.")
                if input("Did the test draft open and play correctly? [y/N] ").strip().lower() != "y":
                    return 1
                config["verified_app_version"] = report["app_version"]
            config["draft_write_enabled"] = args.enable
            update_settings({"capcut": config})
            print("Draft writing " + ("enabled." if args.enable else "disabled."))
    except StudioError as exc:
        print(f"{exc.code}: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
