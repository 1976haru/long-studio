"""S01 parts D + G: projects and template listing."""

from __future__ import annotations

import json
import threading
from datetime import datetime

import pytest

from studio import projects
from studio.errors import StudioError
from studio.settings import write_json_atomic
from studio.tools import core_tools


def _fake_project(env, pid="20260101_fake"):
    d = env.settings().projects_dir / pid
    (d / "out").mkdir(parents=True)
    write_json_atomic(d / "project.json", {
        "schema": "project.v1", "id": pid, "name": "fake", "kind": "lesson",
        "created_at": "2026-01-01T00:00:00+09:00",
        "source": {"path": "x.mp4", "probe": {"duration": 1.0}},
        "spoken_language": "ko", "subtitle_languages": ["ko", "en"], "glossary": [], "outputs": []})
    return pid


@pytest.mark.ffmpeg
def test_create_get_list_with_korean_path(studio_env, make_test_video):
    v = make_test_video(studio_env.inbox / "테스트 폴더" / "강의 (1).mp4", 2)
    p = projects.create(str(v), "한국어 강의 3강", subtitle_languages=["ko", "roman", "en"])
    today = f"{datetime.now():%Y%m%d}"
    assert p["id"] == f"{today}_한국어_강의_3강"
    assert p["schema"] == "project.v1" and p["kind"] == "lesson"
    assert p["source"]["path"] == v.resolve().as_posix()
    assert p["source"]["probe"]["duration"] == pytest.approx(2.0, abs=0.1)
    d = studio_env.settings().projects_dir / p["id"]
    assert (d / "work").is_dir() and (d / "out").is_dir()

    p2 = projects.create(str(v), "한국어 강의 3강")
    assert p2["id"] == f"{today}_한국어_강의_3강_2"

    g = projects.get(p["id"])
    assert g["files"] == {"transcript": False, "subtitle": False, "edl": False}
    assert g["subtitle_segments"] == 0
    write_json_atomic(d / "subtitle.json", {"schema": "subtitle.v1", "segments": [{}, {}, {}]})
    g = projects.get(p["id"])
    assert g["files"]["subtitle"] is True and g["subtitle_segments"] == 3

    lst = projects.list_projects(0, 1)
    assert lst["total"] == 2 and len(lst["projects"]) == 1


@pytest.mark.ffmpeg
def test_create_validation(studio_env, make_test_video, tmp_path):
    v = make_test_video(studio_env.inbox / "a.mp4", 1)
    for kwargs in ({"kind": "movie"}, {"spoken_language": "fr"}, {"subtitle_languages": ["ko", "ko"]},
                   {"subtitle_languages": ["Korean"]}, {"subtitle_languages": []}):
        with pytest.raises(StudioError) as ei:
            projects.create(str(v), "x", **kwargs)
        assert ei.value.code == "invalid_params", kwargs
    with pytest.raises(StudioError) as ei:
        projects.create(str(tmp_path / "out.mp4"), "x")
    assert ei.value.code == "path_not_allowed"


def test_get_unknown_and_bad_ids(studio_env):
    for pid in ("nope", "../etc", "..", "a/b", ""):
        with pytest.raises(StudioError) as ei:
            projects.get(pid)
        assert ei.value.code == "project_not_found"


def test_update_allowed_fields_only(studio_env):
    pid = _fake_project(studio_env)
    p = projects.update(pid, name="새 이름", subtitle_languages=["ko", "ja"], glossary=["존댓말"])
    assert p["name"] == "새 이름" and p["subtitle_languages"] == ["ko", "ja"] and p["glossary"] == ["존댓말"]
    with pytest.raises(StudioError) as ei:
        projects.update(pid, outputs=[])
    assert ei.value.code == "invalid_params"
    with pytest.raises(StudioError) as ei:
        projects.update(pid)
    assert ei.value.code == "invalid_params"
    with pytest.raises(StudioError) as ei:
        projects.update(pid, kind="bad")
    assert ei.value.code == "invalid_params"


def test_concurrent_writes_are_not_lost(studio_env):
    pid = _fake_project(studio_env)
    errors: list[Exception] = []

    def add(n):
        try:
            for i in range(15):
                projects.add_output(pid, "render", f"out/{n}_{i}.mp4", job_id=f"j{n}")
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    def upd():
        try:
            for i in range(15):
                projects.update(pid, glossary=[f"g{i}"])
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=add, args=(n,)) for n in range(3)] + [threading.Thread(target=upd)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    p = projects.get(pid)
    assert len(p["outputs"]) == 45
    assert p["glossary"] == ["g14"]
    assert not (studio_env.settings().projects_dir / pid / "project.lock").exists()


def test_lock_times_out(studio_env):
    pid = _fake_project(studio_env)
    lock = studio_env.settings().projects_dir / pid / "project.lock"
    lock.write_text("999", encoding="utf-8")
    with pytest.raises(StudioError):
        projects.update(pid, name="x")
    lock.unlink()
    assert projects.update(pid, name="x")["name"] == "x"


def test_add_output_type_checked(studio_env):
    pid = _fake_project(studio_env)
    with pytest.raises(StudioError):
        projects.add_output(pid, "video", "x.mp4")


# ------------------------------------------------------------------ templates
def test_builtin_templates_valid():
    for kind, expected in (("thumbnail", {"lesson_basic", "playlist_cafe", "short_cover"}),
                           ("subtitle", {"lesson_ko_en", "lesson_ko_roman_en", "short_vertical_ko_en"})):
        r = core_tools.list_templates(kind)
        assert r["ok"] is True
        names = {t["name"] for t in r["templates"]}
        assert expected <= names
        assert not [t for t in r["templates"] if "error" in t], r
    short = next(t for t in core_tools.list_templates("thumbnail")["templates"] if t["name"] == "short_cover")
    assert short["canvas"] == [1080, 1920]


def test_list_templates_marks_broken_files(tmp_path, monkeypatch):
    (tmp_path / "templates" / "subtitle").mkdir(parents=True)
    (tmp_path / "templates" / "subtitle" / "bad_json.json").write_text("{", encoding="utf-8")
    (tmp_path / "templates" / "subtitle" / "wrong.json").write_text(
        json.dumps({"schema": "thumbnail_template.v1", "name": "wrong", "description": ""}), encoding="utf-8")
    monkeypatch.setattr(core_tools, "REPO_ROOT", tmp_path)
    r = core_tools.list_templates("subtitle")
    errs = {t["name"]: t.get("error", "") for t in r["templates"]}
    assert "JSON" in errs["bad_json"] and "schema" in errs["wrong"]
    assert core_tools.list_templates("video")["code"] == "invalid_params"
