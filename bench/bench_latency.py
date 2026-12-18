#!/usr/bin/env python3
"""Benchmark SenseVoice inference latency and process RSS.

Measures wall time per utterance and wall time per second of audio (RTF),
with N real-length WAV files x M repeats. Also reports process RSS after
model load, after inference, and peak RSS (Linux /proc when available).
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import resource
import subprocess
import sys
import time
import wave
from pathlib import Path
from typing import Any, Optional

import numpy as np

for _candidate in (Path(__file__).resolve().parents[1], Path.cwd(), Path("/app")):
    if (_candidate / "sensevoice_engine.py").exists() and str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

from sensevoice_engine import SenseVoiceEngine  # noqa: E402


def _proc_status_kb(key: str) -> Optional[int]:
    try:
        with open("/proc/self/status", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith(f"{key}:"):
                    return int(line.split()[1])
    except OSError:
        return None
    return None


def current_rss_mb() -> Optional[float]:
    kb = _proc_status_kb("VmRSS")
    if kb is not None:
        return kb / 1024.0
    try:
        out = subprocess.check_output(["ps", "-o", "rss=", "-p", str(os.getpid())], text=True)
        return int(out.strip()) / 1024.0
    except Exception:
        return None


def peak_rss_mb() -> Optional[float]:
    kb = _proc_status_kb("VmHWM")
    if kb is not None:
        return kb / 1024.0
    ru_maxrss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        return ru_maxrss / (1024.0 * 1024.0)
    return ru_maxrss / 1024.0


def read_wav(path: str) -> tuple[bytes, int, float]:
    with wave.open(path, "rb") as wav:
        if wav.getnchannels() != 1 or wav.getsampwidth() != 2:
            raise SystemExit(f"{path}: expected 16-bit mono PCM WAV")
        rate = wav.getframerate()
        frames = wav.getnframes()
        pcm = wav.readframes(frames)
    return pcm, rate, frames / float(rate)


def _stats(values: list[float]) -> dict[str, float]:
    arr = np.asarray(values, dtype=np.float64)
    return {
        "mean": float(np.mean(arr)),
        "p50": float(np.percentile(arr, 50)),
        "p95": float(np.percentile(arr, 95)),
        "min": float(np.min(arr)),
        "max": float(np.max(arr)),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark SenseVoice latency and RSS")
    parser.add_argument("--model", default=os.environ.get("MODEL_PATH", "/app/model/model.int8.onnx"))
    parser.add_argument("--tokens", default=os.environ.get("TOKENS_PATH", "/app/model/tokens.txt"))
    parser.add_argument("--wav", nargs="+", required=True, help="One or more 16-bit mono PCM WAV files")
    parser.add_argument("--repeats", type=int, default=10, help="Timed repetitions per WAV")
    parser.add_argument("--warmup", type=int, default=2, help="Untimed warm-up runs per WAV")
    parser.add_argument("--num-threads", type=int, default=int(os.environ.get("NUM_THREADS", "4")))
    parser.add_argument("--language", default="yue-HK", help="OpenCC language hint")
    parser.add_argument("--no-itn", action="store_true", help="Disable --use-itn (default: enabled, like server)")
    parser.add_argument("--label", default="unspecified")
    parser.add_argument("--output-json", default=None)
    args = parser.parse_args()

    use_itn = not args.no_itn
    t0 = time.perf_counter()
    engine = SenseVoiceEngine.load(
        args.model,
        args.tokens,
        num_threads=args.num_threads,
        use_itn=use_itn,
    )
    model_load_s = time.perf_counter() - t0
    rss_after_load_mb = current_rss_mb()

    files: list[dict[str, Any]] = []
    all_latencies_ms: list[float] = []
    all_wall_per_audio_s: list[float] = []

    for wav_path in args.wav:
        pcm, rate, duration_s = read_wav(wav_path)
        for _ in range(args.warmup):
            engine.transcribe(pcm, sample_rate=rate, language=args.language)

        latencies_ms: list[float] = []
        wall_per_audio_s: list[float] = []
        last_text = ""
        last_tags: dict[str, Any] = {}
        for _ in range(args.repeats):
            start = time.perf_counter()
            last_text, last_tags = engine.transcribe(pcm, sample_rate=rate, language=args.language)
            elapsed = time.perf_counter() - start
            latencies_ms.append(elapsed * 1000.0)
            wall_per_audio_s.append(elapsed / duration_s if duration_s > 0 else float("nan"))

        all_latencies_ms.extend(latencies_ms)
        all_wall_per_audio_s.extend(wall_per_audio_s)
        latency_stats = _stats(latencies_ms)
        ratio_stats = _stats(wall_per_audio_s)
        files.append(
            {
                "wav": str(wav_path),
                "duration_s": round(duration_s, 3),
                "sample_rate": rate,
                "repeats": args.repeats,
                "latency_ms": {
                    "mean": round(latency_stats["mean"], 2),
                    "p50": round(latency_stats["p50"], 2),
                    "p95": round(latency_stats["p95"], 2),
                    "min": round(latency_stats["min"], 2),
                    "max": round(latency_stats["max"], 2),
                },
                "wall_per_audio_s": {
                    "mean": round(ratio_stats["mean"], 4),
                    "p95": round(ratio_stats["p95"], 4),
                },
                "transcript_chars": len(last_text),
                "language": last_tags.get("language"),
                "text_preview": last_text[:40],
            }
        )

    rss_after_inference_mb = current_rss_mb()
    peak_rss = peak_rss_mb()
    overall_latency = _stats(all_latencies_ms)
    overall_ratio = _stats(all_wall_per_audio_s)
    report = {
        "label": args.label,
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "model_load_s": round(model_load_s, 3),
        "num_threads": args.num_threads,
        "use_itn": use_itn,
        "language_hint": args.language,
        "repeats": args.repeats,
        "warmup": args.warmup,
        "rss_after_load_mb": round(rss_after_load_mb, 1) if rss_after_load_mb is not None else None,
        "rss_after_inference_mb": (
            round(rss_after_inference_mb, 1) if rss_after_inference_mb is not None else None
        ),
        "peak_rss_mb": round(peak_rss, 1) if peak_rss is not None else None,
        "files": files,
        "overall": {
            "runs": len(all_latencies_ms),
            "latency_ms": {
                "mean": round(overall_latency["mean"], 2),
                "p50": round(overall_latency["p50"], 2),
                "p95": round(overall_latency["p95"], 2),
            },
            "wall_per_audio_s": {
                "mean": round(overall_ratio["mean"], 4),
                "p95": round(overall_ratio["p95"], 4),
            },
        },
    }

    print(f"# SenseVoice benchmark ({args.label})")
    print(f"Model load: {report['model_load_s']} s | threads={args.num_threads} use_itn={use_itn} "
          f"repeats={args.repeats} warmup={args.warmup}")
    print(f"RSS: after_load={report['rss_after_load_mb']} MB, "
          f"after_inference={report['rss_after_inference_mb']} MB, peak={report['peak_rss_mb']} MB")
    print()
    print("| Audio | Length (s) | Reps | Mean latency (ms) | p95 latency (ms) | Mean wall/audio-s | p95 wall/audio-s |")
    print("|---|---:|---:|---:|---:|---:|---:|")
    for item in files:
        print(
            f"| {Path(item['wav']).name} | {item['duration_s']:.2f} | {item['repeats']} | "
            f"{item['latency_ms']['mean']:.1f} | {item['latency_ms']['p95']:.1f} | "
            f"{item['wall_per_audio_s']['mean']:.4f} | {item['wall_per_audio_s']['p95']:.4f} |"
        )
    overall = report["overall"]
    print(
        f"| **Overall** | - | {overall['runs']} | {overall['latency_ms']['mean']:.1f} | "
        f"{overall['latency_ms']['p95']:.1f} | {overall['wall_per_audio_s']['mean']:.4f} | "
        f"{overall['wall_per_audio_s']['p95']:.4f} |"
    )

    if args.output_json:
        Path(args.output_json).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"\nJSON written to {args.output_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
