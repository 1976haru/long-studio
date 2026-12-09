"""Title markup: `*accent*`, newline (real or the two characters `\\n`), `\\*` = literal star.

`parse()` returns a list of (char, accent) pairs; a hard break is ("\\n", False).
An unmatched `*` is kept as a literal star.
"""

from __future__ import annotations

Chars = list[tuple[str, bool]]


def parse(text: str) -> Chars:
    s = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    tokens: list[tuple[str, str]] = []  # (kind, value): ch | star | nl
    i = 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s) and s[i + 1] in "*n\\":
            nxt = s[i + 1]
            tokens.append(("nl", "\n") if nxt == "n" else ("ch", nxt))
            i += 2
            continue
        if c == "*":
            tokens.append(("star", "*"))
        elif c == "\n":
            tokens.append(("nl", "\n"))
        else:
            tokens.append(("ch", c))
        i += 1
    stars = [k for k, (kind, _) in enumerate(tokens) if kind == "star"]
    if len(stars) % 2:  # unmatched last star is literal
        tokens[stars[-1]] = ("ch", "*")
    out: Chars = []
    accent = False
    for kind, val in tokens:
        if kind == "star":
            accent = not accent
        elif kind == "nl":
            out.append(("\n", False))
        else:
            out.append((val, accent))
    return out


def plain(chars: Chars) -> str:
    return "".join(c for c, _ in chars)


def spans(chars: Chars) -> list[tuple[str, bool]]:
    """Merge consecutive chars with the same accent flag."""
    out: list[tuple[str, bool]] = []
    for c, a in chars:
        if out and out[-1][1] == a:
            out[-1] = (out[-1][0] + c, a)
        else:
            out.append((c, a))
    return out
