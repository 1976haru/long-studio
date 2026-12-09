"""Extract suggestions from silence logs and isolated transcript words."""

import re


def suggestions(lines, duration, words=(), fillers=()):
    candidates = []
    start = None
    for line in lines:
        match = re.search(r"silence_(start|end):\s*(-?[\d.]+)", line)
        if not match:
            continue
        event, value = match.group(1), float(match.group(2))
        if event == "start":
            start = value
        elif start is not None:
            candidates.append((max(0, start + .15), min(duration, value - .15), "silence", .95))
            start = None
    if start is not None:
        candidates.append((max(0, start + .15), duration - .15, "silence", .95))
    words = sorted(words, key=lambda w: w["start"])
    for i, word in enumerate(words):
        start, end = word["start"], word["end"]
        before = words[i - 1]["end"] if i else 0
        after = words[i + 1]["start"] if i + 1 < len(words) else duration
        if word["word"].strip() in fillers and start - before >= .2 and after - end >= .2:
            candidates.append((start, end, "filler", .75))
    return [dict(start=round(a, 3), end=round(b, 3), reason=reason, confidence=confidence)
            for a, b, reason, confidence in sorted(candidates) if b > a]


def proposed_keep(candidates, duration):
    keep = []
    cursor = 0.0
    for candidate in candidates:
        start, end = candidate["start"], candidate["end"]
        if start - cursor >= .2 - 1e-9:
            keep.append({"start": cursor, "end": start})
        cursor = max(cursor, end)
    if duration - cursor >= .2 - 1e-9:
        keep.append({"start": cursor, "end": duration})
    return keep
