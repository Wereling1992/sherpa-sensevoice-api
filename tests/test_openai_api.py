"""Unit tests for the OpenAI-compatible /v1/audio/transcriptions endpoint."""

from __future__ import annotations

import subprocess
from typing import Any

import pytest
from fastapi.testclient import TestClient

import api_server
from api_server import create_app
from tests.helpers import FakeEngine, make_wav_bytes

ENDPOINT = "/v1/audio/transcriptions"


def _client(app: Any) -> TestClient:
    return TestClient(app)


def _fake_run(pcm_out: bytes, returncode: int = 0, stderr: bytes = b"") -> Any:
    def run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        run.cmd = cmd  # type: ignore[attr-defined]
        run.kwargs = kwargs  # type: ignore[attr-defined]
        return subprocess.CompletedProcess(cmd, returncode, stdout=pcm_out, stderr=stderr)

    return run


def _mp3_pcm() -> bytes:
    return b"\x01\x00" * 160


# --- wav / json / text ---


def test_openai_wav_json_returns_only_text() -> None:
    engine = FakeEngine(text="今日天氣好好", language="yue", emotion="HAPPY")
    app = create_app(engine=engine)
    with _client(app) as client:
        resp = client.post(
            ENDPOINT,
            files={"file": ("yue.wav", make_wav_bytes(num_samples=80), "audio/wav")},
        )
    assert resp.status_code == 200
    # OpenAI response schema: only {"text": "..."} (no language/emotion).
    assert resp.json() == {"text": "今日天氣好好"}
    assert engine.calls[-1] == {
        "pcm_len": 160,
        "sample_rate": 16000,
        "language": "yue-HK",
        "override": None,
    }


def test_openai_model_value_is_ignored() -> None:
    engine = FakeEngine()
    app = create_app(engine=engine)
    with _client(app) as client:
        for model in ("whisper-1", "sensevoice", "anything-at-all"):
            resp = client.post(
                ENDPOINT,
                files={"file": ("a.wav", make_wav_bytes(), "audio/wav")},
                data={"model": model},
            )
            assert resp.status_code == 200
            assert resp.json() == {"text": "今日天氣真繫好好"}


def test_openai_response_format_text_returns_plain_body() -> None:
    app = create_app(engine=FakeEngine(text="純文字回應"))
    with _client(app) as client:
        resp = client.post(
            ENDPOINT,
            files={"file": ("a.wav", make_wav_bytes(), "audio/wav")},
            data={"response_format": "text"},
        )
    assert resp.status_code == 200
    assert resp.text == "純文字回應"
    assert resp.headers["content-type"].startswith("text/plain")


def test_openai_response_format_json_explicit() -> None:
    app = create_app(engine=FakeEngine(text="hello"))
    with _client(app) as client:
        resp = client.post(
            ENDPOINT,
            files={"file": ("a.wav", make_wav_bytes(), "audio/wav")},
            data={"response_format": "json"},
        )
    assert resp.status_code == 200
    assert resp.json() == {"text": "hello"}


def test_openai_unsupported_response_format_returns_400() -> None:
    engine = FakeEngine()
    app = create_app(engine=engine)
    with _client(app) as client:
        resp = client.post(
            ENDPOINT,
            files={"file": ("a.wav", make_wav_bytes(), "audio/wav")},
            data={"response_format": "srt"},
        )
    assert resp.status_code == 400
    assert "response_format" in resp.json()["error"]
    assert engine.calls == []


def test_openai_language_is_passed_through() -> None:
    engine = FakeEngine()
    app = create_app(engine=engine)
    with _client(app) as client:
        resp = client.post(
            ENDPOINT,
            files={"file": ("a.wav", make_wav_bytes(), "audio/wav")},
            data={"language": "zh-TW"},
        )
    assert resp.status_code == 200
    assert engine.calls[-1]["language"] == "zh-TW"


def test_openai_blank_language_falls_back_to_default() -> None:
    engine = FakeEngine()
    app = create_app(engine=engine)
    with _client(app) as client:
        resp = client.post(
            ENDPOINT,
            files={"file": ("a.wav", make_wav_bytes(), "audio/wav")},
            data={"language": "   "},
        )
    assert resp.status_code == 200
    assert engine.calls[-1]["language"] == "yue-HK"


def test_openai_emotion_query_param_is_ignored() -> None:
    app = create_app(engine=FakeEngine(emotion="HAPPY"))
    with _client(app) as client:
        resp = client.post(
            f"{ENDPOINT}?emotion=true",
            files={"file": ("a.wav", make_wav_bytes(), "audio/wav")},
        )
    assert resp.status_code == 200
    assert resp.json() == {"text": "今日天氣真繫好好"}
    assert "emotion" not in resp.json()


def test_openai_uses_env_script_override_in_wyoming_fashion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TRADITIONAL_CHINESE", "true")
    engine = FakeEngine()
    app = create_app(engine=engine)
    with _client(app) as client:
        client.post(ENDPOINT, files={"file": ("a.wav", make_wav_bytes(), "audio/wav")})
    assert engine.calls[-1]["override"] == "tc"


# --- mp3 / webm via ffmpeg (mocked) ---


@pytest.mark.parametrize(
    ("filename", "content_type"),
    [
        ("recording.mp3", "audio/mpeg"),
        ("recording.webm", "audio/webm"),
        ("blob", "application/octet-stream"),
    ],
)
def test_openai_mp3_webm_uses_ffmpeg_decode(
    monkeypatch: pytest.MonkeyPatch, filename: str, content_type: str
) -> None:
    pcm = _mp3_pcm()
    fake = _fake_run(pcm)
    monkeypatch.setattr(api_server.subprocess, "run", fake)
    engine = FakeEngine(text="經 ffmpeg 解碼")
    app = create_app(engine=engine)
    with _client(app) as client:
        resp = client.post(
            ENDPOINT,
            files={"file": (filename, b"compressed-audio-bytes", content_type)},
        )
    assert resp.status_code == 200
    assert resp.json() == {"text": "經 ffmpeg 解碼"}
    assert engine.calls[-1]["sample_rate"] == 16000
    assert engine.calls[-1]["pcm_len"] == len(pcm)
    cmd = fake.cmd  # type: ignore[attr-defined]
    assert "-ac" in cmd and cmd[cmd.index("-ac") + 1] == "1"
    assert "-ar" in cmd and cmd[cmd.index("-ar") + 1] == "16000"
    assert "-f" in cmd and cmd[cmd.index("-f") + 1] == "s16le"
    assert cmd[-1] == "pipe:1"
    assert fake.kwargs["input"] == b"compressed-audio-bytes"  # type: ignore[attr-defined]


def test_openai_wav_does_not_call_ffmpeg(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_run(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("ffmpeg must not be called for WAV uploads")

    monkeypatch.setattr(api_server.subprocess, "run", fail_run)
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post(
            ENDPOINT,
            files={"file": ("a.wav", make_wav_bytes(), "audio/wav")},
        )
    assert resp.status_code == 200


def test_openai_wav_bytes_without_wav_filename_detected_by_header() -> None:
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post(
            ENDPOINT,
            files={"file": ("upload.bin", make_wav_bytes(), "application/octet-stream")},
        )
    assert resp.status_code == 200


def test_openai_ffmpeg_output_too_long_returns_400(monkeypatch: pytest.MonkeyPatch) -> None:
    too_long = b"\x00\x00" * (121 * 16000)
    monkeypatch.setattr(api_server.subprocess, "run", _fake_run(too_long))
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post(
            ENDPOINT,
            files={"file": ("long.webm", b"webm", "audio/webm")},
        )
    assert resp.status_code == 400
    assert "too long" in resp.json()["error"]


def test_openai_ffmpeg_missing_returns_503_with_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(*args: Any, **kwargs: Any) -> Any:
        raise FileNotFoundError("ffmpeg")

    monkeypatch.setattr(api_server.subprocess, "run", missing)
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post(
            ENDPOINT,
            files={"file": ("a.webm", b"webm-bytes", "audio/webm")},
        )
    assert resp.status_code == 503
    assert "ffmpeg" in resp.json()["error"]
    assert "WAV" in resp.json()["error"]


def test_openai_ffmpeg_failure_returns_400(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        api_server.subprocess,
        "run",
        _fake_run(b"", returncode=1, stderr=b"header\nInvalid data found when processing input\n"),
    )
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post(
            ENDPOINT,
            files={"file": ("bad.mp3", b"not mp3", "audio/mpeg")},
        )
    assert resp.status_code == 400
    assert "ffmpeg failed" in resp.json()["error"]
    assert "Invalid data found" in resp.json()["error"]


def test_openai_ffmpeg_empty_output_returns_400(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api_server.subprocess, "run", _fake_run(b""))
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post(
            ENDPOINT,
            files={"file": ("empty.webm", b"webm", "audio/webm")},
        )
    assert resp.status_code == 400
    assert "empty" in resp.json()["error"]


def test_openai_ffmpeg_timeout_returns_400(monkeypatch: pytest.MonkeyPatch) -> None:
    def timeout(*args: Any, **kwargs: Any) -> Any:
        raise subprocess.TimeoutExpired("ffmpeg", 30)

    monkeypatch.setattr(api_server.subprocess, "run", timeout)
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post(
            ENDPOINT,
            files={"file": ("slow.webm", b"webm", "audio/webm")},
        )
    assert resp.status_code == 400
    assert "timed out" in resp.json()["error"]


# --- error paths ---


def test_openai_missing_file_returns_400() -> None:
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post(ENDPOINT, files={"other": ("x.txt", b"x", "text/plain")})
    assert resp.status_code == 400
    assert "file" in resp.json()["error"]


def test_openai_plain_form_file_returns_400() -> None:
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post(ENDPOINT, files={"file": (None, "not an upload")})
    assert resp.status_code == 400
    assert "uploaded file" in resp.json()["error"]


def test_openai_non_multipart_returns_400() -> None:
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post(
            ENDPOINT,
            content=make_wav_bytes(),
            headers={"Content-Type": "audio/wav"},
        )
    assert resp.status_code == 400
    assert "multipart/form-data" in resp.json()["error"]


def test_openai_empty_file_returns_400() -> None:
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post(ENDPOINT, files={"file": ("a.wav", b"", "audio/wav")})
    assert resp.status_code == 400
    assert "empty" in resp.json()["error"]


def test_openai_bad_wav_returns_400() -> None:
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post(
            ENDPOINT,
            files={"file": ("bad.wav", b"this is not wav", "audio/wav")},
        )
    assert resp.status_code == 400
    assert "invalid WAV" in resp.json()["error"]


def test_openai_stereo_wav_returns_400() -> None:
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        resp = client.post(
            ENDPOINT,
            files={"file": ("stereo.wav", make_wav_bytes(channels=2), "audio/wav")},
        )
    assert resp.status_code == 400
    assert "mono" in resp.json()["error"]


def test_openai_model_not_loaded_returns_503() -> None:
    app = create_app(auto_load=False)
    with _client(app) as client:
        resp = client.post(
            ENDPOINT,
            files={"file": ("a.wav", make_wav_bytes(), "audio/wav")},
        )
    assert resp.status_code == 503
    assert resp.json() == {"error": "model not loaded"}


def test_openai_engine_exception_returns_500_and_server_survives() -> None:
    engine = FakeEngine(error=RuntimeError("boom"))
    app = create_app(engine=engine)
    with _client(app) as client:
        resp = client.post(ENDPOINT, files={"file": ("a.wav", make_wav_bytes(), "audio/wav")})
        assert resp.status_code == 500
        assert resp.json() == {"error": "inference failed"}
        assert client.get("/health").status_code == 200
        engine.error = None
        ok = client.post(ENDPOINT, files={"file": ("a.wav", make_wav_bytes(), "audio/wav")})
        assert ok.status_code == 200


def test_openai_route_is_in_openapi_schema() -> None:
    app = create_app(engine=FakeEngine())
    with _client(app) as client:
        schema = client.get("/openapi.json").json()
    assert "/v1/audio/transcriptions" in schema["paths"]
    assert "post" in schema["paths"]["/v1/audio/transcriptions"]
