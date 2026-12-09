"""S01 part A: settings, path policy, @tool_safe."""

from __future__ import annotations

import inspect
import json
import os
from pathlib import Path

import pytest

from studio import errors, paths, settings
from studio.errors import StudioError, tool_safe


# ------------------------------------------------------------------ settings
def test_defaults_filled_and_unknown_keys_kept(tmp_path, monkeypatch):
    sf = tmp_path / "s.json"
    sf.write_text(json.dumps({"schema": "settings.v1", "my_custom_key": {"a": 1}, "stt": {"model": "small"}}),
                  encoding="utf-8")
    monkeypatch.setenv(settings.SETTINGS_ENV, str(sf))
    s = settings.load_settings(create_dirs=False)
    assert s.raw["my_custom_key"] == {"a": 1}
    assert s.raw["encoder"] == "auto"
    assert s.get("stt.model") == "small"
    assert s.get("stt.device") == "auto"  # nested default filled
    assert s.get("capcut.draft_write_enabled") is False
    assert s.input_roots == [settings.REPO_ROOT / "inbox"]
    assert s.data_root == settings.REPO_ROOT / "data"
    assert s.exports_root == s.data_root / "exports"
    # update keeps unknown keys
    settings.update_settings({"encoder": "x264"})
    raw = json.loads(sf.read_text(encoding="utf-8"))
    assert raw["encoder"] == "x264" and raw["my_custom_key"] == {"a": 1}


def test_missing_settings_file_is_created(tmp_path, monkeypatch):
    sf = tmp_path / "new" / "settings.json"
    monkeypatch.setenv(settings.SETTINGS_ENV, str(sf))
    s = settings.load_settings(create_dirs=False)
    assert sf.exists()
    assert json.loads(sf.read_text(encoding="utf-8"))["schema"] == "settings.v1"
    assert s.raw["include_system_fonts"] is True


def test_relative_paths_resolve_against_repo_and_ignore_cwd(tmp_path, monkeypatch):
    sf = tmp_path / "s.json"
    sf.write_text(json.dumps({"data_root": "some/rel data", "input_roots": ["강의 폴더"], "font_dirs": ["myfonts"]}),
                  encoding="utf-8")
    monkeypatch.setenv(settings.SETTINGS_ENV, str(sf))
    a = settings.load_settings(create_dirs=False)
    monkeypatch.chdir(tmp_path)
    b = settings.load_settings(create_dirs=False)
    assert a.data_root == b.data_root == (settings.REPO_ROOT / "some/rel data").resolve()
    assert a.input_roots == b.input_roots == [(settings.REPO_ROOT / "강의 폴더").resolve()]
    assert a.font_dirs == [(settings.REPO_ROOT / "myfonts").resolve()]


def test_settings_creates_data_folders(studio_env):
    s = studio_env.settings()
    for d in (s.data_root, s.exports_root, s.jobs_dir, s.projects_dir, s.logs_dir, s.cache_dir):
        assert d.is_dir()


def test_validate_reports_problems():
    raw = settings._merge_defaults({"encoder": "gpu", "input_roots": "D:/x"})
    problems = settings.validate(raw)
    assert any("encoder" in p for p in problems)
    assert any("input_roots" in p for p in problems)
    assert settings.validate(settings._merge_defaults({})) == []


# ------------------------------------------------------------------ paths
def test_resolve_input_allowed_and_rejected(studio_env, tmp_path):
    f = studio_env.inbox / "강의 (1).mp4"
    f.write_bytes(b"x")
    assert paths.resolve_input(str(f)) == f.resolve()
    # data_root / exports_root are allowed too
    g = studio_env.exports / "a.txt"
    g.write_text("x", encoding="utf-8")
    assert paths.resolve_input(g) == g.resolve()

    outside = tmp_path / "outside.mp4"
    outside.write_bytes(b"x")
    with pytest.raises(StudioError) as ei:
        paths.resolve_input(str(outside))
    assert ei.value.code == "path_not_allowed"
    assert "SETTINGS.bat" in ei.value.hint and "input_roots" in ei.value.hint and "D:/강의" in ei.value.hint

    with pytest.raises(StudioError) as ei:
        paths.resolve_input(str(studio_env.inbox / "없는 파일.mp4"))
    assert ei.value.code == "input_not_found"

    with pytest.raises(StudioError) as ei:
        paths.resolve_input("")
    assert ei.value.code == "invalid_params"


def test_dotdot_escape_rejected(studio_env, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("x", encoding="utf-8")
    sneaky = studio_env.inbox / ".." / ".." / "secret.txt"
    with pytest.raises(StudioError) as ei:
        paths.resolve_input(str(sneaky))
    assert ei.value.code == "path_not_allowed"
    # a sibling folder whose name only starts with the root name is not inside it
    sib = Path(str(studio_env.inbox) + "x")
    sib.mkdir()
    (sib / "a.mp4").write_bytes(b"x")
    with pytest.raises(StudioError) as ei:
        paths.resolve_input(str(sib / "a.mp4"))
    assert ei.value.code == "path_not_allowed"


@pytest.mark.windows
def test_case_insensitive_match_on_windows(studio_env):
    f = studio_env.inbox / "Case.mp4"
    f.write_bytes(b"x")
    upper = str(f).upper()
    assert paths.resolve_input(upper).name.lower() == "case.mp4"


def test_symlink_escape_rejected(studio_env, tmp_path):
    target = tmp_path / "elsewhere"
    target.mkdir()
    (target / "v.mp4").write_bytes(b"x")
    link = studio_env.inbox / "link"
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        if os.name != "nt":
            raise
        # Windows without symlink privilege: a directory junction is the same kind of escape.
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    with pytest.raises(StudioError) as ei:
        paths.resolve_input(str(link / "v.mp4"))
    assert ei.value.code == "path_not_allowed"


def test_unique_path_and_safe_name(tmp_path):
    p = paths.unique_path(tmp_path, "out.mp4")
    assert p.name == "out.mp4"
    p.write_bytes(b"")
    p1 = paths.unique_path(tmp_path, "out.mp4")
    assert p1.name == "out_1.mp4"
    p1.write_bytes(b"")
    assert paths.unique_path(tmp_path, "out.mp4").name == "out_2.mp4"

    assert paths.safe_name("한국어 강의 3강: 존댓말?") == "한국어_강의_3강_존댓말"
    assert paths.safe_name('a<b>c:"d"/e\\f|g?h*i') == "abcdefghi"
    assert len(paths.safe_name("가" * 100)) == 60
    assert paths.safe_name("   ") == "untitled"
    assert paths.safe_name("CON") == "CON_"


def test_resolve_output_dir(studio_env):
    d = paths.resolve_output_dir(None)
    assert d.parent == studio_env.exports.resolve() or d.parent == studio_env.exports
    assert len(d.name) == 8 and d.name.isdigit() and d.is_dir()


# ------------------------------------------------------------------ tool_safe
def test_tool_safe_studio_error(studio_env):
    @tool_safe
    def boom(x: int, langs: list[str] | None = None) -> dict:
        """Doc."""
        raise StudioError("invalid_params", "잘못된 값", "고치세요")

    r = boom(1)
    assert r == {"ok": False, "code": "invalid_params", "message": "잘못된 값", "hint": "고치세요"}
    # signature, annotations and docstring preserved (MCP builds the schema from them)
    sig = inspect.signature(boom)
    assert list(sig.parameters) == ["x", "langs"]
    assert boom.__doc__ == "Doc."
    assert boom.__name__ == "boom"


def test_tool_safe_internal_error_has_log_hint(studio_env):
    from studio.logging_setup import setup_logging

    setup_logging("server")

    @tool_safe
    def crash() -> dict:
        raise ZeroDivisionError("x")

    r = crash()
    assert r["ok"] is False and r["code"] == "internal_error"
    assert "ZeroDivisionError" in r["message"]
    assert "server.log" in r["hint"]


def test_tool_safe_truncates_over_20kb():
    @tool_safe
    def big() -> dict:
        return {"ok": True, "items": [{"i": i, "text": "가나다라마바사" * 5} for i in range(2000)], "small": [1, 2]}

    r = big()
    size = len(json.dumps(r, ensure_ascii=False).encode("utf-8"))
    assert size <= errors.MAX_RESPONSE_BYTES
    assert r["truncated"] is True
    assert 0 < len(r["items"]) < 2000
    assert r["small"] == [1, 2]


def test_tool_safe_passes_non_dict_through():
    sentinel = object()

    @tool_safe
    def img():
        return [sentinel, "text"]

    assert img()[0] is sentinel


def test_cancelled_is_studio_error():
    c = errors.Cancelled()
    assert isinstance(c, StudioError) and c.code == "cancelled"
