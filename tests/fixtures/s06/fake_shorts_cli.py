"""Fake shorts_cli.py for tests: JSON Lines on stdout (plus one non-JSON line), stdin "cancel".
Switches (environment): FAKE_SHORTS_SCHEMA (version job_schema), FAKE_SHORTS_SLOW=1 (render waits for cancel)."""

import json
import os
import sys
import threading
import time
from pathlib import Path

cancel = threading.Event()


def emit(**ev):
    sys.stdout.write(json.dumps(ev, ensure_ascii=True) + "\n")
    sys.stdout.flush()


def watch_stdin():
    for line in sys.stdin:
        if line.strip().lower() == "cancel":
            cancel.set()
            return
    cancel.set()  # EOF = cancel


def load_job(argv):
    return json.loads(Path(argv[argv.index("--job") + 1]).read_text(encoding="utf-8-sig"))


def main(argv):
    cmd = argv[1]
    if cmd == "version":
        emit(event="version", engine="shorts", version="0.0.0-fake",
             job_schema=os.environ.get("FAKE_SHORTS_SCHEMA", "shorts_job.v1"))
        return 0
    threading.Thread(target=watch_stdin, daemon=True).start()
    if cmd == "analyze":
        dur = float(argv[argv.index("--duration") + 1])
        print("loading librosa ... (not json)", flush=True)
        emit(event="highlights", audio=argv[argv.index("--audio") + 1], audio_duration=200.0,
             items=[{"rank": r, "start": 10.0 * r, "end": 10.0 * r + dur, "duration": dur, "score": 0.5 - r / 10,
                     "reason": f"TOP {r}"} for r in (1, 2, 3)])
        return 0
    job = load_job(argv)
    sys.stderr.write("stderr log line from fake engine\n")
    if cmd == "render":
        if job.get("schema") != "shorts_job.v1":
            emit(event="error", ok=False, code="invalid_job", message="schema mismatch")
            return 2
        if "fail" in Path(job["audio"]).name:
            emit(event="error", ok=False, code="invalid_job", message="음원에 오디오 스트림이 없습니다.")
            return 2
        if "boom" in Path(job["audio"]).name:
            emit(event="error", ok=False, code="render_failed", message="FFmpeg failed (fake)")
            return 4
        print("this line is not JSON", flush=True)
        emit(event="start", job="x", audio=job["audio"], background=job["background"], start=12.0,
             duration=job.get("duration", 45))
        steps = 400 if os.environ.get("FAKE_SHORTS_SLOW") == "1" else 5
        for i in range(steps + 1):
            if cancel.is_set():
                emit(event="error", ok=False, code="cancelled", message="cancelled")
                return 5
            emit(event="progress", value=round(i / steps, 4))
            time.sleep(0.05)
        out = Path(job["output"])
        out.write_bytes(b"fake mp4 " + json.dumps(job).encode("utf-8"))
        emit(event="result", ok=True, output=str(out), duration=45.02, start=12.0, fit_mode=job.get("fit_mode"),
             background_had_audio=False, warnings=[], elapsed_sec=0.3, use_nvenc=job.get("use_nvenc"))
        sys.stderr.write("stderr final line from fake engine")
        return 0
    if cmd == "batch":
        outdir = Path(job["output_dir"])
        audios = job.get("audio_files") or sorted(str(p) for p in Path(job["audio_dir"]).iterdir())
        emit(event="batch_start", total=len(audios), output_dir=str(outdir), assign=job.get("assign"), seed=1,
             csv=str(outdir / "log.csv"))
        done = failed = 0
        for i, a in enumerate(audios, 1):
            emit(event="item_start", index=i, total=len(audios), audio=a, background="bg", video_offset=0)
            if "fail" in Path(a).name:
                failed += 1
                emit(event="item_result", index=i, ok=False, code="invalid_job", message="bad audio")
                continue
            out = outdir / f"{Path(a).stem}_short.mp4"
            out.write_bytes(b"fake")
            done += 1
            emit(event="progress", index=i, value=1.0, overall=round(i / len(audios), 4))
            emit(event="item_result", index=i, ok=True, output=str(out), start=1.0, elapsed_sec=0.1, warnings=[])
        emit(event="batch_result", ok=failed == 0, done=done, failed=failed, skipped=0, csv=str(outdir / "log.csv"),
             elapsed_sec=0.5, warnings=[])
        return 0 if failed == 0 else 6
    emit(event="error", ok=False, code="invalid_job", message=f"unknown command {cmd}")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
