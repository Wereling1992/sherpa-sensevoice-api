"""Shared fakes and audio builders for the test suite (no real model needed)."""

from __future__ import annotations

import io
import re
import threading
import time
import wave
from typing import Any, Optional

import opencc

YUE_SAMPLE_WAV = "tests/fixtures/yue.wav"
YUE_SAMPLE_TEXT = "呢幾個字都表達唔到我想講嘅意思"

EMOTION_TAGS = ("HAPPY", "SAD", "ANGRY", "NEUTRAL", "FEARFUL", "DISGUSTED", "SURPRISED")


def make_wav_bytes(
    num_samples: int = 160,
    rate: int = 16000,
    channels: int = 1,
    sampwidth: int = 2,
    sample_byte: int = 0,
) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(sampwidth)
        wav.setframerate(rate)
        if sampwidth == 1:
            frame = bytes([128]) * channels
        else:
            frame = bytes([sample_byte]) * (sampwidth * channels)
        wav.writeframes(frame * num_samples)
    return buf.getvalue()


class FakeResult:
    def __init__(self) -> None:
        self.text: str = ""
        self.lang: Optional[str] = None
        self.emotion: Optional[str] = None
        self.event: Optional[str] = None


class FakeStream:
    def __init__(self) -> None:
        self.result = FakeResult()
        self.accepted: list[tuple[int, Any]] = []

    def accept_waveform(self, sample_rate: int, waveform: Any) -> None:
        self.accepted.append((sample_rate, waveform))


class FakeRecognizer:
    """Mimics sherpa_onnx.OfflineRecognizer enough for engine/handler tests."""

    def __init__(
        self,
        text: str = "<|yue|><|HAPPY|>今日天气真系好好<|Speech|>",
        lang: Optional[str] = "<|yue|>",
        emotion: Optional[str] = "<|HAPPY|>",
        event: Optional[str] = "<|Speech|>",
        error: Optional[Exception] = None,
    ) -> None:
        self.text = text
        self.lang = lang
        self.emotion = emotion
        self.event = event
        self.error = error
        self.streams: list[FakeStream] = []
        self.decoded = 0

    def create_stream(self) -> FakeStream:
        stream = FakeStream()
        self.streams.append(stream)
        return stream

    def decode_stream(self, stream: FakeStream) -> None:
        self.decoded += 1
        if self.error is not None:
            raise self.error
        stream.result.text = self.text
        stream.result.lang = self.lang
        stream.result.emotion = self.emotion
        stream.result.event = self.event


class FakeEngine:
    """Stand-in for SenseVoiceEngine; records calls and returns canned tags."""

    def __init__(
        self,
        text: str = "今日天氣真繫好好",
        language: Optional[str] = "yue",
        emotion: Optional[str] = "NEUTRAL",
        error: Optional[Exception] = None,
        delay: float = 0.0,
    ) -> None:
        self.text = text
        self.language = language
        self.emotion = emotion
        self.error = error
        self.delay = delay
        self.calls: list[dict[str, Any]] = []
        self._active = 0
        self.max_active = 0
        self._active_lock = threading.Lock()

    def transcribe(
        self,
        pcm: bytes | bytearray,
        sample_rate: int = 16000,
        language: Optional[str] = None,
        chinese_script_override: Optional[str] = None,
    ) -> tuple[str, dict[str, Any]]:
        with self._active_lock:
            self._active += 1
            self.max_active = max(self.max_active, self._active)
        try:
            if self.delay:
                time.sleep(self.delay)
            self.calls.append(
                {
                    "pcm_len": len(pcm),
                    "sample_rate": sample_rate,
                    "language": language,
                    "override": chinese_script_override,
                }
            )
            if self.error is not None:
                raise self.error
            return self.text, {"raw": [], "language": self.language, "emotion": self.emotion}
        finally:
            with self._active_lock:
                self._active -= 1


# Reference copy of the upstream OpenCC table and conversion logic (do not import
# from sensevoice_engine here, so regressions in the table are caught).
UPSTREAM_OPENCC = {
    "zh-tw": opencc.OpenCC("s2twp"),
    "zh-hant": opencc.OpenCC("s2t"),
    "zh-hk": opencc.OpenCC("s2hk"),
    "yue": opencc.OpenCC("s2hk"),
    "yue-hk": opencc.OpenCC("s2hk"),
    "yue-hant": opencc.OpenCC("s2t"),
}


def upstream_process_text(raw_text: str, language: Optional[str], override: Optional[str]) -> str:
    """Verbatim behavior of upstream wyoming_sherpa_sensevoice.py AudioStop."""
    text = raw_text.strip()
    text = re.sub(r"<\|.*?\|>", "", text).strip()
    lang = (language or "").lower()
    if override == "tc":
        conv_entry = UPSTREAM_OPENCC.get(lang)
        converter = conv_entry if conv_entry else opencc.OpenCC("s2t")
    elif override == "sc":
        converter = opencc.OpenCC("t2s")
    else:
        converter = UPSTREAM_OPENCC.get(lang)
    if converter and text:
        text = converter.convert(text)
    return text
