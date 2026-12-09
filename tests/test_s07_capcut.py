from pathlib import Path

import pytest

from studio import projects
from studio.capcut import detect, draft, fonts_install
from studio.errors import StudioError
from studio.settings import write_json_atomic
from studio.subtitles import model, srt
from studio.tools import capcut_tools
from test_s03_helpers import fake_project, install_test_fonts


@pytest.mark.parametrize(("enabled", "verified", "plain", "expected"), [
    (False, "", True, "disabled"),
    (True, "9.0.0", True, "unverified"),
    (True, "9.9.7", True, "enabled"),
    (False, "", False, "blocked"),
])
def test_detection(studio_env, monkeypatch, enabled, verified, plain, expected):
    local = studio_env.root / "AppData"
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setattr(detect, "running", lambda: False)
    (local / "CapCut" / "Apps" / "9.9.7").mkdir(parents=True)
    folder = local / "CapCut" / detect.DRAFTS / "기존 초안"
    folder.mkdir(parents=True)
    content = folder / "draft_content.json"
    if plain:
        write_json_atomic(content, {"platform": {"app_version": "9.9.7"}})
    else:
        content.write_bytes(b"\x00\xff")
    (folder / ".locked").touch()
    settings = studio_env.settings()
    settings.raw["capcut"].update(draft_write_enabled=enabled, verified_app_version=verified)
    state = detect.check(settings)
    assert state["draft_write"] == expected
    assert state["recent"][0]["plaintext"] is plain
    assert ".locked" in state["recent"][0]["files"]
    if expected == "enabled":
        draft.require_ready(state)
    else:
        with pytest.raises(StudioError):
            draft.require_ready(state)
    with pytest.raises(StudioError, match="capcut_running"):
        draft.require_ready({**state, "running": True}, smoke=True)


def test_kit_unicode_bom_and_source_references(studio_env):
    project = fake_project(studio_env)
    pid = project["id"]
    thumbnail = studio_env.inbox / "썸네일.png"
    thumbnail.write_bytes(b"thumbnail")
    projects.add_output(pid, "thumbnail", thumbnail)
    model.save_doc(pid, {"segments": [{"id": "s0001", "kind": "dialogue", "start": 2, "end": 3,
                                       "text": {"ko": "안녕하세요", "en": "Hello"}}]}, mark_edited=True)
    result = capcut_tools.export_capcut_kit(pid)
    assert result["ok"], result
    folder = Path(result["folder"])
    assert {"fonts_needed.txt", "source_video.txt", "HOW_TO_KO.txt", "thumbnail.png"} <= set(result["files"])
    files = sorted(folder.glob("*.srt"))
    assert len(files) == 3
    combined = next(f for f in files if f.name.endswith(".ko_en.srt"))
    assert not combined.read_bytes().startswith(b"\xef\xbb\xbf")
    assert srt.parse_srt(combined.read_text(encoding="utf-8")) == [
        {"start": 2, "end": 3, "text": "안녕하세요\nHello"}]
    assert (folder / "thumbnail.png").read_bytes() == thumbnail.read_bytes()
    assert not list(folder.glob("*.mp4"))
    assert Path((folder / "source_video.txt").read_text(encoding="utf-8").strip()) == Path(project["source"]["path"])


def test_font_install_flow_in_isolation(studio_env):
    install_test_fonts(studio_env)
    registered = set()
    registry = {}
    notified = []
    target = studio_env.root / "격리 Windows Fonts"
    args = studio_env.fonts, target, registered, registry.__setitem__, lambda: notified.append(True)
    installed, skipped, errors = fonts_install.install(*args)
    assert installed > 0 and skipped == errors == 0
    assert registry and all(Path(p).is_file() for p in registry.values())
    assert fonts_install.install(*args) == (0, installed, 0)
    assert notified == [True]


@pytest.mark.ffmpeg
def test_optional_writer_leaves_existing_draft_untouched(studio_env, make_test_video, monkeypatch):
    pytest.importorskip("pycapcut")
    source = make_test_video(studio_env.inbox / "초안 원본.mp4")
    root = studio_env.root / "drafts"
    existing = root / "existing"
    existing.mkdir(parents=True)
    content = existing / "draft_content.json"
    content.write_text("{}", encoding="utf-8")
    before = [(x.name, x.stat().st_mtime_ns, x.read_bytes()) for x in existing.iterdir()]
    monkeypatch.setattr(detect, "running", lambda: False)
    out = draft.write_new(root, "LS_new", source, [{"start": 0, "end": 1, "text": {"ko": "안녕"}}],
                          ["ko"], {"width": 320, "height": 240, "fps": 30})
    assert (out / "draft_content.json").is_file()
    assert before == [(x.name, x.stat().st_mtime_ns, x.read_bytes()) for x in existing.iterdir()]
    assert sorted(x.name for x in root.iterdir()) == ["LS_new", "existing"]
