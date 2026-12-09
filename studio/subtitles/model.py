"""Subtitle document `subtitle.v1` (docs/CONTRACTS.md section 6).

Public API reused by S05 (signatures fixed):
    load_doc(project_id) -> dict
    save_doc(project_id, doc, *, mark_edited: bool) -> dict
    validate_segments(segments, duration) -> list[dict]
"""

from __future__ import annotations

import copy
import re
from typing import Any, Callable

from .. import projects
from ..errors import StudioError
from ..settings import read_json, write_json_atomic

SCHEMA = "subtitle.v1"
KINDS = ("dialogue", "key", "note")
ID_RE = re.compile(r"^s\d{4,}$")
LANG_RE = re.compile(r"^([a-z]{2,3}(-[A-Za-z0-9]{2,8})?|roman)$")
MIN_LEN = 0.5
END_TOLERANCE = 0.05
AUTO_FIX_OVERLAP = 0.5
FIX_GAP = 0.04


def empty_doc() -> dict[str, Any]:
    return {"schema": SCHEMA, "time_base": "source", "revision": 0, "edited": False, "segments": []}


def doc_path(project_id: str):
    return projects.project_dir(project_id) / "subtitle.json"


def source_duration(project: dict) -> float | None:
    d = ((project.get("source") or {}).get("probe") or {}).get("duration")
    return float(d) if d else None


def r3(x: Any) -> float:
    return round(float(x) + 0.0, 3)


def _read(project_id: str) -> dict[str, Any]:
    projects.load_raw(project_id)  # project_not_found
    p = doc_path(project_id)
    if not p.exists():
        return empty_doc()
    doc = read_json(p)
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        raise StudioError("subtitle_invalid", f"자막 문서 형식이 올바르지 않습니다: {p.as_posix()}")
    doc.setdefault("segments", [])
    return doc


def _write(project_id: str, doc: dict[str, Any], mark_edited: bool) -> dict[str, Any]:
    doc = copy.deepcopy(doc)
    doc["schema"] = SCHEMA
    doc["time_base"] = "source"
    doc["revision"] = int(doc.get("revision") or 0) + 1
    doc["edited"] = bool(doc.get("edited")) or bool(mark_edited)
    segs = doc.get("segments") or []
    for s in segs:
        s["start"], s["end"] = r3(s["start"]), r3(s["end"])
    segs.sort(key=lambda s: (s["start"], s["end"], s["id"]))
    doc["segments"] = segs
    write_json_atomic(doc_path(project_id), doc)
    return doc


def load_doc(project_id: str) -> dict[str, Any]:
    """The subtitle document (an empty one if the project has none yet)."""
    return _read(project_id)


def save_doc(project_id: str, doc: dict[str, Any], *, mark_edited: bool) -> dict[str, Any]:
    """Save with revision + 1 (and `edited = True` if mark_edited). Uses the project lock."""
    with projects.project_lock(project_id):
        return _write(project_id, doc, mark_edited)


def modify_doc(project_id: str, mutate: Callable[[dict[str, Any]], Any], *, mark_edited: bool) -> tuple[dict, Any]:
    """Read-modify-write under the project lock. `mutate(doc)` may raise to abort (nothing saved)."""
    with projects.project_lock(project_id):
        doc = _read(project_id)
        out = mutate(doc)
        return _write(project_id, doc, mark_edited), out


# ------------------------------------------------------------------ ids
def next_id(segments: list[dict]) -> str:
    nums = [int(s["id"][1:]) for s in segments if isinstance(s.get("id"), str) and ID_RE.match(s["id"])]
    return f"s{(max(nums) + 1 if nums else 1):04d}"


def normalize_segment(raw: dict, *, require_id: bool = True) -> dict:
    """Type-check one segment coming from a tool call."""
    if not isinstance(raw, dict):
        raise StudioError("invalid_params", "구간은 객체여야 합니다.")
    seg: dict[str, Any] = {}
    if raw.get("id") is not None:
        if not isinstance(raw["id"], str) or not ID_RE.match(raw["id"]):
            raise StudioError("invalid_params", f"구간 id 형식이 올바르지 않습니다: {raw['id']!r} (예: s0001)")
        seg["id"] = raw["id"]
    elif require_id:
        raise StudioError("invalid_params", "구간 id가 필요합니다.")
    try:
        seg["start"], seg["end"] = r3(raw["start"]), r3(raw["end"])
    except (KeyError, TypeError, ValueError):
        raise StudioError("invalid_params", "start와 end(초, 숫자)가 필요합니다.") from None
    seg["kind"] = raw.get("kind") or "dialogue"
    if seg["kind"] not in KINDS:
        raise StudioError("invalid_params", f"kind는 {', '.join(KINDS)} 중 하나여야 합니다: {seg['kind']}")
    seg["text"] = check_text(raw.get("text") or {})
    return seg


def check_text(text: Any) -> dict[str, str]:
    if not isinstance(text, dict):
        raise StudioError("invalid_params", 'text는 {"ko": "...", "en": "..."} 형태여야 합니다.')
    out = {}
    for k, v in text.items():
        if not isinstance(k, str) or not LANG_RE.match(k):
            raise StudioError("invalid_params", f"언어 키가 올바르지 않습니다: {k!r}")
        if v is None:
            v = ""
        if not isinstance(v, str):
            raise StudioError("invalid_params", f"text.{k}는 문자열이어야 합니다.")
        out[k] = v.replace("\r\n", "\n").replace("\r", "\n").strip()
    return out


# ------------------------------------------------------------------ validation
def fix_overlaps(segments: list[dict]) -> list[dict]:
    """Dialogue overlaps <= 0.5s: previous end = next start - 0.04 (in place). Returns warnings."""
    warnings = []
    dia = sorted((s for s in segments if s.get("kind", "dialogue") == "dialogue"), key=lambda s: (s["start"], s["end"]))
    for a, b in zip(dia, dia[1:]):
        overlap = a["end"] - b["start"]
        if 0 < overlap <= AUTO_FIX_OVERLAP + 1e-9:
            new_end = r3(b["start"] - FIX_GAP)
            if new_end - a["start"] >= MIN_LEN:
                warnings.append({"type": "overlap_fixed", "severity": "warning", "id": a["id"], "next_id": b["id"],
                                 "message": f"{a['id']} 끝을 {a['end']:.3f}→{new_end:.3f}초로 당겨 {b['id']}와 겹침을 없앴습니다."})
                a["end"] = new_end
    return warnings


def validate_segments(segments: list[dict], duration: float | None) -> list[dict]:
    """Rule check (CONTRACTS section 6). Returns issues: {type, severity, id, message}."""
    issues: list[dict] = []
    seen: set[str] = set()

    def err(t: str, sid: Any, msg: str, **kw: Any) -> None:
        issues.append({"type": t, "severity": "error", "id": sid, "message": msg, **kw})

    for s in segments:
        sid = s.get("id")
        if not isinstance(sid, str) or not ID_RE.match(sid):
            err("bad_id", sid, f"id 형식 오류: {sid!r}")
        elif sid in seen:
            err("duplicate_id", sid, f"id 중복: {sid}")
        else:
            seen.add(sid)
        if s.get("kind", "dialogue") not in KINDS:
            err("bad_kind", sid, f"kind 오류: {s.get('kind')!r}")
        try:
            st, en = float(s["start"]), float(s["end"])
        except (KeyError, TypeError, ValueError):
            err("bad_time", sid, "start/end가 숫자가 아닙니다.")
            continue
        if st < 0:
            err("bad_time", sid, f"start가 음수입니다: {st}")
        if en <= st:
            err("bad_time", sid, f"end({en})가 start({st})보다 커야 합니다.")
        elif en - st < MIN_LEN - 1e-9:
            err("too_short", sid, f"구간 길이 {en - st:.3f}초 < {MIN_LEN}초")
        if duration is not None and en > duration + END_TOLERANCE:
            err("out_of_range", sid, f"end({en})가 영상 길이({duration})를 넘습니다.")
        if not isinstance(s.get("text"), dict):
            err("bad_text", sid, "text가 객체가 아닙니다.")
    dia = sorted((s for s in segments if s.get("kind", "dialogue") == "dialogue"
                  and isinstance(s.get("start"), (int, float)) and isinstance(s.get("end"), (int, float))),
                 key=lambda s: (s["start"], s["end"]))
    for a, b in zip(dia, dia[1:]):
        if a["end"] - b["start"] > 1e-9:
            err("overlap", a.get("id"), f"{a.get('id')}와 {b.get('id')}가 {a['end'] - b['start']:.3f}초 겹칩니다.",
                next_id=b.get("id"))
    return issues


def check_or_raise(segments: list[dict], duration: float | None) -> list[dict]:
    """Auto-fix small overlaps, then raise `subtitle_invalid` on any error. Returns warnings."""
    warnings = fix_overlaps(segments)
    errors = [i for i in validate_segments(segments, duration) if i["severity"] == "error"]
    if errors:
        raise StudioError("subtitle_invalid", f"자막 규칙 위반 {len(errors)}건: " + "; ".join(e["message"] for e in errors[:5]),
                          "해당 id의 시간·kind를 고쳐 다시 보내세요.", issues=errors[:50])
    return warnings
