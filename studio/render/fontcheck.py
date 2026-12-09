"""Font application check from the FFmpeg/libass log (S03 part E).

Log lines (captured on this PC, tests/fixtures/s03/libass_log_*.txt):
    [Parsed_subtitles_0 @ 0x..] fontselect: (Pretendard, 700, 0) -> Pretendard-Bold, 0, Pretendard-Bold
    [Parsed_subtitles_0 @ 0x..] Glyph 0xC548 not found, selecting one more font for (Arial, 400, 0)
    [Parsed_subtitles_0 @ 0x..] fontselect: (Arial, 400, 0) -> MalgunGothic, 0, MalgunGothic
`fontselect: (family, weight, italic) -> <path or PostScript name>, <face index>, <PostScript name>`.
With the DirectWrite provider (Windows) the first field is the PostScript name; with fontconfig
it is a file path. A selection right after a `Glyph ... not found` line for the same request is
a per-glyph fallback, not the primary choice.
"""

from __future__ import annotations

import os
import re

from ..fonts import FontFace
from ..subtitles.ass import ass_font_request

SELECT_RE = re.compile(r"fontselect: \((?P<name>.*), (?P<weight>\d+), (?P<italic>\d+)\) -> "
                       r"(?P<target>.*), (?P<index>-?\d+), (?P<ps>[^,]*)$")
GLYPH_RE = re.compile(r"Glyph 0x(?P<cp>[0-9A-Fa-f]+) not found, selecting one more font for "
                      r"\((?P<name>.*), (?P<weight>\d+), (?P<italic>\d+)\)")


def parse_log(lines: list[str]) -> list[dict]:
    """Ordered events: {"type": "select", name, weight, italic, target, index, ps, fallback}
    and {"type": "glyph", codepoint, char, name, weight, italic}."""
    events: list[dict] = []
    pending: set[tuple[str, int]] = set()
    for raw in lines:
        line = raw.rstrip("\r\n")
        m = GLYPH_RE.search(line)
        if m:
            key = (m["name"].strip().casefold(), int(m["weight"]))
            pending.add(key)
            cp = int(m["cp"], 16)
            events.append({"type": "glyph", "codepoint": f"U+{cp:04X}", "char": chr(cp),
                           "name": m["name"].strip(), "weight": int(m["weight"]), "italic": int(m["italic"])})
            continue
        m = SELECT_RE.search(line)
        if m:
            key = (m["name"].strip().casefold(), int(m["weight"]))
            fallback = key in pending
            pending.discard(key)
            events.append({"type": "select", "name": m["name"].strip(), "weight": int(m["weight"]),
                           "italic": int(m["italic"]), "target": m["target"].strip(), "index": int(m["index"]),
                           "ps": m["ps"].strip(), "fallback": fallback})
    return events


def _request_key(face: FontFace) -> tuple[str, int]:
    name, bold = ass_font_request(face)
    return name.casefold(), 700 if bold else 400


def _matches(ev: dict, face: FontFace) -> bool:
    if ev["index"] != face.index:
        return False
    target = ev["target"]
    if "/" in target or "\\" in target:  # fontconfig/CoreText: a file path
        return os.path.basename(target).casefold() == os.path.basename(face.path).casefold()
    return bool(face.ps_name) and ev["ps"] == face.ps_name


def verify_fonts(stderr_lines: list[str], faces: list[FontFace]) -> list[dict]:
    """Problems (empty list = pass). Errors: `font_fallback`, `glyph_missing`.
    Warning only: `font_check_unavailable` (no fontselect line in the log at all)."""
    events = parse_log(stderr_lines)
    selects = [e for e in events if e["type"] == "select"]
    if not selects:
        return [{"type": "font_check_unavailable", "severity": "warning",
                 "message": "FFmpeg 로그에 libass fontselect 줄이 없어 폰트 적용을 확인하지 못했습니다(빌드 차이)."}]
    by_key: dict[tuple[str, int], list[FontFace]] = {}
    for f in faces:
        by_key.setdefault(_request_key(f), []).append(f)
    problems: list[dict] = []
    seen: set[tuple] = set()
    for ev in events:
        key = (ev["name"].casefold(), ev["weight"])
        expected = by_key.get(key)
        if ev["type"] == "glyph":
            sig = ("glyph", key, ev["codepoint"])
            if sig not in seen:
                seen.add(sig)
                problems.append({"type": "glyph_missing", "severity": "error", "font": ev["name"],
                                 "weight": ev["weight"], "codepoint": ev["codepoint"], "char": ev["char"],
                                 "message": f"'{ev['name']}' 폰트에 '{ev['char']}'({ev['codepoint']}) 글자가 없어 "
                                            "다른 폰트로 그려졌습니다."})
            continue
        if ev["fallback"]:
            continue
        if not expected:
            sig = ("unknown", key)
            if sig not in seen:
                seen.add(sig)
                problems.append({"type": "font_fallback", "severity": "error", "font": ev["name"],
                                 "weight": ev["weight"], "selected": ev["ps"],
                                 "message": f"ASS가 예상하지 않은 폰트 '{ev['name']}'({ev['weight']})를 요청했고 "
                                            f"'{ev['ps']}'가 선택되었습니다."})
            continue
        if not any(_matches(ev, f) for f in expected):
            sig = ("fallback", key, ev["ps"], ev["index"])
            if sig not in seen:
                seen.add(sig)
                want = expected[0]
                problems.append({"type": "font_fallback", "severity": "error", "font": ev["name"],
                                 "weight": ev["weight"], "expected": f"{want.ps_name} ({os.path.basename(want.path)}"
                                                                     f"#{want.index})",
                                 "selected": f"{ev['target']} #{ev['index']} ({ev['ps']})",
                                 "message": f"'{ev['name']}'({ev['weight']}) 대신 '{ev['ps']}'가 쓰였습니다"
                                            f"(기대: {want.ps_name})."})
    return problems


def summarize(problems: list[dict], faces: list[FontFace], stderr_lines: list[str]) -> dict:
    checked = sorted({e["ps"] for e in parse_log(stderr_lines) if e["type"] == "select" and not e["fallback"]})
    return {"ok": not any(p["severity"] == "error" for p in problems),
            "requested": [f.ps_name or f.family for f in faces], "selected": checked,
            "problems": problems[:20]}


def errors_of(problems: list[dict]) -> list[dict]:
    return [p for p in problems if p.get("severity") == "error"]
