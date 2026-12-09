"""Install project fonts only when explicitly invoked from the console."""

import os
import shutil
from pathlib import Path

from ..fonts import parse_font_file
from ..settings import REPO_ROOT

REGISTRY = r"Software\Microsoft\Windows NT\CurrentVersion\Fonts"


def install(source, target, registered, register, notify):
    target.mkdir(parents=True, exist_ok=True)
    copied = skipped = errors = 0
    for path in sorted(source.iterdir()):
        if not path.is_file() or path.suffix.lower() not in (".ttf", ".otf", ".ttc", ".otc"):
            continue
        faces = parse_font_file(path, "project")
        kind = "OpenType" if path.suffix.lower() in (".otf", ".otc") else "TrueType"
        names = {f"{face.full_name or face.family} ({kind})" for face in faces}
        if not names:
            errors += 1
            continue
        missing = {name for name in names if name.casefold() not in registered}
        if not missing:
            skipped += 1
            continue
        destination = target / path.name
        if not destination.exists():
            partial = destination.with_suffix(destination.suffix + ".part")
            try:
                shutil.copyfile(path, partial)
                os.replace(partial, destination)
            finally:
                partial.unlink(missing_ok=True)
        for name in sorted(missing):
            register(name, str(destination))
            registered.add(name.casefold())
        copied += 1
    if copied:
        notify()
    return copied, skipped, errors


def main():
    if os.name != "nt":
        print("Windows is required.")
        return 1
    import ctypes
    import winreg

    def notify():
        result = ctypes.c_size_t()
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001D, 0, 0, 0x0002, 1000, ctypes.byref(result))

    known = set()
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, REGISTRY) as key:
                for i in range(winreg.QueryInfoKey(key)[1]):
                    name, _, _ = winreg.EnumValue(key, i)
                    known.add(name.casefold())
        except FileNotFoundError:
            continue
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REGISTRY) as key:
            counts = install(REPO_ROOT / "fonts", Path(os.environ["LOCALAPPDATA"]) / "Microsoft/Windows/Fonts",
                             known, lambda name, path: winreg.SetValueEx(key, name, 0, winreg.REG_SZ, path), notify)
    except OSError as exc:
        print(f"Font installation failed: {exc}")
        return 1
    print(f"Installed: {counts[0]}. Skipped: {counts[1]}. Invalid: {counts[2]}. Restart CapCut.")
    return int(counts[2] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
