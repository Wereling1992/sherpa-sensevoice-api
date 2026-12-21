"""Regression tests for the Wyoming entrypoint after sharing sensevoice_engine."""

from __future__ import annotations

import asyncio
from typing import Any, Optional

import numpy as np
import pytest
from wyoming.asr import Transcribe, Transcript
from wyoming.audio import AudioChunk, AudioStart, AudioStop
from wyoming.event import Event
from wyoming.info import Describe, Info

from sensevoice_engine import pcm16_to_float32
from tests.helpers import FakeRecognizer, upstream_process_text
from wyoming_sherpa_sensevoice import SherpaSenseVoiceHandler

EXPECTED_LANGUAGES = [
    "zh-TW", "zh-Hant", "zh-HK", "yue-HK", "yue-Hant",
    "zh", "zh-CN", "zh-Hans", "yue", "en", "en-US", "en-GB", "ja", "ko",
]


def _make_handler(recognizer: Any, override: Optional[str] = None) -> tuple[SherpaSenseVoiceHandler, list[Event]]:
    handler = SherpaSenseVoiceHandler(recognizer, override, None, None)
    written: list[Event] = []

    async def write_event(event: Event) -> None:
        written.append(event)

    handler.write_event = write_event  # type: ignore[method-assign]
    return handler, written


def _feed_audio(
    handler: SherpaSenseVoiceHandler,
    pcm: bytes,
    language: Optional[str] = "__skip__",
    rate: int = 16000,
    chunk_size: int = 7,
) -> bool:
    async def run() -> bool:
        if language != "__skip__":
            await handler.handle_event(Transcribe(language=language).event())
        await handler.handle_event(AudioStart(rate=rate, width=2, channels=1).event())
        for offset in range(0, len(pcm), chunk_size):
            chunk = pcm[offset:offset + chunk_size]
            await handler.handle_event(
                AudioChunk(rate=rate, width=2, channels=1, audio=chunk).event()
            )
        return await handler.handle_event(AudioStop().event())

    return asyncio.run(run())


def _last_transcript(written: list[Event]) -> str:
    assert written, "handler wrote no events"
    transcript = Transcript.from_event(written[-1])
    return transcript.text


@pytest.mark.parametrize(
    ("language", "override"),
    [
        (None, None),
        ("yue-HK", None),
        ("yue-hk", None),
        ("yue", None),
        ("yue-Hant", None),
        ("zh-TW", None),
        ("zh-Hant", None),
        ("zh-HK", None),
        ("zh", None),
        ("zh-CN", None),
        ("zh-Hans", None),
        ("en", None),
        ("yue-HK", "tc"),
        ("en", "tc"),
        ("zh-TW", "tc"),
        ("yue-HK", "sc"),
    ],
)
def test_wyoming_output_verbatim_matches_upstream_logic(
    language: Optional[str], override: Optional[str]
) -> None:
    raw = "<|zh|><|HAPPY|><|Speech|>这个软件很好用，我们今天去公园"
    recognizer = FakeRecognizer(text=raw)
    handler, written = _make_handler(recognizer, override)
    result = _feed_audio(handler, b"\x00\x00" * 32, language=language, rate=16000)
    assert result is False
    expected = upstream_process_text(raw, language, override)
    assert _last_transcript(written) == expected


def test_wyoming_audio_bytes_concatenated_and_converted_like_upstream() -> None:
    raw = "<|yue|><|NEUTRAL|><|Speech|>今日天气真系好好"
    recognizer = FakeRecognizer(text=raw)
    handler, written = _make_handler(recognizer, None)
    pcm = np.array([0, 1000, -1000, 32767, -32768, 123, -456, 789], dtype=np.int16).tobytes()
    assert _feed_audio(handler, pcm, language="yue-HK", rate=16000, chunk_size=5) is False

    stream = recognizer.streams[-1]
    assert len(stream.accepted) == 1
    sample_rate, waveform = stream.accepted[0]
    assert sample_rate == 16000
    np.testing.assert_allclose(waveform, pcm16_to_float32(pcm))
    assert _last_transcript(written) == upstream_process_text(raw, "yue-HK", None)


def test_wyoming_sample_rate_from_audio_start_is_passed_through() -> None:
    recognizer = FakeRecognizer(text="<|yue|>hello")
    handler, _ = _make_handler(recognizer, None)
    assert _feed_audio(handler, b"\x00\x00" * 10, language="yue-HK", rate=8000) is False
    assert recognizer.streams[-1].accepted[0][0] == 8000


def test_wyoming_inference_error_returns_empty_transcript() -> None:
    recognizer = FakeRecognizer(error=RuntimeError("decode exploded"))
    handler, written = _make_handler(recognizer, None)
    result = _feed_audio(handler, b"\x00\x00" * 16, language="yue-HK")
    assert result is False
    assert _last_transcript(written) == ""


def test_wyoming_transcribe_without_transcribe_event_uses_no_conversion() -> None:
    raw = "<|zh|>今天天气很好"
    recognizer = FakeRecognizer(text=raw)
    handler, written = _make_handler(recognizer, None)
    assert _feed_audio(handler, b"\x00\x00" * 8, language="__skip__") is False
    # No Transcribe event -> no language -> no OpenCC conversion.
    assert _last_transcript(written) == upstream_process_text(raw, None, None)


@pytest.mark.parametrize("override", ["tc", "sc"])
def test_wyoming_transcribe_without_transcribe_event_ignores_override(override: str) -> None:
    # Regression N1: upstream leaves the converter unset when no Transcribe
    # event arrives, so -tc/-sc must not convert either.
    raw = "<|zh|>这个软件很好用，我们今天去公园"
    recognizer = FakeRecognizer(text=raw)
    handler, written = _make_handler(recognizer, override)
    assert _feed_audio(handler, b"\x00\x00" * 8, language="__skip__") is False
    assert _last_transcript(written) == upstream_process_text(raw, None, None)


def test_wyoming_describe_matches_upstream_info() -> None:
    recognizer = FakeRecognizer()
    handler, written = _make_handler(recognizer, None)
    assert asyncio.run(handler.handle_event(Describe().event())) is True
    assert len(written) == 1
    info = Info.from_event(written[0])
    assert len(info.asr) == 1
    program = info.asr[0]
    assert program.name == "sherpa-sensevoice"
    assert program.description == "Sherpa-ONNX SenseVoice STT"
    assert program.installed is True
    assert program.version == "1.0.0"
    assert program.attribution is not None
    assert program.attribution.name == "Alibaba Damo Academy"
    assert program.attribution.url == "https://github.com/alibaba-damo-academy/SenseVoice"
    assert len(program.models) == 1
    model = program.models[0]
    assert model.name == "SenseVoiceSmall"
    assert model.description == "SenseVoiceSmall model"
    assert model.installed is True
    assert model.version == "1.0.0"
    assert list(model.languages) == EXPECTED_LANGUAGES
    assert model.attribution is not None
    assert model.attribution.name == "Alibaba Damo Academy"


def test_wyoming_handler_uses_injected_engine_and_shared_lock() -> None:
    import threading

    from wyoming_sherpa_sensevoice import create_wyoming_server

    class ProbeEngine:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []
            self.lock_held_during_call = False
            self.recognizer = FakeRecognizer()

        def transcribe_waveform(
            self,
            waveform: Any,
            sample_rate: int = 16000,
            language: Optional[str] = None,
            chinese_script_override: Optional[str] = None,
        ) -> tuple[str, dict[str, Any]]:
            self.lock_held_during_call = lock.locked()
            self.calls.append(
                {
                    "sample_rate": sample_rate,
                    "language": language,
                    "override": chinese_script_override,
                    "len": len(waveform),
                }
            )
            return "共享引擎輸出", {"raw": [], "language": "yue", "emotion": None}

    engine = ProbeEngine()
    lock = threading.Lock()
    server, factory = create_wyoming_server(engine, None, "tcp://127.0.0.1:0", lock)
    handler = factory(None, None)
    assert isinstance(handler, SherpaSenseVoiceHandler)
    assert handler.engine is engine
    assert handler.transcribe_lock is lock
    written: list[Event] = []

    async def write_event(event: Event) -> None:
        written.append(event)

    handler.write_event = write_event  # type: ignore[method-assign]
    assert _feed_audio(handler, b"\x00\x00" * 16, language="yue-HK", rate=16000) is False
    assert engine.calls == [{"sample_rate": 16000, "language": "yue-HK", "override": None, "len": 16}]
    assert engine.lock_held_during_call is True
    assert lock.locked() is False  # released after transcription
    assert _last_transcript(written) == "共享引擎輸出"
    assert server is not None


def test_wyoming_handler_without_injected_engine_still_builds_own() -> None:
    recognizer = FakeRecognizer(text="<|yue|>今日天气真系好好")
    handler, written = _make_handler(recognizer, None)
    assert handler.engine.recognizer is recognizer
    assert handler.transcribe_lock is None
    assert _feed_audio(handler, b"\x00\x00" * 8, language="yue-HK") is False
    assert _last_transcript(written) == upstream_process_text("<|yue|>今日天气真系好好", "yue-HK", None)
