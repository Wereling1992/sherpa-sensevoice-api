"""Tests for SERVER_MODE handling, /health fields and the Wyoming supervisor."""

from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

import api_server
from api_server import (
    APP_VERSION,
    _resolve_server_mode,
    _wyoming_supervisor,
    create_app,
)
from tests.helpers import FakeEngine, make_wav_bytes
from tests.test_api import LengthEngine

# --- SERVER_MODE resolution ---


def test_default_server_mode_is_all(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SERVER_MODE", raising=False)
    assert _resolve_server_mode() == "all"


def test_server_mode_reads_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SERVER_MODE", "api")
    assert _resolve_server_mode() == "api"
    monkeypatch.setenv("SERVER_MODE", " ALL ")
    assert _resolve_server_mode() == "all"


def test_server_mode_explicit_argument_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SERVER_MODE", "api")
    assert _resolve_server_mode("all") == "all"


def test_invalid_server_mode_raises() -> None:
    with pytest.raises(ValueError, match="Unknown SERVER_MODE"):
        _resolve_server_mode("bogus")


def test_create_app_rejects_invalid_mode() -> None:
    with pytest.raises(ValueError, match="Unknown SERVER_MODE"):
        create_app(engine=FakeEngine(), server_mode="bogus")


def test_create_app_rejects_wyoming_only_mode() -> None:
    with pytest.raises(ValueError, match="run.sh"):
        create_app(engine=FakeEngine(), server_mode="wyoming")


# --- /health mode + version + ffmpeg hint ---


def test_health_api_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api_server.shutil, "which", lambda _name: "/usr/bin/ffmpeg")
    app = create_app(engine=FakeEngine(), server_mode="api")
    with TestClient(app) as client:
        resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ok",
        "model_loaded": True,
        "mode": "api",
        "version": "0.2.1",
    }
    assert APP_VERSION == "0.2.1"


def test_health_all_mode_reports_all(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api_server.shutil, "which", lambda _name: "/usr/bin/ffmpeg")

    class IdleServer:
        async def start(self, handler_factory: Any) -> None:
            await asyncio.Future()

        async def stop(self) -> None:
            return None

    def fake_create(engine: Any, override: Any, uri: str, lock: Any) -> tuple[Any, Any]:
        return IdleServer(), (lambda *a, **k: None)

    monkeypatch.setattr(api_server, "create_wyoming_server", fake_create)
    app = create_app(engine=FakeEngine(), server_mode="all")
    with TestClient(app) as client:
        resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["mode"] == "all"
    assert resp.json()["version"] == "0.2.1"


def test_health_warns_when_ffmpeg_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api_server.shutil, "which", lambda _name: None)
    app = create_app(engine=FakeEngine(), server_mode="api")
    with TestClient(app) as client:
        resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert "ffmpeg" in body["warning"]
    assert "mp3/webm" in body["warning"]


def test_health_loading_still_warns_when_ffmpeg_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api_server.shutil, "which", lambda _name: None)
    app = create_app(auto_load=False, server_mode="api")
    with TestClient(app) as client:
        resp = client.get("/health")
    assert resp.status_code == 503
    assert "warning" in resp.json()


# --- Wyoming supervisor: crash is caught, logged and restarted ---


class FlakyWyomingServer:
    def __init__(self, fail_first: bool = True) -> None:
        self.fail_first = fail_first
        self.start_calls = 0
        self.stop_calls = 0
        self.serving = asyncio.Event()

    async def start(self, handler_factory: Any) -> None:
        self.start_calls += 1
        if self.start_calls == 1 and self.fail_first:
            raise RuntimeError("address already in use")
        self.serving.set()

    async def stop(self) -> None:
        self.stop_calls += 1


def _loaded_state() -> Any:
    return SimpleNamespace(engine=object(), model_loaded=True, lock=threading.Lock(), load_error=None)


def test_wyoming_supervisor_restarts_after_crash_and_cancels_cleanly(
    caplog: pytest.LogCaptureFixture,
) -> None:
    server = FlakyWyomingServer(fail_first=True)

    def fake_create(engine: Any, override: Any, uri: str, lock: Any) -> tuple[Any, Any]:
        return server, (lambda *a, **k: None)

    async def scenario() -> None:
        task = asyncio.create_task(
            _wyoming_supervisor(
                _loaded_state(),
                "tcp://127.0.0.1:10300",
                None,
                create_server=fake_create,
                restart_delay=0.01,
            )
        )
        await asyncio.wait_for(server.serving.wait(), timeout=2)
        assert server.start_calls == 2
        assert server.stop_calls == 1  # first crashed server was closed
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert server.stop_calls == 2

    with caplog.at_level("ERROR"):
        asyncio.run(scenario())
    assert any("Wyoming server crashed" in rec.getMessage() for rec in caplog.records)


def test_wyoming_supervisor_waits_for_model_load_then_starts() -> None:
    server = FlakyWyomingServer(fail_first=False)
    state = SimpleNamespace(engine=None, model_loaded=False, lock=threading.Lock(), load_error=None)

    def fake_create(engine: Any, override: Any, uri: str, lock: Any) -> tuple[Any, Any]:
        return server, (lambda *a, **k: None)

    async def scenario() -> None:
        task = asyncio.create_task(
            _wyoming_supervisor(
                state,
                "tcp://127.0.0.1:10300",
                None,
                create_server=fake_create,
                restart_delay=0.01,
            )
        )
        await asyncio.sleep(0.15)
        assert server.start_calls == 0
        state.engine = object()
        state.model_loaded = True
        await asyncio.wait_for(server.serving.wait(), timeout=2)
        assert server.start_calls == 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())


def test_lifespan_all_mode_starts_and_stops_wyoming_task(monkeypatch: pytest.MonkeyPatch) -> None:
    started = threading.Event()
    stopped = threading.Event()

    class ThreadedServer:
        async def start(self, handler_factory: Any) -> None:
            started.set()
            await asyncio.Future()

        async def stop(self) -> None:
            stopped.set()
            return None

    def fake_create(engine: Any, override: Any, uri: str, lock: Any) -> tuple[Any, Any]:
        return ThreadedServer(), (lambda *a, **k: None)

    monkeypatch.setattr(api_server, "create_wyoming_server", fake_create)
    app = create_app(engine=FakeEngine(), server_mode="all")
    with TestClient(app) as client:
        assert started.wait(timeout=2)
        assert client.get("/health").status_code == 200
    assert stopped.wait(timeout=2)


def test_lifespan_api_mode_does_not_start_wyoming(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_create(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("Wyoming must not start in api mode")

    monkeypatch.setattr(api_server, "create_wyoming_server", fail_create)
    app = create_app(engine=FakeEngine(), server_mode="api")
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200


# --- HTTP endpoints share the same serialization lock ---


def test_asr_and_openai_endpoint_share_engine_lock() -> None:
    engine = LengthEngine(delay=0.15)
    app = create_app(engine=engine, server_mode="api")

    async def run_both() -> tuple[httpx.Response, httpx.Response]:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await asyncio.gather(
                client.post(
                    "/asr?format=pcm&sample_rate=16000",
                    content=b"\x00\x00" * 20,
                    headers={"Content-Type": "application/octet-stream"},
                ),
                client.post(
                    "/v1/audio/transcriptions",
                    files={"file": ("a.wav", make_wav_bytes(num_samples=30), "audio/wav")},
                ),
            )

    resp1, resp2 = asyncio.run(run_both())
    assert resp1.status_code == 200 and resp2.status_code == 200
    assert engine.max_active == 1
    assert resp1.json()["text"] == "bytes-40"
    assert resp2.json()["text"] == "bytes-60"
