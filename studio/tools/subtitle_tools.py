"""S03 subtitle document tools (docs/CONTRACTS.md section 10)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .. import projects
from ..errors import StudioError, tool_safe
from ..paths import resolve_input, safe_name
from ..settings import load_settings
from ..subtitles import model

MAX_PAGE = 60
MAX_PAGE_BYTES = 20_000
MAX_ISSUES = 100
IMPORT_MODES = ("replace", "merge_by_time")
MERGE_OVERLAP = 0.5


def _page(offset: Any, limit: Any) -> tuple[int, int]:
    try:
        o, n = int(offset), int(limit)
    except (TypeError, ValueError):
        raise StudioError("invalid_params", "offset과 limit은 정수여야 합니다.") from None
    if o < 0 or not 1 <= n <= MAX_PAGE:
        raise StudioError("invalid_params", f"offset은 0 이상, limit은 1~{MAX_PAGE}이어야 합니다.")
    return o, n


def _project(project_id: str) -> dict:
    return projects.load_raw(project_id)


def _langs(langs: Any) -> list[str]:
    if langs in (None, "", []):
        return []
    if isinstance(langs, str):
        langs = [langs]
    if not isinstance(langs, list) or not all(isinstance(x, str) and model.LANG_RE.match(x) for x in langs):
        raise StudioError("invalid_params", 'langs는 언어 코드 목록이어야 합니다. 예: ["ko","en"]')
    return langs


# ------------------------------------------------------------------ reading
@tool_safe
def get_segments(project_id: str, offset: int = 0, limit: int = 40, langs: list[str] = []) -> dict:  # noqa: B006
    o, n = _page(offset, limit)
    want = _langs(langs)
    doc = model.load_doc(project_id)
    segs = doc.get("segments") or []
    page = []
    result = {"ok": True, "project_id": project_id, "revision": doc.get("revision", 0),
              "edited": doc.get("edited", False), "total": len(segs), "offset": o,
              "next_offset": None, "segments": page}
    for index, s in enumerate(segs[o:o + n], start=o):
        text = s.get("text") or {}
        if want:
            text = {k: v for k, v in text.items() if k in want}
        page.append({"id": s["id"], "start": s["start"], "end": s["end"], "kind": s.get("kind", "dialogue"),
                     "text": text})
        result["next_offset"] = index + 1 if index + 1 < len(segs) else None
        # MCP's textual JSON is indented. Advance only past cues that fit on the wire.
        if len(json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8")) <= MAX_PAGE_BYTES:
            continue
        if len(page) == 1:
            raise StudioError("text_too_long", f"자막 {s['id']}의 텍스트가 한 응답에 담기에는 너무 깁니다.",
                              "langs로 언어를 나눠 조회하세요. 한 언어도 너무 길면 자막을 나누세요.")
        page.pop()
        result["next_offset"] = index
        break
    return result


# ------------------------------------------------------------------ editing
def _apply(project_id: str, mutate, mark_edited: bool = True) -> tuple[dict, Any, list[dict]]:
    duration = model.source_duration(_project(project_id))
    box: dict[str, Any] = {}

    def run(doc: dict) -> Any:
        out = mutate(doc)
        box["warnings"] = model.check_or_raise(doc["segments"], duration)
        return out

    doc, out = model.modify_doc(project_id, run, mark_edited=mark_edited)
    return doc, out, box.get("warnings", [])


def _resp(doc: dict, warnings: list[dict], **extra: Any) -> dict:
    out = {"ok": True, "revision": doc["revision"], "total": len(doc["segments"]), **extra}
    if warnings:
        out["warnings"] = [w["message"] for w in warnings][:50]
    return out


@tool_safe
def update_segments(project_id: str, updates: list[dict]) -> dict:
    if not isinstance(updates, list) or not updates:
        raise StudioError("invalid_params", 'updates는 [{"id": "s0001", "text": {"en": "..."}}] 형태의 목록이어야 합니다.')
    if len(updates) > 500:
        raise StudioError("invalid_params", "한 번에 500개까지 고칠 수 있습니다.")

    def mutate(doc: dict) -> tuple[list[str], list[str]]:
        by_id = {s["id"]: s for s in doc["segments"]}
        changed, not_found = [], []
        for u in updates:
            if not isinstance(u, dict) or not isinstance(u.get("id"), str):
                raise StudioError("invalid_params", "각 항목에 id(문자열)가 필요합니다.")
            seg = by_id.get(u["id"])
            if seg is None:
                not_found.append(u["id"])
                continue
            for key in ("start", "end"):
                if key in u and u[key] is not None:
                    try:
                        seg[key] = model.r3(u[key])
                    except (TypeError, ValueError):
                        raise StudioError("invalid_params", f"{u['id']}.{key}는 숫자여야 합니다.") from None
            if u.get("kind") is not None:
                if u["kind"] not in model.KINDS:
                    raise StudioError("invalid_params", f"kind는 {', '.join(model.KINDS)} 중 하나여야 합니다.")
                seg["kind"] = u["kind"]
            if u.get("text") is not None:
                text = dict(seg.get("text") or {})
                for k, v in model.check_text(u["text"]).items():  # merged per language key
                    if v:
                        text[k] = v
                    else:
                        text.pop(k, None)
                seg["text"] = text
            changed.append(u["id"])
        return changed, not_found

    doc, (changed, not_found), warnings = _apply(project_id, mutate)
    return _resp(doc, warnings, updated=len(changed), not_found=not_found)


@tool_safe
def add_segments(project_id: str, segments: list[dict]) -> dict:
    if not isinstance(segments, list) or not segments:
        raise StudioError("invalid_params", "segments는 비어 있지 않은 목록이어야 합니다.")

    def mutate(doc: dict) -> list[str]:
        existing = {s["id"] for s in doc["segments"]}
        ids = []
        for raw in segments:
            seg = model.normalize_segment(raw, require_id=False)
            if "id" in seg:
                if seg["id"] in existing:
                    raise StudioError("invalid_params", f"이미 있는 id입니다: {seg['id']} (고치려면 update_segments)")
            else:
                seg["id"] = model.next_id(doc["segments"])
            seg = {"id": seg["id"], "start": seg["start"], "end": seg["end"], "kind": seg["kind"], "text": seg["text"]}
            doc["segments"].append(seg)
            existing.add(seg["id"])
            ids.append(seg["id"])
        return ids

    doc, ids, warnings = _apply(project_id, mutate)
    return _resp(doc, warnings, added=ids)


@tool_safe
def delete_segments(project_id: str, ids: list[str]) -> dict:
    if isinstance(ids, str):
        ids = [ids]
    if not isinstance(ids, list) or not ids:
        raise StudioError("invalid_params", "ids는 구간 id 목록이어야 합니다.")
    want = set(map(str, ids))

    def mutate(doc: dict) -> tuple[list[str], list[str]]:
        have = {s["id"] for s in doc["segments"]}
        doc["segments"] = [s for s in doc["segments"] if s["id"] not in want]
        return sorted(want & have), sorted(want - have)

    doc, (deleted, not_found), warnings = _apply(project_id, mutate)
    return _resp(doc, warnings, deleted=deleted, not_found=not_found)


# ------------------------------------------------------------------ import
def _read_text(p: Path) -> str:
    data = p.read_bytes()
    if len(data) > 20 * 1024 * 1024:
        raise StudioError("invalid_params", "자막 파일이 너무 큽니다(20MB 초과).")
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    for enc in ("utf-8-sig", "cp949"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


@tool_safe
def import_subtitles(project_id: str, path: str, lang: str, mode: str = "replace") -> dict:
    from ..subtitles import srt

    if not isinstance(lang, str) or not model.LANG_RE.match(lang):
        raise StudioError("invalid_params", f"lang이 올바르지 않습니다: {lang!r} (예: ko, en, roman)")
    if mode not in IMPORT_MODES:
        raise StudioError("invalid_params", f"mode는 {' 또는 '.join(IMPORT_MODES)}이어야 합니다.")
    _project(project_id)
    p = resolve_input(path)
    if not p.is_file():
        raise StudioError("input_not_found", f"자막 파일을 찾지 못했습니다: {p.as_posix()}")
    text = _read_text(p)
    is_vtt = p.suffix.lower() == ".vtt" or text.lstrip("\ufeff").startswith("WEBVTT")
    cues = srt.parse_vtt(text) if is_vtt else srt.parse_srt(text)
    if not cues:
        raise StudioError("invalid_params", f"자막 구간을 하나도 읽지 못했습니다: {p.name}",
                          "SRT(00:00:01,000 --> 00:00:02,000) 또는 VTT 형식인지 확인하세요.")
    stats = {"cues": len(cues), "merged": 0, "added": 0}

    def mutate(doc: dict) -> None:
        if mode == "replace":
            doc["segments"] = []
        dialogue = [s for s in doc["segments"] if s.get("kind", "dialogue") == "dialogue"]
        for c in cues:
            best, best_ratio = None, 0.0
            if mode == "merge_by_time":
                for s in dialogue:
                    ov = min(s["end"], c["end"]) - max(s["start"], c["start"])
                    if ov <= 0:
                        continue
                    ratio = ov / max(0.001, min(s["end"] - s["start"], c["end"] - c["start"]))
                    if ratio > best_ratio:
                        best, best_ratio = s, ratio
            if best is not None and best_ratio >= MERGE_OVERLAP:
                best.setdefault("text", {})[lang] = c["text"]
                stats["merged"] += 1
            else:
                seg = {"id": model.next_id(doc["segments"]), "start": model.r3(c["start"]),
                       "end": model.r3(c["end"]), "kind": "dialogue", "text": {lang: c["text"]}}
                doc["segments"].append(seg)
                dialogue.append(seg)
                stats["added"] += 1

    doc, _, warnings = _apply(project_id, mutate)
    return _resp(doc, warnings, mode=mode, lang=lang, format="vtt" if is_vtt else "srt", **stats)


# ------------------------------------------------------------------ checks & files
@tool_safe
def validate_subtitles(project_id: str, style: str) -> dict:
    from ..render import burn
    from ..subtitles import ass

    project = _project(project_id)
    doc = model.load_doc(project_id)
    segs = doc.get("segments") or []
    w, h = burn.frame_size(project)
    langs = list(project.get("subtitle_languages") or ["ko"])
    issues = model.validate_segments(segs, model.source_duration(project))
    issues += ass.check_layout(segs, ass.load_style(style), langs, w, h)
    counts: dict[str, int] = {}
    for i in issues:
        counts[i["type"]] = counts.get(i["type"], 0) + 1
    errors = sum(1 for i in issues if i["severity"] == "error")
    out = {"ok": True, "project_id": project_id, "style": style, "segments": len(segs), "frame": [w, h],
           "passed": errors == 0, "errors": errors, "warnings_count": len(issues) - errors, "counts": counts,
           "issues": issues[:MAX_ISSUES]}
    if len(issues) > MAX_ISSUES:
        out["truncated"] = True
    return out


@tool_safe
def build_subtitles(project_id: str, style: str) -> dict:
    from ..jobs.handlers_render import write_srts
    from ..render import burn
    from ..subtitles import ass

    s = load_settings()
    project = _project(project_id)
    doc = model.load_doc(project_id)
    segs = doc.get("segments") or []
    if not segs:
        raise StudioError("invalid_params", "자막 구간이 없습니다. import_subtitles 또는 add_segments를 먼저 하세요.")
    w, h = burn.frame_size(project)
    langs = list(project.get("subtitle_languages") or ["ko"])
    style_data = ass.load_style(style)
    errors = [i for i in model.validate_segments(segs, model.source_duration(project)) if i["severity"] == "error"]
    if errors:
        raise StudioError("subtitle_invalid", f"자막 규칙 위반 {len(errors)}건", "validate_subtitles로 확인하세요.",
                          issues=errors[:30])
    ass_text, faces = ass.build_ass(segs, style_data, langs, w, h, settings=s)
    out_dir = projects.project_dir(project_id, s) / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = Path((project.get("source") or {}).get("path") or "video").stem
    base = f"{safe_name(stem, 80)}_{safe_name(style_data.get('name') or 'style', 40)}"
    ass_path = out_dir / f"{base}.ass"
    tmp = ass_path.with_name(ass_path.name + ".part")
    tmp.write_text(ass_text, encoding="utf-8", newline="\n")
    os.replace(tmp, ass_path)
    projects.add_output(project_id, "ass", ass_path, settings=s)
    srts = write_srts(segs, langs, out_dir, base)
    for p in srts:
        projects.add_output(project_id, "srt", p, settings=s)
    return {"ok": True, "ass": ass_path.as_posix(), "srt": [p.as_posix() for p in srts],
            "fonts": [{"family": f.family, "ps_name": f.ps_name, "path": Path(f.path).as_posix()} for f in faces]}


def status() -> dict:
    return {"stage": "S03", "tools": len(TOOLS)}


TOOLS = [
    (import_subtitles, "Import an SRT or VTT file into the project's subtitle document as language `lang` "
                       "(e.g. ko, en, roman). mode=replace makes a new document; mode=merge_by_time puts each cue "
                       "into the existing dialogue segment it overlaps by >= 50% (else adds a new one). CapCut "
                       "auto captions can be exported as SRT and imported here. "
                       "Example: import_subtitles(project_id=\"...\", path=\"D:/lessons/03.srt\", lang=\"ko\")"),
    (get_segments, "Read subtitle segments page by page (limit <= 60, default 40). `langs` keeps only those "
                   "languages' text to make the response smaller. Returns total and next_offset (null at the end). "
                   "Example: get_segments(project_id=\"...\", offset=40, limit=40, langs=[\"ko\",\"en\"])"),
    (update_segments, "Partially update segments by id. `text` merges per language key (only the languages you "
                      "send change; an empty string removes that language). Unknown ids are listed in not_found. "
                      "Example: update_segments(project_id=\"...\", updates=[{\"id\":\"s0001\",\"text\":{\"en\":\"Hello\"}}])"),
    (add_segments, "Add segments ({start, end, kind=dialogue|key|note, text:{lang: str}}); ids are assigned "
                   "when missing. Example: add_segments(project_id=\"...\", segments=[{\"start\":12.3,\"end\":15,"
                   "\"kind\":\"key\",\"text\":{\"ko\":\"-아/어 주세요\",\"en\":\"please do\"}}])"),
    (delete_segments, "Delete segments by id. Example: delete_segments(project_id=\"...\", ids=[\"s0003\"])"),
    (validate_subtitles, "Check the subtitle document against a style: time rules, overlaps, real pixel-width "
                         "line overflow, glyphs missing from the font, reading speed. Returns counts per type and "
                         "up to 100 issues with segment ids. Example: validate_subtitles(project_id=\"...\", "
                         "style=\"lesson_ko_en\")"),
    (build_subtitles, "Write the ASS file and SRT files (one per language for YouTube CC, plus a combined one for "
                      "CapCut) into the project's out folder, without rendering video. "
                      "Example: build_subtitles(project_id=\"...\", style=\"lesson_ko_en\")"),
]


def register(mcp) -> None:
    for fn, desc in TOOLS:
        mcp.tool(description=desc)(fn)
