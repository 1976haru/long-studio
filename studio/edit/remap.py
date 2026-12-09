"""Map source intervals to output intervals, excluding removed footage."""

from dataclasses import dataclass


@dataclass(frozen=True)
class TimeMap:
    intervals: list[dict]

    def remap(self, segments, limit=float("inf")):
        result = []
        for segment in segments:
            start, end = segment["start"], segment["end"]
            mapped_start = mapped_end = None
            for row in self.intervals:
                a = max(start, row["source_start"])
                b = min(end, row["source_end"])
                if a >= b:
                    continue
                shift = row["output_start"] - row["source_start"]
                if mapped_start is None:
                    mapped_start = a + shift
                mapped_end = min(limit, b + shift)
            if mapped_start is not None and mapped_end - mapped_start >= 0.3 - 1e-9:
                result.append({**segment, "start": round(mapped_start, 3), "end": round(mapped_end, 3)})
        return result


def build_map(keep, intro_duration=0.0):
    rows = []
    cursor = intro_duration
    for interval in keep:
        start, end = interval["start"], interval["end"]
        next_cursor = cursor + end - start
        rows.append({"source_start": start, "source_end": end, "output_start": cursor, "output_end": next_cursor})
        cursor = next_cursor
    return TimeMap(rows)
