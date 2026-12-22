"""Real-process three-in-one integration tests (no Docker required).

Starts api_server.py with SERVER_MODE=all against the real SenseVoice model and
verifies /asr, /v1/audio/transcriptions (wav/mp3/webm) and Wyoming coexisting.
Skipped automatically when the model or ffmpeg is missing.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import httpx
import pytest
from wyoming.asr import Transcribe, Transcript
from wyoming.audio import AudioChunk, AudioStart, AudioStop
from wyoming.client import AsyncTcpClient
from wyoming.info import Describe, Info

from tests.helpers import YUE_SAMPLE_TEXT, YUE_SAMPLE_WAV

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = Path(os.environ.get("SHERPA_MODEL_DIR", str(ROOT / "model")))

if not (MODEL_DIR / "model.int8.onnx").exists() or shutil.which("ffmpeg") is None:
    pytest.skip("local integration prerequisites missing (model or ffmpeg)", allow_module_level=True)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def _wyoming_describe(port: int) -> Info:
    client = AsyncTcpClient("127.0.0.1", port)
    await client.connect()
    try:
        await client.write_event(Describe().event())
        event = await asyncio.wait_for(client.read_event(), timeout=10)
        assert event is not None
        return Info.from_event(event)
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass


async def _wyoming_transcribe(port: int, language: str, rate: int, pcm: bytes) -> str:
    client = AsyncTcpClient("127.0.0.1", port)
    await client.connect()
    try:
        await client.write_event(Transcribe(language=language).event())
        await client.write_event(AudioStart(rate=rate, width=2, channels=1).event())
        for offset in range(0, len(pcm), 3200):
            await client.write_event(
                AudioChunk(rate=rate, width=2, channels=1, audio=pcm[offset:offset + 3200]).event()
            )
        await client.write_event(AudioStop().event())
        while True:
            event = await asyncio.wait_for(client.read_event(), timeout=30)
            if event is None:
                raise AssertionError("Wyoming connection closed without transcript")
            if Transcript.is_type(event.type):
                return Transcript.from_event(event).text
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass


@pytest.fixture(scope="module")
def all_mode() -> dict[str, Any]:
    api_port = _free_port()
    wyoming_port = _free_port()
    env = os.environ.copy()
    env.update(
        {
            "SERVER_MODE": "all",
            "API_PORT": str(api_port),
            "WYOMING_URI": f"tcp://127.0.0.1:{wyoming_port}",
            "MODEL_DIR": str(MODEL_DIR),
            "NUM_THREADS": "4",
        }
    )
    proc = subprocess.Popen(
        [
            sys.executable,
            "api_server.py",
            "--host", "127.0.0.1",
            "--port", str(api_port),
            "--server-mode", "all",
            "--wyoming-uri", f"tcp://127.0.0.1:{wyoming_port}",
        ],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base_url = f"http://127.0.0.1:{api_port}"
    try:
        deadline = time.time() + 90
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"{base_url}/health", timeout=2) as resp:
                    if resp.status == 200:
                        break
            except urllib.error.HTTPError:
                pass
            except Exception:
                pass
            if proc.poll() is not None:
                raise AssertionError(f"server exited early:\n{proc.stdout.read() if proc.stdout else ''}")
            time.sleep(0.25)
        else:
            raise AssertionError("API did not become ready in 90s")

        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                info = asyncio.run(_wyoming_describe(wyoming_port))
                if info.asr:
                    break
            except Exception:
                time.sleep(0.25)
        else:
            raise AssertionError("Wyoming port did not become ready")
        yield {"base_url": base_url, "wyoming_port": wyoming_port}
    finally:
        proc.send_signal(signal.SIGINT)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def _wav() -> bytes:
    return Path(YUE_SAMPLE_WAV).read_bytes()


def _convert(tmp_path: Path, ext: str) -> bytes:
    out = tmp_path / f"yue.{ext}"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", YUE_SAMPLE_WAV, "-ar", "16000", "-ac", "1", str(out)],
        check=True,
    )
    return out.read_bytes()


def test_three_in_one_health_reports_all_mode(all_mode: dict[str, Any]) -> None:
    resp = httpx.get(f"{all_mode['base_url']}/health", timeout=5)
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ok",
        "model_loaded": True,
        "mode": "all",
        "version": "0.2.1",
    }


def test_three_in_one_asr_wav(all_mode: dict[str, Any]) -> None:
    resp = httpx.post(
        f"{all_mode['base_url']}/asr",
        files={"file": ("yue.wav", _wav(), "audio/wav")},
        timeout=30,
    )
    assert resp.status_code == 200
    assert resp.json() == {"text": YUE_SAMPLE_TEXT, "language": "yue"}


def test_three_in_one_openai_wav_json_and_text(all_mode: dict[str, Any]) -> None:
    base = all_mode["base_url"]
    json_resp = httpx.post(
        f"{base}/v1/audio/transcriptions",
        files={"file": ("yue.wav", _wav(), "audio/wav")},
        data={"model": "whisper-1", "language": "yue-HK"},
        timeout=30,
    )
    assert json_resp.status_code == 200
    assert json_resp.json() == {"text": YUE_SAMPLE_TEXT}

    text_resp = httpx.post(
        f"{base}/v1/audio/transcriptions",
        files={"file": ("yue.wav", _wav(), "audio/wav")},
        data={"response_format": "text"},
        timeout=30,
    )
    assert text_resp.status_code == 200
    assert text_resp.text == YUE_SAMPLE_TEXT


@pytest.mark.parametrize(("ext", "content_type"), [("mp3", "audio/mpeg"), ("webm", "audio/webm")])
def test_three_in_one_openai_compressed_audio(
    all_mode: dict[str, Any], tmp_path: Path, ext: str, content_type: str
) -> None:
    resp = httpx.post(
        f"{all_mode['base_url']}/v1/audio/transcriptions",
        files={"file": (f"yue.{ext}", _convert(tmp_path, ext), content_type)},
        timeout=30,
    )
    assert resp.status_code == 200
    assert resp.json() == {"text": YUE_SAMPLE_TEXT}


def test_three_in_one_wyoming_describe_and_transcribe(all_mode: dict[str, Any]) -> None:
    port = all_mode["wyoming_port"]
    info = asyncio.run(_wyoming_describe(port))
    assert len(info.asr) == 1
    assert info.asr[0].name == "sherpa-sensevoice"
    assert "yue-HK" in list(info.asr[0].models[0].languages)

    import wave

    with wave.open(YUE_SAMPLE_WAV, "rb") as wav:
        pcm = wav.readframes(wav.getnframes())
        rate = wav.getframerate()
    text = asyncio.run(_wyoming_transcribe(port, "yue-HK", rate, pcm))
    assert text == YUE_SAMPLE_TEXT


def test_three_in_one_all_entrypoints_coexist_under_concurrency(all_mode: dict[str, Any]) -> None:
    import threading
    import wave

    base = all_mode["base_url"]
    port = all_mode["wyoming_port"]
    with wave.open(YUE_SAMPLE_WAV, "rb") as wav:
        pcm = wav.readframes(wav.getnframes())
        rate = wav.getframerate()

    results: dict[str, Any] = {}

    def call_asr() -> None:
        r = httpx.post(f"{base}/asr", files={"file": ("y.wav", _wav(), "audio/wav")}, timeout=60)
        results["asr"] = (r.status_code, r.json())

    def call_openai() -> None:
        r = httpx.post(
            f"{base}/v1/audio/transcriptions",
            files={"file": ("y.wav", _wav(), "audio/wav")},
            timeout=60,
        )
        results["openai"] = (r.status_code, r.json())

    def call_wyoming() -> None:
        results["wyoming"] = asyncio.run(_wyoming_transcribe(port, "yue-HK", rate, pcm))

    threads = [threading.Thread(target=fn) for fn in (call_asr, call_openai, call_wyoming)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=90)
    assert results["asr"] == (200, {"text": YUE_SAMPLE_TEXT, "language": "yue"})
    assert results["openai"] == (200, {"text": YUE_SAMPLE_TEXT})
    assert results["wyoming"] == YUE_SAMPLE_TEXT
