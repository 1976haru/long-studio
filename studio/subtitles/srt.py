"""SRT / VTT read and write (S03 part D).

Written SRT: UTF-8 without BOM, CRLF, numbered from 1, `HH:MM:SS,mmm`.
Parsers are tolerant: BOM, CRLF/CR, missing blank lines, `,` or `.` milliseconds, VTT header,
NOTE/STYLE/REGION blocks, cue identifiers and settings, HTML-ish tags and ASS `{...}` overrides.
"""

from __future__ import annotations

import html
import os
import re
from pathlib import Path

TIME = r"(?:(\d{1,3}):)?(\d{1,2}):(\d{1,2})(?:[,.](\d{1,3}))?"
TIMING_RE = re.compile(rf"^\s*{TIME}\s*-->\s*{TIME}(.*)$")
TAG_RE = re.compile(r"</?[A-Za-z][^>]*>|<\d{1,2}:\d{2}[:.,\d]*>|\{\\[^}]*\}")


def _secs(h: str | None, m: str, s: str, ms: str | None) -> float:
    frac = int((ms or "0").ljust(3, "0")[:3])
    return round(int(h or 0) * 3600 + int(m) * 60 + int(s) + frac / 1000.0, 3)


def srt_time(seconds: float) -> str:
    ms = max(0, int(round(float(seconds) * 1000)))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _clean(lines: list[str]) -> str:
    out = []
    for line in lines:
        t = html.unescape(TAG_RE.sub("", line)).strip()
        if t:
            out.append(t)
    return "\n".join(out)


def _parse(text: str, vtt: bool) -> list[dict]:
    text = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    cues: list[dict] = []
    cur: dict | None = None
    skip_block = False
    for i, line in enumerate(lines):
        m = TIMING_RE.match(line)
        if m:
            g = m.groups()
            start, end = _secs(*g[0:4]), _secs(*g[4:8])
            if cur is not None:
                # The line directly above a timing line is the next cue's number (SRT, also when
                # the blank line is missing) or identifier (VTT, after a blank line): not text.
                body = cur["lines"]
                if body and cur["last"] == i - 1:
                    prev = body[-1].strip()
                    after_blank = i < 2 or lines[i - 2].strip() == ""
                    if re.fullmatch(r"\d+", prev) or (vtt and after_blank):
                        body.pop()
                cues.append(cur)
            cur = {"start": start, "end": end, "lines": [], "last": -1}
            skip_block = False
            continue
        stripped = line.strip()
        if vtt and cur is None:
            continue  # header, NOTE/STYLE/REGION before the first cue
        if vtt and stripped.split(" ", 1)[0] in ("NOTE", "STYLE", "REGION") and \
                (i == 0 or lines[i - 1].strip() == ""):
            skip_block = True
            continue
        if skip_block:
            if stripped == "":
                skip_block = False
            continue
        if cur is not None:
            cur["lines"].append(line)
            cur["last"] = i
    if cur is not None:
        cues.append(cur)
    out = []
    for c in cues:
        body = c["lines"]
        txt = _clean(body)
        if c["end"] > c["start"] and txt:
            out.append({"start": c["start"], "end": c["end"], "text": txt})
    return out


def parse_srt(text: str) -> list[dict]:
    """[{"start", "end", "text"}] (text lines joined with \\n)."""
    return _parse(text, vtt=False)


def parse_vtt(text: str) -> list[dict]:
    return _parse(text, vtt=True)


def segment_text(seg: dict, langs: list[str]) -> str:
    text = seg.get("text") or {}
    parts = [str(text.get(lang) or "").strip() for lang in langs]
    return "\n".join(p for p in parts if p)


def build_srt(segments: list[dict], langs: list[str], include_kinds=("dialogue",)) -> str:
    rows = sorted((s for s in segments if s.get("kind", "dialogue") in include_kinds),
                  key=lambda s: (float(s["start"]), float(s["end"])))
    blocks = []
    n = 0
    for s in rows:
        body = segment_text(s, langs)
        if not body:
            continue
        n += 1
        start = float(s["start"])
        end = max(float(s["end"]), start + 0.001)
        blocks.append(f"{n}\r\n{srt_time(start)} --> {srt_time(end)}\r\n{body.replace(chr(10), chr(13) + chr(10))}\r\n")
    return "\r\n".join(blocks)


def write_srt(segments: list[dict], langs: list[str], path: Path, *, include_kinds=("dialogue",)) -> Path:
    """Write via `<path>.part` + os.replace. Returns the final path."""
    path = Path(path)
    data = build_srt(segments, langs, include_kinds).encode("utf-8")
    tmp = path.with_name(path.name + ".part")
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)
    return path
