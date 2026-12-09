"""S02 pass criterion 3: make_thumbnail over a real MCP stdio session (file created, response <= 20 KB).

Uses the real `lesson_basic` template, so it needs Pretendard in the repo `fonts/` folder (skipped otherwise).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import REPO
from test_s01_mcp import _run_session

PRETENDARD = [REPO / "fonts" / f"Pretendard-{w}.otf" for w in ("Black", "SemiBold", "Bold")]

pytestmark = pytest.mark.skipif(not all(p.exists() for p in PRETENDARD),
                                reason="Pretendard-*.otf not in the repo fonts folder")


def test_mcp_make_thumbnail(studio_env, tmp_path):
    cfg = json.loads(studio_env.settings_file.read_text(encoding="utf-8"))
    cfg["font_dirs"] = [str(REPO / "fonts")]
    studio_env.settings_file.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

    async def body(session):
        names = {t.name for t in (await session.list_tools()).tools}
        assert {"make_thumbnail", "suggest_frames"} <= names
        res = await session.call_tool("make_thumbnail", {
            "template": "lesson_basic", "title": "*존댓말* 5분 정리", "subtitle": "Korean honorifics",
            "badge": "EP.3", "variants": 3, "background": {"type": "color", "color": "linear:#2B4C7E,#0E1A2B"}})
        assert not res.is_error
        text = res.content[0].text
        images = [c for c in res.content if c.type == "image"]
        return {"text": text, "images": len(images), "mime": [c.mime_type for c in images]}

    out = _run_session(studio_env, tmp_path, body)["result"]
    assert len(out["text"].encode("utf-8")) <= 20 * 1024
    info = json.loads(out["text"])
    assert info["ok"] and len(info["files"]) == 3, info
    for f in info["files"]:
        assert Path(f["path"]).exists() and f["bytes"] <= 2 * 1024 * 1024
    assert out["images"] == 1 and out["mime"] == ["image/jpeg"]
    assert info["layout"]["A"]["title"]["font"] == "Pretendard-Black"
