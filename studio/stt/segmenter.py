"""Build source-time subtitle segments from timed words."""

import re

from ..subtitles.model import r3

SENTENCE = re.compile(r"[.!?。？！][\"'”’）)]*$")


def _text(words, language):
    return ("" if language == "ja" else " ").join(w["word"] for w in words)


def segment_words(words, language, *, duration, max_chars=0, max_duration=0, pause_split=0.6):
    max_chars = max_chars or (28 if language in ("ko", "ja") else 70)
    max_duration = max_duration or 6.0
    words = sorted((w for w in words if w["word"].strip()), key=lambda w: (w["start"], w["end"]))
    groups = []
    pending = []

    def fits(group):
        return (group[-1]["end"] - group[0]["start"] <= max_duration
                and len(_text(group, language)) <= max_chars)

    for word in words:
        if pending and (SENTENCE.search(pending[-1]["word"])
                        or word["start"] - pending[-1]["end"] >= pause_split):
            groups.append(pending)
            pending = []
        pending.append(word)
        while len(pending) > 1 and not fits(pending):
            splits = [i for i in range(1, len(pending)) if i == 1 or fits(pending[:i])]

            def priority(i):
                gap = max(0, pending[i]["start"] - pending[i - 1]["end"])
                return gap, pending[i - 1]["word"].endswith((",", "，", "、")), i

            split = max(splits, key=priority)
            groups.append(pending[:split])
            pending = pending[split:]
    if pending:
        groups.append(pending)

    result = []
    for i, group in enumerate(groups):
        start = max(0, group[0]["start"])
        next_start = groups[i + 1][0]["start"] if i + 1 < len(groups) else duration
        ceiling = min(duration, next_start)
        end = min(ceiling, max(group[-1]["end"], start + 0.8))
        if i + 1 < len(groups) and 0.04 < ceiling - end < 0.3:
            end = min(start + max_duration, ceiling - 0.04)
        text = _text(group, language)
        if end - start < 0.8 and result:
            previous = result[-1]
            merged = ("" if language == "ja" else " ").join((previous["text"][language], text))
            if end - previous["start"] <= max_duration and len(merged) <= max_chars:
                previous.update(end=r3(end), text={language: merged})
                continue
        if r3(end) - r3(start) >= 0.5 - 1e-9:
            result.append({"id": f"s{len(result) + 1:04d}", "start": r3(start), "end": r3(end),
                           "kind": "dialogue", "text": {language: text}})
    return result


def transcript_words(segments):
    for segment in segments:
        yield from segment.get("words") or [
            {"start": segment["start"], "end": segment["end"], "word": segment["text"]}
        ]
