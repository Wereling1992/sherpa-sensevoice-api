"""End-to-end integration tests using Docker image + real SenseVoice model.

Skipped automatically when Docker, the image, or the downloaded model is absent.
Run: pytest tests/test_integration.py
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
import uuid
import wave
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
IMAGE = os.environ.get("SHERPA_IMAGE", "sherpa-sensevoice-api:0.2.1")


def _docker_ready() -> bool:
    if shutil.which("docker") is None:
        return False
    result = subprocess.run(
        ["docker", "image", "inspect", IMAGE],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return result.returncode == 0 and (MODEL_DIR / "model.int8.onnx").exists()


if not _docker_ready():
    pytest.skip(
        f"integration prerequisites missing (docker image {IMAGE} or {MODEL_DIR}/model.int8.onnx)",
        allow_module_level=True,
    )


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _run_container(name: str, port: int, container_port: int, mode: str) -> None:
    subprocess.run(
        [
            "docker", "run", "-d", "--rm",
            "--name", name,
            "-p", f"127.0.0.1:{port}:{container_port}",
            "-v", f"{MODEL_DIR}:/app/model:ro",
            "-e", f"SERVER_MODE={mode}",
            IMAGE,
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def _remove_container(name: str) -> None:
    subprocess.run(["docker", "rm", "-f", name], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _container_logs(name: str) -> str:
    result = subprocess.run(["docker", "logs", name], check=False, capture_output=True, text=True)
    return (result.stdout or "") + (result.stderr or "")


def _wait_api_health(base_url: str, timeout: float = 90.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    last_error = ""
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{base_url}/health", timeout=2) as resp:
                if resp.status == 200:
                    return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last_error = f"HTTP {exc.code}"
        except Exception as exc:  # connection refused while container starts
            last_error = str(exc)
        time.sleep(0.25)
    raise AssertionError(f"API container not ready: {last_error}")


@pytest.fixture(scope="module")
def api_base_url() -> str:
    port = _free_port()
    name = f"sherpa-it-api-{uuid.uuid4().hex[:8]}"
    _run_container(name, port, 2068, "api")
    base_url = f"http://127.0.0.1:{port}"
    try:
        _wait_api_health(base_url)
        yield base_url
    except Exception:
        raise AssertionError(_container_logs(name)) from None
    finally:
        _remove_container(name)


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
        chunk_size = 3200
        for offset in range(0, len(pcm), chunk_size):
            chunk = pcm[offset:offset + chunk_size]
            await client.write_event(
                AudioChunk(rate=rate, width=2, channels=1, audio=chunk).event()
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
def wyoming_port() -> int:
    port = _free_port()
    name = f"sherpa-it-wyo-{uuid.uuid4().hex[:8]}"
    _run_container(name, port, 10300, "wyoming")
    try:
        deadline = time.time() + 90
        last_error: Exception | None = None
        while time.time() < deadline:
            try:
                info = asyncio.run(_wyoming_describe(port))
                if info.asr:
                    break
            except Exception as exc:
                last_error = exc
            time.sleep(0.25)
        else:
            raise AssertionError(f"Wyoming container not ready: {last_error}\n{_container_logs(name)}")
        yield port
    finally:
        _remove_container(name)


def _run_all_container(name: str, api_port: int, wyoming_port: int) -> None:
    subprocess.run(
        [
            "docker", "run", "-d", "--rm",
            "--name", name,
            "-p", f"127.0.0.1:{api_port}:2068",
            "-p", f"127.0.0.1:{wyoming_port}:10300",
            "-v", f"{MODEL_DIR}:/app/model:ro",
            IMAGE,
        ],
        check=True,
        capture_output=True,
        text=True,
    )


@pytest.fixture(scope="module")
def all_mode() -> dict[str, int | str]:
    api_port = _free_port()
    wyoming_port = _free_port()
    name = f"sherpa-it-all-{uuid.uuid4().hex[:8]}"
    _run_all_container(name, api_port, wyoming_port)
    base_url = f"http://127.0.0.1:{api_port}"
    try:
        _wait_api_health(base_url)
        deadline = time.time() + 90
        while time.time() < deadline:
            try:
                info = asyncio.run(_wyoming_describe(wyoming_port))
                if info.asr:
                    break
            except Exception:
                time.sleep(0.25)
        else:
            raise AssertionError(f"Wyoming port not ready\n{_container_logs(name)}")
        yield {"base_url": base_url, "wyoming_port": wyoming_port}
    except Exception:
        raise AssertionError(_container_logs(name)) from None
    finally:
        _remove_container(name)


def _wav_bytes() -> bytes:
    return Path(YUE_SAMPLE_WAV).read_bytes()


def _compressed_bytes(tmp_path: Path, ext: str) -> bytes:
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg is required on the host to build mp3/webm test fixtures")
    out = tmp_path / f"yue.{ext}"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", YUE_SAMPLE_WAV, "-ar", "16000", "-ac", "1", str(out)],
        check=True,
    )
    return out.read_bytes()


# --- all mode (three entrypoints in one container) ---


def test_integration_all_health(all_mode: dict[str, int | str]) -> None:
    resp = httpx.get(f"{all_mode['base_url']}/health", timeout=5)
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ok",
        "model_loaded": True,
        "mode": "all",
        "version": "0.2.1",
    }


def test_integration_all_asr_and_openai_wav(all_mode: dict[str, int | str]) -> None:
    base = str(all_mode["base_url"])
    asr = httpx.post(
        f"{base}/asr",
        files={"file": ("yue.wav", _wav_bytes(), "audio/wav")},
        timeout=30,
    )
    assert asr.status_code == 200
    assert asr.json() == {"text": YUE_SAMPLE_TEXT, "language": "yue"}

    openai = httpx.post(
        f"{base}/v1/audio/transcriptions",
        files={"file": ("yue.wav", _wav_bytes(), "audio/wav")},
        data={"model": "whisper-1"},
        timeout=30,
    )
    assert openai.status_code == 200
    assert openai.json() == {"text": YUE_SAMPLE_TEXT}


def test_integration_all_openai_text_format(all_mode: dict[str, int | str]) -> None:
    resp = httpx.post(
        f"{all_mode['base_url']}/v1/audio/transcriptions",
        files={"file": ("yue.wav", _wav_bytes(), "audio/wav")},
        data={"response_format": "text"},
        timeout=30,
    )
    assert resp.status_code == 200
    assert resp.text == YUE_SAMPLE_TEXT


@pytest.mark.parametrize(("ext", "content_type"), [("mp3", "audio/mpeg"), ("webm", "audio/webm")])
def test_integration_all_openai_mp3_webm(
    all_mode: dict[str, int | str], tmp_path: Path, ext: str, content_type: str
) -> None:
    resp = httpx.post(
        f"{all_mode['base_url']}/v1/audio/transcriptions",
        files={"file": (f"yue.{ext}", _compressed_bytes(tmp_path, ext), content_type)},
        timeout=30,
    )
    assert resp.status_code == 200
    assert resp.json() == {"text": YUE_SAMPLE_TEXT}


def test_integration_all_wyoming_describe_and_transcribe(all_mode: dict[str, int | str]) -> None:
    port = int(all_mode["wyoming_port"])
    info = asyncio.run(_wyoming_describe(port))
    assert len(info.asr) == 1
    assert info.asr[0].name == "sherpa-sensevoice"
    assert "yue-HK" in list(info.asr[0].models[0].languages)
    with wave.open(YUE_SAMPLE_WAV, "rb") as wav:
        pcm = wav.readframes(wav.getnframes())
        rate = wav.getframerate()
    text = asyncio.run(_wyoming_transcribe(port, "yue-HK", rate, pcm))
    assert text == YUE_SAMPLE_TEXT


# --- API mode ---


def test_integration_api_health(api_base_url: str) -> None:
    resp = httpx.get(f"{api_base_url}/health", timeout=5)
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ok",
        "model_loaded": True,
        "mode": "api",
        "version": "0.2.1",
    }


def test_integration_api_asr_wav_cantonese(api_base_url: str) -> None:
    with open(YUE_SAMPLE_WAV, "rb") as f:
        resp = httpx.post(
            f"{api_base_url}/asr",
            files={"file": ("yue.wav", f, "audio/wav")},
            timeout=30,
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body == {"text": YUE_SAMPLE_TEXT, "language": "yue"}
    assert "<|" not in body["text"] and "|>" not in body["text"]


def test_integration_api_asr_emotion_true(api_base_url: str) -> None:
    with open(YUE_SAMPLE_WAV, "rb") as f:
        resp = httpx.post(
            f"{api_base_url}/asr?emotion=true",
            files={"file": ("yue.wav", f, "audio/wav")},
            timeout=30,
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["text"] == YUE_SAMPLE_TEXT
    assert body["language"] == "yue"
    assert body["emotion"] == "NEUTRAL"


def test_integration_api_asr_raw_pcm(api_base_url: str) -> None:
    with wave.open(YUE_SAMPLE_WAV, "rb") as wav:
        pcm = wav.readframes(wav.getnframes())
        rate = wav.getframerate()
    resp = httpx.post(
        f"{api_base_url}/asr?format=pcm&sample_rate={rate}&emotion=true",
        content=pcm,
        headers={"Content-Type": "application/octet-stream"},
        timeout=30,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["text"] == YUE_SAMPLE_TEXT
    assert body["language"] == "yue"
    assert body["emotion"] == "NEUTRAL"


def test_integration_api_bad_audio_returns_400(api_base_url: str) -> None:
    resp = httpx.post(
        f"{api_base_url}/asr",
        files={"file": ("bad.wav", b"this is not audio", "audio/wav")},
        timeout=10,
    )
    assert resp.status_code == 400
    assert "error" in resp.json()


# --- Wyoming mode (original entrypoint regression) ---


def test_integration_wyoming_describe(wyoming_port: int) -> None:
    info = asyncio.run(_wyoming_describe(wyoming_port))
    assert len(info.asr) == 1
    program = info.asr[0]
    assert program.name == "sherpa-sensevoice"
    assert program.version == "1.0.0"
    assert program.models[0].name == "SenseVoiceSmall"
    assert program.models[0].version == "1.0.0"
    assert "yue-HK" in list(program.models[0].languages)


def test_integration_wyoming_transcribe_cantonese(wyoming_port: int) -> None:
    with wave.open(YUE_SAMPLE_WAV, "rb") as wav:
        pcm = wav.readframes(wav.getnframes())
        rate = wav.getframerate()
    text = asyncio.run(_wyoming_transcribe(wyoming_port, "yue-HK", rate, pcm))
    assert text == YUE_SAMPLE_TEXT
    assert "<|" not in text
