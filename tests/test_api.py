"""Unit/API tests for api_server (fake engine, no real model)."""

from __future__ import annotations

import asyncio
import threading
import time
import tomllib
from pathlib import Path
from typing import Any, Optional

import httpx
import pytest
from fastapi.testclient import TestClient

from api_server import (
    APP_VERSION,
    ASRState,
    AudioFormatError,
    _parse_max_concurrency,
    _script_override_from_env,
    create_app,
    parse_raw_pcm,
    parse_wav_bytes,
)
from tests.helpers import FakeEngine, make_wav_bytes


def _client(app: Any) -> TestClient:
    return TestClient(app)


# --- version / config helpers ---


def test_app_version_matches_pyproject() -> None:
    pyproject = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["version"] == "0.2.0"
    assert APP_VERSION == "0.2.0"


def test_parse_max_concurrency(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ASR_MAX_CONCURRENCY", raising=False)
    assert _parse_max_concurrency() == 1
    monkeypatch.setenv("ASR_MAX_CONCURRENCY", "4")
    assert _parse_max_concurrency() == 4
    monkeypatch.setenv("ASR_MAX_CONCURRENCY", "0")
    assert _parse_max_concurrency() == 1
    monkeypatch.setenv("ASR_MAX_CONCURRENCY", "-3")
    assert _parse_max_concurrency() == 1
    monkeypatch.setenv("ASR_MAX_CONCURRENCY", "abc")
    assert _parse_max_concurrency() == 1


def test_script_override_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRADITIONAL_CHINESE", raising=False)
    monkeypatch.delenv("SIMPLIFIED_CHINESE", raising=False)
    assert _script_override_from_env() is None
    monkeypatch.setenv("TRADITIONAL_CHINESE", "true")
    assert _script_override_from_env() == "tc"
    monkeypatch.setenv("TRADITIONAL_CHINESE", "1")
    assert _script_override_from_env() == "tc"
    monkeypatch.setenv("SIMPLIFIED_CHINESE", "TRUE")
    assert _script_override_from_env() == "tc"
    monkeypatch.delenv("TRADITIONAL_CHINESE")
    assert _script_override_from_env() == "sc"
    monkeypatch.setenv("SIMPLIFIED_CHINESE", "1")
    assert _script_override_from_env() == "sc"


# --- audio parsing ---


def test_parse_wav_bytes_valid() -> None:
    wav = make_wav_bytes(num_samples=100, rate=16000)
    pcm, rate = parse_wav_bytes(wav)
    assert rate == 16000
    assert len(pcm) == 200


def test_parse_wav_bytes_preserves_non_16k_rate() -> None:
    wav = make_wav_bytes(num_samples=50, rate=8000)
    pcm, rate = parse_wav_bytes(wav)
    assert rate == 8000
    assert len(pcm) == 100


@pytest.mark.parametrize(
    ("data", "match"),
    [
        (b"", "empty"),
        (b"not a wav", "invalid WAV"),
        (b"RIFFxxxxWAVE", "invalid WAV"),
    ],
)
def test_parse_wav_bytes_invalid(data: bytes, match: str) -> None:
    with pytest.raises(AudioFormatError, match=match):
        parse_wav_bytes(data)


def test_parse_wav_bytes_rejects_stereo() -> None:
    with pytest.raises(AudioFormatError, match="mono"):
        parse_wav_bytes(make_wav_bytes(channels=2))


def test_parse_wav_bytes_rejects_non_16bit() -> None:
    with pytest.raises(AudioFormatError, match="16-bit"):
        parse_wav_bytes(make_wav_bytes(sampwidth=1))


def test_parse_wav_bytes_rejects_empty_frames() -> None:
    with pytest.raises(AudioFormatError, match="no audio frames"):
        parse_wav_bytes(make_wav_bytes(num_samples=0))


def test_parse_raw_pcm_valid() -> None:
    pcm, rate = parse_raw_pcm(b"\x00\x00" * 10, 16000)
    assert pcm == b"\x00\x00" * 10
    assert rate == 16000


@pytest.mark.parametrize(
    ("data", "rate", "match"),
    [
        (b"", 16000, "empty"),
        (b"\x00\x00\x00", 16000, "multiple of 2"),
        (b"\x00\x00", 0, "sample_rate"),
        (b"\x00\x00", -1, "sample_rate"),
        (b"\x00\x00", 400000, "sample_rate"),
        (b"\x00\x00", 7999, "sample_rate"),
        (b"\x00\x00", 48001, "sample_rate"),
        (b"\x00\x00", 100, "sample_rate"),
        (b"\x00\x00", 1, "sample_rate"),
        (b"\x00\x00", 384000, "sample_rate"),
    ],
)
def test_parse_raw_pcm_invalid(data: bytes, rate: int, match: str) -> None:
    with pytest.raises(AudioFormatError, match=match):
        parse_raw_pcm(data, rate)


def test_parse_raw_pcm_accepts_range_bounds() -> None:
    for rate in (8000, 16000, 48000):
        pcm, got = parse_raw_pcm(b"\x00\x00" * 10, rate)
        assert got == rate
        assert len(pcm) == 20


def test_parse_raw_pcm_rejects_too_long_audio() -> None:
    max_frames = int(120 * 8000)
    with pytest.raises(AudioFormatError, match="too long"):
        parse_raw_pcm(b"\x00\x00" * (max_frames + 1), 8000)


def test_parse_wav_bytes_rejects_extreme_sample_rate() -> None:
    for rate in (1, 100, 7999, 48001, 384000):
        with pytest.raises(AudioFormatError, match="sample_rate"):
            parse_wav_bytes(make_wav_bytes(num_samples=10, rate=rate))


def test_parse_wav_bytes_rejects_too_long_audio() -> None:
    with pytest.raises(AudioFormatError, match="too long"):
        parse_wav_bytes(make_wav_bytes(num_samples=int(120 * 8000) + 1, rate=8000))


# --- /health ---


def test_health_ok_with_loaded_engine() -> None:
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ok",
        "model_loaded": True,
        "mode": "api",
        "version": "0.2.0",
    }


def test_health_loading_503() -> None:
    app = create_app(auto_load=False)
    with _client(app) as client:
        resp = client.get("/health")
    assert resp.status_code == 503
    assert resp.json() == {
        "status": "loading",
        "model_loaded": False,
        "mode": "api",
        "version": "0.2.0",
    }


def test_health_error_503_after_failed_load() -> None:
    app = create_app(model_path="/nonexistent/model.int8.onnx", tokens_path="/nonexistent/tokens.txt")
    with _client(app) as client:
        body: dict[str, Any] = {}
        for _ in range(100):
            resp = client.get("/health")
            body = resp.json()
            if body["status"] == "error":
                break
            time.sleep(0.02)
    assert resp.status_code == 503
    assert body == {
        "status": "error",
        "model_loaded": False,
        "mode": "api",
        "version": "0.2.0",
    }


def test_state_health_error_status_direct() -> None:
    state = ASRState(auto_load=False)
    state.load_error = "model missing"
    code, body = state.health()
    assert code == 503
    assert body["status"] == "error"
    assert body["model_loaded"] is False


# --- /asr happy paths ---


def test_asr_wav_returns_text_and_language_without_emotion_by_default() -> None:
    engine = FakeEngine()
    app = create_app(engine=engine)
    with _client(app) as client:
        resp = client.post("/asr", files={"file": ("sample.wav", make_wav_bytes(), "audio/wav")})
    assert resp.status_code == 200
    assert resp.json() == {"text": "今日天氣真繫好好", "language": "yue"}
    assert engine.calls[-1]["language"] == "yue-HK"
    assert engine.calls[-1]["sample_rate"] == 16000
    assert engine.calls[-1]["pcm_len"] == 320


def test_asr_wav_emotion_true_adds_emotion() -> None:
    engine = FakeEngine(emotion="NEUTRAL")
    app = create_app(engine=engine)
    with _client(app) as client:
        resp = client.post(
            "/asr?emotion=true",
            files={"file": ("sample.wav", make_wav_bytes(), "audio/wav")},
        )
    assert resp.status_code == 200
    assert resp.json() == {"text": "今日天氣真繫好好", "language": "yue", "emotion": "NEUTRAL"}


def test_asr_emotion_true_without_tag_returns_null() -> None:
    app = create_app(engine=FakeEngine(emotion=None))
    with _client(app) as client:
        resp = client.post(
            "/asr?emotion=true",
            files={"file": ("sample.wav", make_wav_bytes(), "audio/wav")},
        )
    assert resp.status_code == 200
    assert resp.json() == {"text": "今日天氣真繫好好", "language": "yue", "emotion": None}


def test_asr_language_falls_back_to_und() -> None:
    app = create_app(engine=FakeEngine(language=None, emotion=None))
    with _client(app) as client:
        resp = client.post("/asr", files={"file": ("sample.wav", make_wav_bytes(), "audio/wav")})
    assert resp.status_code == 200
    assert resp.json()["language"] == "und"


def test_asr_raw_pcm_defaults_and_params() -> None:
    engine = FakeEngine()
    app = create_app(engine=engine)
    with _client(app) as client:
        resp = client.post(
            "/asr?format=pcm&sample_rate=8000&language=zh-TW&emotion=true",
            content=b"\x00\x00" * 40,
            headers={"Content-Type": "application/octet-stream"},
        )
    assert resp.status_code == 200
    assert engine.calls[-1] == {
        "pcm_len": 80,
        "sample_rate": 8000,
        "language": "zh-TW",
        "override": None,
    }


def test_asr_uses_env_script_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRADITIONAL_CHINESE", "true")
    engine = FakeEngine()
    app = create_app(engine=engine)
    with _client(app) as client:
        client.post("/asr", files={"file": ("sample.wav", make_wav_bytes(), "audio/wav")})
    assert engine.calls[-1]["override"] == "tc"


def test_asr_sc_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRADITIONAL_CHINESE", raising=False)
    monkeypatch.setenv("SIMPLIFIED_CHINESE", "1")
    engine = FakeEngine()
    app = create_app(engine=engine)
    with _client(app) as client:
        client.post("/asr", files={"file": ("sample.wav", make_wav_bytes(), "audio/wav")})
    assert engine.calls[-1]["override"] == "sc"


# --- /asr error paths ---


def test_asr_missing_file_400() -> None:
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post("/asr")
    assert resp.status_code == 400
    assert "error" in resp.json()


def test_asr_invalid_wav_400() -> None:
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post("/asr", files={"file": ("bad.wav", b"not a wav", "audio/wav")})
    assert resp.status_code == 400
    assert resp.json()["error"].startswith("invalid WAV")


def test_asr_stereo_wav_400() -> None:
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post("/asr", files={"file": ("s.wav", make_wav_bytes(channels=2), "audio/wav")})
    assert resp.status_code == 400
    assert "mono" in resp.json()["error"]


def test_asr_unknown_format_400() -> None:
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post(
            "/asr?format=mp3",
            content=b"\x00\x00",
            headers={"Content-Type": "application/octet-stream"},
        )
    assert resp.status_code == 400
    assert resp.json()["error"] == "format must be 'wav' or 'pcm'"


def test_asr_odd_pcm_400() -> None:
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post(
            "/asr?format=pcm",
            content=b"\x00\x00\x00",
            headers={"Content-Type": "application/octet-stream"},
        )
    assert resp.status_code == 400
    assert "multiple of 2" in resp.json()["error"]


def test_asr_raw_pcm_with_urlencoded_content_type_returns_200() -> None:
    # Regression S1: curl --data-binary defaults to this content-type.
    engine = FakeEngine()
    app = create_app(engine=engine)
    with _client(app) as client:
        resp = client.post(
            "/asr?format=pcm&sample_rate=16000",
            content=b"\x00\x00" * 40,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
    assert resp.status_code == 200
    assert resp.json() == {"text": "今日天氣真繫好好", "language": "yue"}
    assert engine.calls[-1]["pcm_len"] == 80


def test_asr_raw_pcm_with_urlencoded_and_bad_audio_returns_400() -> None:
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post(
            "/asr?format=pcm&sample_rate=16000",
            content=b"\x00\x00\x00",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
    assert resp.status_code == 400
    assert "multiple of 2" in resp.json()["error"]


def test_asr_wav_plain_form_field_returns_400() -> None:
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post("/asr", data={"file": "not a file"})
    assert resp.status_code == 400
    assert "uploaded file" in resp.json()["error"]


def test_asr_multipart_without_file_returns_400() -> None:
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post("/asr", files={"other": ("x.txt", b"x", "text/plain")})
    assert resp.status_code == 400
    assert "missing WAV file" in resp.json()["error"]


def test_asr_wav_raw_body_without_multipart_returns_200() -> None:
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post(
            "/asr",
            content=make_wav_bytes(),
            headers={"Content-Type": "application/octet-stream"},
        )
    assert resp.status_code == 200
    assert resp.json()["language"] == "yue"


def test_asr_extreme_sample_rate_returns_400_and_does_not_block_server() -> None:
    # Regression S2: sample_rate=100/1 used to hang/kill the shared engine.
    engine = FakeEngine()
    app = create_app(engine=engine)
    with _client(app) as client:
        for rate in (100, 1, 7999, 384001):
            resp = client.post(
                f"/asr?format=pcm&sample_rate={rate}",
                content=b"\x00\x00" * 40,
                headers={"Content-Type": "application/octet-stream"},
            )
            assert resp.status_code == 400
            assert "sample_rate" in resp.json()["error"]
        assert engine.calls == []
        assert client.get("/health").status_code == 200
        ok = client.post(
            "/asr?format=pcm&sample_rate=16000",
            content=b"\x00\x00" * 40,
            headers={"Content-Type": "application/octet-stream"},
        )
        assert ok.status_code == 200


def test_asr_extreme_wav_sample_rate_returns_400() -> None:
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post(
            "/asr",
            files={"file": ("bad-rate.wav", make_wav_bytes(num_samples=10, rate=100), "audio/wav")},
        )
    assert resp.status_code == 400
    assert "sample_rate" in resp.json()["error"]


def test_asr_too_long_pcm_returns_400() -> None:
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post(
            "/asr?format=pcm&sample_rate=8000",
            content=b"\x00\x00" * (int(120 * 8000) + 1),
            headers={"Content-Type": "application/octet-stream"},
        )
    assert resp.status_code == 400
    assert "too long" in resp.json()["error"]


def test_asr_engine_lock_timeout_returns_503_server_busy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ASR_LOCK_TIMEOUT", "0.05")
    engine = LengthEngine(delay=0.3)
    app = create_app(engine=engine)
    headers = {"Content-Type": "application/octet-stream"}

    async def run_both() -> tuple[httpx.Response, httpx.Response]:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            first = asyncio.create_task(
                client.post("/asr?format=pcm&sample_rate=16000", content=b"\x00\x00" * 20, headers=headers)
            )
            await asyncio.sleep(0.01)
            second = await client.post(
                "/asr?format=pcm&sample_rate=16000", content=b"\x00\x00" * 30, headers=headers
            )
            return await first, second

    first, second = asyncio.run(run_both())
    assert first.status_code == 200
    assert second.status_code == 503
    assert second.json() == {"error": "server busy"}


def test_asr_model_not_loaded_returns_503() -> None:
    app = create_app(auto_load=False)
    with _client(app) as client:
        resp = client.post("/asr", files={"file": ("sample.wav", make_wav_bytes(), "audio/wav")})
    assert resp.status_code == 503
    assert resp.json() == {"error": "model not loaded"}


def test_asr_engine_exception_returns_500_and_server_survives() -> None:
    engine = FakeEngine(error=RuntimeError("inference boom"))
    app = create_app(engine=engine)
    with _client(app) as client:
        resp = client.post("/asr", files={"file": ("sample.wav", make_wav_bytes(), "audio/wav")})
        assert resp.status_code == 500
        assert resp.json() == {"error": "inference failed"}
        assert client.get("/health").status_code == 200
        engine.error = None
        resp2 = client.post("/asr", files={"file": ("sample.wav", make_wav_bytes(), "audio/wav")})
        assert resp2.status_code == 200


def test_openapi_docs_available() -> None:
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        assert client.get("/docs").status_code == 200
        schema = client.get("/openapi.json").json()
    assert "/asr" in schema["paths"]
    assert "/health" in schema["paths"]


# --- concurrency (single engine + lock) ---


class LengthEngine:
    def __init__(self, delay: float = 0.15) -> None:
        self.delay = delay
        self.active = 0
        self.max_active = 0
        self.events: list[str] = []
        self.lock = threading.Lock()

    def transcribe(
        self,
        pcm: bytes | bytearray,
        sample_rate: int = 16000,
        language: Optional[str] = None,
        chinese_script_override: Optional[str] = None,
    ) -> tuple[str, dict[str, Any]]:
        with self.lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            self.events.append(f"start:{len(pcm)}")
        time.sleep(self.delay)
        with self.lock:
            self.active -= 1
            self.events.append(f"end:{len(pcm)}")
        return f"bytes-{len(pcm)}", {"raw": [], "language": "yue", "emotion": "NEUTRAL"}


def test_two_concurrent_requests_are_serialized_by_lock() -> None:
    engine = LengthEngine(delay=0.15)
    app = create_app(engine=engine)
    headers = {"Content-Type": "application/octet-stream"}

    async def run_both() -> tuple[httpx.Response, httpx.Response]:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await asyncio.gather(
                client.post("/asr?format=pcm", content=b"\x00\x00" * 20, headers=headers),
                client.post("/asr?format=pcm", content=b"\x00\x00" * 30, headers=headers),
            )

    resp1, resp2 = asyncio.run(run_both())
    assert resp1.status_code == 200 and resp2.status_code == 200
    assert resp1.json()["text"] == "bytes-40"
    assert resp2.json()["text"] == "bytes-60"
    assert engine.max_active == 1
    # No overlapping start/end pairs: serialized FIFO-like start/end events.
    assert engine.events[0].startswith("start:")
    assert engine.events[0][6:] == engine.events[1][4:]
    assert engine.events[2].startswith("start:")
    assert engine.events[2][6:] == engine.events[3][4:]


def test_state_transcribe_raises_when_not_loaded() -> None:
    state = ASRState(auto_load=False)
    with pytest.raises(Exception, match="model not loaded"):
        state.transcribe(b"\x00\x00", 16000, None, None)
