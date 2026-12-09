"""Lazy faster-whisper adapter and the deterministic integration fixture."""

import importlib.util
import inspect
import os
from importlib.metadata import version
from pathlib import Path

from ..settings import read_json


def available():
    return importlib.util.find_spec("faster_whisper") is not None


def cuda_available():
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except (ImportError, OSError, RuntimeError):
        return False


def status(settings):
    installed = available()
    return {"stage": "S04", "available": installed,
            "version": version("faster-whisper") if installed else None,
            "cuda": cuda_available() if installed else False,
            "model": settings.get("stt.model")}


def recognize(ctx, language, requested_model, duration):
    fake = os.environ.get("LONG_STUDIO_STT_FAKE")
    if fake:
        value = read_json(Path(fake))
        return _collect(ctx, value["segments"], duration), value["language"], value["model"], "fake", []

    from faster_whisper import WhisperModel

    options = ctx.settings.get("stt")
    device = options["device"]
    if device == "auto":
        device = "cuda" if cuda_available() else "cpu"
    cpu_model = options["cpu_fallback_model"]
    model = requested_model or (cpu_model if device == "cpu" else options["model"])
    cache = ctx.settings.cache_dir / "models"
    cache.mkdir(parents=True, exist_ok=True)
    glossary = ", ".join(map(str, ctx.project.get("glossary") or []))[:200] or None

    def run(model_name, target, compute):
        ctx.progress(0.1, "모델 내려받는 중(최초 1회)")
        recognizer = WhisperModel(model_name, device=target, compute_type=compute, download_root=str(cache))
        ctx.check_cancel()
        kwargs = dict(word_timestamps=True, vad_filter=True, beam_size=5,
                      language=None if language == "auto" else language, initial_prompt=glossary)
        if "hotwords" in inspect.signature(recognizer.transcribe).parameters:
            kwargs["hotwords"] = glossary
        segments, info = recognizer.transcribe(str(ctx.workdir / "audio.wav"), **kwargs)
        return _collect(ctx, segments, duration), info.language

    warnings = []
    compute = options["compute_type"]
    try:
        segments, detected = run(model, device, ("float16" if device == "cuda" else "int8")
                                 if compute == "auto" else compute)
    except (RuntimeError, OSError, ValueError) as exc:
        if device != "cuda" or not any(key in str(exc).lower() for key in
                                      ("cuda", "cublas", "cudnn", "float16")):
            raise
        ctx.log(str(exc))
        warnings.append("CUDA 음성인식 실패로 CPU를 사용했습니다. faster-whisper README의 Windows GPU 설치 안내를 참고하세요.")
        device, model = "cpu", cpu_model
        segments, detected = run(model, device, "int8")
    return segments, detected, model, device, warnings


def _get(value, name, default=None):
    return value.get(name, default) if isinstance(value, dict) else getattr(value, name, default)


def _collect(ctx, segments, duration):
    result = []
    for segment in segments:
        ctx.check_cancel()
        words = [{"start": float(_get(w, "start")), "end": float(_get(w, "end")),
                  "word": _get(w, "word").strip(), "prob": float(_get(w, "probability", _get(w, "prob", 0)))}
                 for w in _get(segment, "words") or []]
        end = float(_get(segment, "end"))
        result.append({"start": float(_get(segment, "start")), "end": end,
                       "text": _get(segment, "text").strip(), "words": words})
        ctx.progress(0.1 + 0.85 * min(1, end / duration), "음성인식 중")
    ctx.check_cancel()
    return result
