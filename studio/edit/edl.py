"""Validate and normalize source-time edit plans."""

import math
from pathlib import Path

from .. import ffmpeg, paths
from ..errors import StudioError


def number(value, low, high, label):
    if (isinstance(value, bool) or not isinstance(value, (float, int))
            or not math.isfinite(value) or not low <= value <= high):
        raise StudioError("invalid_params", f"{label} 범위는 {low}~{high}입니다.")
    return float(value)


def normalize(plan, duration, settings=None):
    if not isinstance(plan, dict) or plan.get("schema", "edl.v1") != "edl.v1":
        raise StudioError("invalid_params", "edl.v1 편집 계획이 필요합니다.")
    keep = plan.get("keep", [])
    if not isinstance(keep, list):
        raise StudioError("invalid_params", "keep은 목록이어야 합니다.")
    ranges = []
    for interval in keep:
        if not isinstance(interval, dict):
            raise StudioError("invalid_params", "keep 원소는 start와 end가 있는 객체여야 합니다.")
        start = number(interval.get("start"), 0, duration, "start")
        end = number(interval.get("end"), 0, duration, "end")
        if end - start < 0.2 - 1e-9 or (ranges and start < ranges[-1]["end"]):
            raise StudioError("invalid_params", "유지 구간은 0.2초 이상이며 순서대로 겹치지 않아야 합니다.")
        if ranges and start - ranges[-1]["end"] < 0.05 - 1e-9:
            ranges[-1]["end"] = end
        else:
            ranges.append({"start": start, "end": end})
    out = {"schema": "edl.v1", "keep": ranges,
           "audio_crossfade_ms": number(plan.get("audio_crossfade_ms", 10), 0, 100, "audio_crossfade_ms")}
    for key in ("intro", "outro", "logo", "bgm"):
        if key not in plan:
            continue
        item = plan[key]
        if not isinstance(item, dict) or not isinstance(item.get("path"), str) or not item["path"]:
            raise StudioError("invalid_params", f"{key} 파일 경로가 필요합니다.")
        path = paths.resolve_input(item["path"], settings)
        if not path.is_file():
            raise StudioError("invalid_params", f"{key}는 파일이어야 합니다.")
        out[key] = {**item, "path": str(path)}
    if logo := out.get("logo"):
        if Path(logo["path"]).suffix.lower() != ".png":
            raise StudioError("invalid_params", "로고는 PNG이어야 합니다.")
        if logo.setdefault("position", "top-right") not in ("top-left", "top-right", "bottom-left", "bottom-right"):
            raise StudioError("invalid_params", "로고 위치를 확인하세요.")
        for key, default, min_value, max_value in (("scale", .1, .001, 1), ("opacity", .9, 0, 1),
                                                   ("margin", 32, 0, 4096)):
            logo[key] = number(logo.get(key, default), min_value, max_value, key)
    if bgm := out.get("bgm"):
        for key, default, low, high in (("volume_db", -22, -60, 0), ("duck_db", -10, -60, 0),
                                         ("fade_in", 2, 0, 300), ("fade_out", 3, 0, 300)):
            bgm[key] = number(bgm.get(key, default), low, high, key)
        for key in ("loop", "duck"):
            if not isinstance(bgm.setdefault(key, True), bool):
                raise StudioError("invalid_params", f"{key}는 true 또는 false여야 합니다.")
    cards = plan.get("title_cards", [])
    if not isinstance(cards, list):
        raise StudioError("invalid_params", "title_cards는 목록이어야 합니다.")
    out["title_cards"] = []
    for card in cards:
        if not isinstance(card, dict) or not isinstance(card.get("text"), str):
            raise StudioError("invalid_params", "타이틀 카드에 text가 필요합니다.")
        out["title_cards"].append({"text": card["text"], "at": number(card.get("at"), 0, duration, "at"),
                                   "duration": number(card.get("duration"), 0.3, duration + 60, "duration")})
    return out


def effective_keep(plan, duration):
    return plan["keep"] or [{"start": 0.0, "end": duration}]


def media_info(plan, ffprobe=None):
    result = {}
    for key in ("intro", "outro", "bgm"):
        if key in plan:
            info = ffmpeg.probe(plan[key]["path"], ffprobe, timeout=5)
            if (key == "bgm" and not info["has_audio"]) or (key != "bgm" and not info["vcodec"]):
                raise StudioError("invalid_params", f"{key}에 필요한 미디어 스트림이 없습니다.")
            result[key] = info
    return result
