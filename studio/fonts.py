"""Font index (fontTools). Repo `fonts/` faces win over system faces.

Cache: `<data_root>/cache/fonts.json`, keyed by path + mtime + size.
"""

from __future__ import annotations

import difflib
import logging
import os
import threading
import time
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from .errors import StudioError
from .logging_setup import get_logger
from .settings import Settings, load_settings, read_json, write_json_atomic

log = get_logger("fonts")

FONT_EXTS = {".ttf", ".otf", ".ttc", ".otc"}
CACHE_VERSION = 1
WEIGHTS = {
    "thin": 100, "hairline": 100,
    "extralight": 200, "ultralight": 200,
    "light": 300,
    "regular": 400, "normal": 400, "book": 400,
    "medium": 500,
    "semibold": 600, "demibold": 600,
    "bold": 700,
    "extrabold": 800, "ultrabold": 800, "heavy": 900,
    "black": 900,
}
WEIGHT_NAMES = {100: "Thin", 200: "ExtraLight", 300: "Light", 400: "Regular", 500: "Medium",
                600: "SemiBold", 700: "Bold", 800: "ExtraBold", 900: "Black"}
EN_US = 0x0409


@dataclass
class FontFace:
    path: str
    index: int
    family: str
    aliases: list[str] = field(default_factory=list)
    subfamily: str = ""
    legacy_family: str = ""
    full_name: str = ""
    ps_name: str = ""
    weight: int = 400
    italic: bool = False
    coverage: list[str] = field(default_factory=list)
    source: str = "system"
    warning: str = ""

    def names(self) -> list[str]:
        out = [self.family, *self.aliases]
        if self.legacy_family and self.legacy_family not in out:
            out.append(self.legacy_family)
        return out

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        if not d["warning"]:
            d.pop("warning")
        return d


def weight_value(weight: str | int) -> int:
    if isinstance(weight, int):
        return weight
    w = str(weight or "Regular").strip().lower().replace("-", "").replace(" ", "").replace("_", "")
    if w.isdigit():
        return int(w)
    if w not in WEIGHTS:
        raise StudioError("invalid_params", f"알 수 없는 굵기 이름입니다: {weight}",
                          "Thin, ExtraLight, Light, Regular, Medium, SemiBold, Bold, ExtraBold, Black 중 하나를 쓰세요.")
    return WEIGHTS[w]


def weight_name(value: int) -> str:
    near = min(WEIGHT_NAMES, key=lambda k: abs(k - value))
    return WEIGHT_NAMES[near]


# ------------------------------------------------------------------ parsing
def _name_records(font, name_id: int) -> list[tuple[int, int, str]]:
    out = []
    if "name" not in font:
        return out
    for rec in font["name"].names:
        if rec.nameID != name_id:
            continue
        try:
            text = rec.toUnicode().strip()
        except Exception:  # noqa: BLE001 - undecodable record: skip it
            continue
        if text:
            out.append((rec.platformID, rec.langID, text))
    return out


def _pick_english(records: list[tuple[int, int, str]]) -> str:
    for plat, lang, text in records:
        if plat == 3 and lang == EN_US:
            return text
    for plat, lang, text in records:
        if plat == 1 and lang == 0:
            return text
    for plat, lang, text in records:
        if plat == 3 and (lang & 0xFF) == 0x09:  # any English
            return text
    return records[0][2] if records else ""


def _face_from_font(font, path: Path, index: int, source: str) -> FontFace:
    typo = _name_records(font, 16)
    legacy = _name_records(font, 1)
    fam_records = typo or legacy
    family = _pick_english(fam_records)
    aliases: list[str] = []
    for _, _, text in fam_records + legacy:
        if text != family and text not in aliases:
            aliases.append(text)
    subfamily = _pick_english(_name_records(font, 17) or _name_records(font, 2))
    legacy_family = _pick_english(legacy)
    weight = 400
    italic = False
    if "OS/2" in font:
        os2 = font["OS/2"]
        weight = int(getattr(os2, "usWeightClass", 400) or 400)
        italic = bool(getattr(os2, "fsSelection", 0) & 0x01)
    if "head" in font and not italic:
        italic = bool(getattr(font["head"], "macStyle", 0) & 0x02)
    if weight < 100:  # some old fonts store 1..9
        weight *= 100
    coverage: list[str] = []
    try:
        cmap = font.getBestCmap() or {}
    except Exception:  # noqa: BLE001 - broken cmap: no coverage info
        cmap = {}
    if 0xAC00 in cmap:
        coverage.append("ko")
    if 0x3042 in cmap:
        coverage.append("ja")
    if 0x0041 in cmap:
        coverage.append("latin")
    return FontFace(
        path=path.as_posix(), index=index, family=family or path.stem, aliases=aliases,
        subfamily=subfamily, legacy_family=legacy_family,
        full_name=_pick_english(_name_records(font, 4)), ps_name=_pick_english(_name_records(font, 6)),
        weight=weight, italic=italic, coverage=coverage, source=source,
    )


def parse_font_file(path: Path, source: str) -> list[FontFace]:
    from fontTools.ttLib import TTCollection, TTFont  # lazy import

    # fontTools warns about harmless quirks (timestamps, post table) through the root
    # logger's last-resort stderr handler; keep them out of the console.
    logging.getLogger("fontTools").setLevel(logging.ERROR)
    faces: list[FontFace] = []
    suffix = path.suffix.lower()
    if suffix in (".ttc", ".otc"):
        coll = TTCollection(str(path), lazy=True)
        try:
            for i, font in enumerate(coll.fonts):
                faces.append(_face_from_font(font, path, i, source))
        finally:
            coll.close()
    else:
        font = TTFont(str(path), lazy=True, fontNumber=0)
        try:
            faces.append(_face_from_font(font, path, 0, source))
        finally:
            font.close()
    return faces


# ------------------------------------------------------------------ scanning
def font_sources(settings: Settings) -> list[tuple[Path, str]]:
    dirs: list[tuple[Path, str]] = [(d, "repo") for d in settings.font_dirs]
    if settings.get("include_system_fonts", True):
        if os.name == "nt":
            windir = os.environ.get("WINDIR", r"C:\Windows")
            dirs.append((Path(windir) / "Fonts", "system"))
            local = os.environ.get("LOCALAPPDATA")
            if local:
                dirs.append((Path(local) / "Microsoft" / "Windows" / "Fonts", "system"))
        else:
            for d in ("/usr/share/fonts", "/usr/local/share/fonts", str(Path.home() / ".fonts"),
                      str(Path.home() / ".local/share/fonts"), "/Library/Fonts", "/System/Library/Fonts"):
                dirs.append((Path(d), "system"))
    return dirs


def _iter_font_files(root: Path):
    if not root.is_dir():
        return
    for dirpath, _dirnames, filenames in os.walk(root):
        for fn in filenames:
            if os.path.splitext(fn)[1].lower() in FONT_EXTS:
                yield Path(dirpath) / fn


_index_lock = threading.Lock()
_memory: dict[str, Any] = {"key": None, "faces": None}


def scan(settings: Settings | None = None, force: bool = False) -> list[FontFace]:
    """Index all fonts. Re-parses only files whose path/mtime/size changed."""
    s = settings or load_settings()
    cache_path = s.cache_dir / "fonts.json"
    cache: dict[str, Any] = {}
    if not force and cache_path.exists():
        try:
            data = read_json(cache_path)
            if data.get("version") == CACHE_VERSION:
                cache = data.get("files", {})
        except (OSError, ValueError):
            log.warning("font cache unreadable, rebuilding", exc_info=True)
    new_files: dict[str, Any] = {}
    faces: list[FontFace] = []
    seen: set[str] = set()
    changed = False
    t0 = time.monotonic()
    for root, source in font_sources(s):
        for fp in _iter_font_files(root):
            key = os.path.normcase(str(fp.resolve()))
            if key in seen:
                continue
            seen.add(key)
            try:
                st = fp.stat()
            except OSError:
                continue
            entry = cache.get(key)
            if entry and entry.get("mtime") == st.st_mtime and entry.get("size") == st.st_size \
                    and entry.get("source") == source:
                new_files[key] = entry
            else:
                changed = True
                try:
                    parsed = parse_font_file(fp, source)
                    entry = {"mtime": st.st_mtime, "size": st.st_size, "source": source,
                             "faces": [f.to_dict() for f in parsed]}
                except Exception as exc:  # noqa: BLE001 - broken font: skip + log
                    log.warning("skipping broken font %s: %s", fp, exc)
                    entry = {"mtime": st.st_mtime, "size": st.st_size, "source": source,
                             "faces": [], "error": f"{type(exc).__name__}: {exc}"}
                new_files[key] = entry
            for fd in entry.get("faces", []):
                fd = {k: v for k, v in fd.items() if k in FontFace.__dataclass_fields__}
                faces.append(FontFace(**fd))
    if changed or set(new_files) != set(cache):
        try:
            write_json_atomic(cache_path, {"version": CACHE_VERSION, "files": new_files})
        except OSError:
            log.warning("could not write font cache", exc_info=True)
    log.info("font scan: %d faces in %.2fs (changed=%s)", len(faces), time.monotonic() - t0, changed)
    return faces


def get_index(settings: Settings | None = None, refresh: bool = False) -> list[FontFace]:
    """In-process memo on top of `scan` (the disk cache still validates mtimes on refresh)."""
    s = settings or load_settings()
    key = (str(s.path), tuple(map(str, s.font_dirs)), bool(s.get("include_system_fonts", True)),
           str(s.cache_dir))
    with _index_lock:
        if refresh or _memory["key"] != key or _memory["faces"] is None:
            _memory["faces"] = scan(s)
            _memory["key"] = key
        return list(_memory["faces"])


def _sort_key(face: FontFace) -> tuple:
    return (0 if face.source == "repo" else 1, face.path, face.index)


# ------------------------------------------------------------------ lookup
def families(faces: list[FontFace]) -> dict[str, list[FontFace]]:
    """Group faces by family; repo faces come first inside each group."""
    groups: dict[str, list[FontFace]] = {}
    for f in sorted(faces, key=_sort_key):
        groups.setdefault(f.family, []).append(f)
    return groups


def resolve(font: str, weight: str | int = "Regular", italic: bool = False,
            settings: Settings | None = None, faces: list[FontFace] | None = None) -> FontFace:
    """Best face for a family name or alias (case-insensitive) and a weight."""
    if not font or not str(font).strip():
        raise StudioError("invalid_params", "폰트 이름이 비어 있습니다.")
    want = weight_value(weight)
    faces = faces if faces is not None else get_index(settings)
    needle = str(font).strip().casefold()
    matches = [f for f in faces if any(n.casefold() == needle for n in f.names())]
    if not matches:
        all_names = sorted({n for f in faces for n in f.names()})
        folded = {n.casefold(): n for n in all_names}
        close = difflib.get_close_matches(needle, list(folded), n=3, cutoff=0.4)
        candidates = [folded[c] for c in close]
        if len(candidates) < 3:
            for n in all_names:
                if needle in n.casefold() and n not in candidates:
                    candidates.append(n)
                if len(candidates) >= 3:
                    break
        hint = ("비슷한 폰트: " + ", ".join(candidates)) if candidates else \
            "fonts 폴더에 TTF/OTF 파일을 넣거나 list_fonts로 사용 가능한 이름을 확인하세요."
        raise StudioError("font_not_found", f"폰트를 찾지 못했습니다: {font}", hint, candidates=candidates)
    has_repo = any(f.source == "repo" for f in matches)
    if has_repo:
        matches = [f for f in matches if f.source == "repo"]
    best = min(matches, key=lambda f: (abs(f.weight - want), f.italic != bool(italic), _sort_key(f)))
    warnings = []
    if abs(best.weight - want) > 100:
        warnings.append(f"{best.family}에 {weight_name(want)}({want}) 굵기가 없어 "
                        f"{weight_name(best.weight)}({best.weight})를 사용합니다.")
    if best.italic != bool(italic):
        warnings.append(f"{best.family}에 {'기울임' if italic else '보통'} 글꼴이 없어 대신 사용합니다.")
    return replace(best, warning=" ".join(warnings))


def summarize(faces: list[FontFace]) -> dict[str, int]:
    fams = families(faces)
    return {
        "faces": len(faces),
        "families": len(fams),
        "repo_faces": sum(1 for f in faces if f.source == "repo"),
        "system_faces": sum(1 for f in faces if f.source == "system"),
        "korean_families": sum(1 for g in fams.values() if any("ko" in f.coverage for f in g)),
        "japanese_families": sum(1 for g in fams.values() if any("ja" in f.coverage for f in g)),
    }


def list_families(query: str = "", offset: int = 0, limit: int = 50,
                  settings: Settings | None = None) -> dict[str, Any]:
    faces = get_index(settings)
    q = (query or "").strip().casefold()
    items = []
    for fam, group in sorted(families(faces).items(), key=lambda kv: (
            0 if any(f.source == "repo" for f in kv[1]) else 1, kv[0].casefold())):
        aliases = sorted({a for f in group for a in f.aliases if a != fam})
        if q and q not in fam.casefold() and not any(q in a.casefold() for a in aliases):
            continue
        styles = sorted({(f.weight, f.italic) for f in group})
        items.append({
            "family": fam,
            "aliases": aliases,
            "weights": [{"weight": w, "name": weight_name(w), "italic": it} for w, it in styles],
            "sources": sorted({f.source for f in group}),
            "coverage": sorted({c for f in group for c in f.coverage}),
        })
    return {"total": len(items), "offset": offset, "limit": limit, "fonts": items[offset:offset + limit]}
