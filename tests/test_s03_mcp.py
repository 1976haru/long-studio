"""S03 pass criterion 3: over a real MCP stdio session,
get_segments -> update_segments (40 English lines) -> preview_frames -> render_video -> wait_job.

Uses the real `lesson_ko_en` template, so it needs Pretendard in the repo `fonts/` folder
(skipped otherwise, e.g. in CI).
"""

from __future__ import annotations

import json
import time

import pytest
from conftest import REPO
from test_s01_mcp import _call, _run_session
from test_s03_helpers import make_video

PRETENDARD = [REPO / "fonts" / f"Pretendard-{w}.otf" for w in ("Regular", "Medium", "Bold", "ExtraBold")]

pytestmark = [pytest.mark.ffmpeg,
              pytest.mark.skipif(not all(p.exists() for p in PRETENDARD),
                                 reason="Pretendard-*.otf not in the repo fonts folder")]

S03_TOOLS = {"import_subtitles", "get_segments", "update_segments", "add_segments", "delete_segments",
             "validate_subtitles", "build_subtitles", "preview_frames", "render_video", "render_preview_clip"}


def test_mcp_subtitle_flow(studio_env, tmp_path):
    cfg = json.loads(studio_env.settings_file.read_text(encoding="utf-8"))
    cfg["font_dirs"] = [str(REPO / "fonts")]
    studio_env.settings_file.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    video = make_video(studio_env.inbox / "MCP 강의 (40구간).mp4", 45, size="1280x720")
    srt = studio_env.inbox / "강의 자막.srt"
    srt.write_text("".join(f"{i + 1}\n00:00:{i:02d},100 --> 00:00:{i:02d},900\n한국어 문장 {i + 1}번입니다\n\n"
                           for i in range(40)), encoding="utf-8")

    async def body(session):
        names = {t.name for t in (await session.list_tools()).tools}
        assert S03_TOOLS <= names
        proj = (await _call(session, "create_project", {"source_path": str(video), "name": "MCP 자막"}))["project"]
        pid = proj["id"]
        imp = await _call(session, "import_subtitles", {"project_id": pid, "path": str(srt), "lang": "ko"})
        assert imp["ok"] and imp["total"] == 40, imp
        page = await _call(session, "get_segments", {"project_id": pid, "offset": 0, "limit": 40, "langs": ["ko"]})
        assert len(page["segments"]) == 40 and page["next_offset"] is None
        updates = [{"id": s["id"], "text": {"en": f"This is English sentence number {i + 1}."}}
                   for i, s in enumerate(page["segments"])]
        up = await _call(session, "update_segments", {"project_id": pid, "updates": updates})
        assert up["ok"] and up["updated"] == 40 and up["not_found"] == []
        val = await _call(session, "validate_subtitles", {"project_id": pid, "style": "lesson_ko_en"})
        assert val["passed"], val
        t0 = time.monotonic()
        prev = await session.call_tool("preview_frames", {"project_id": pid, "style": "lesson_ko_en", "count": 4})
        prev_sec = time.monotonic() - t0
        assert not prev.is_error
        info = json.loads(prev.content[0].text)
        assert info["ok"] and info["font_check"]["ok"], info
        images = [c for c in prev.content if c.type == "image"]
        assert len(images) == 4 and all(c.mime_type == "image/jpeg" for c in images)
        job = await _call(session, "render_video", {"project_id": pid, "style": "lesson_ko_en"})
        assert job["ok"]
        for _ in range(10):
            w = await _call(session, "wait_job", {"job_id": job["job_id"], "timeout_sec": 45})
            if w["finished"]:
                break
        assert w["job"]["status"] == "done", w
        return {"preview_sec": prev_sec, "result": w["job"]["result"]}

    out = _run_session(studio_env, tmp_path, body)
    res = out["result"]
    assert out["result"]["preview_sec"] < 25
    assert res["result"]["font_check"]["ok"]
    assert set(res["result"]["font_check"]["selected"]) >= {"Pretendard-Bold", "Pretendard-Medium"}
