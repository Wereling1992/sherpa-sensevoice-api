"""Shared SenseVoice engine core used by both the Wyoming and HTTP entrypoints.

Audio conversion, tag stripping, OpenCC conversion table and inference are kept
identical to the upstream wyoming_sherpa_sensevoice.py implementation.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Optional

import numpy as np
import opencc
import sherpa_onnx

_LOGGER = logging.getLogger(__name__)

# OpenCC converters for Traditional Chinese variants.
# Keyed by language code; values are (converter, base_language) pairs.
# base_language is the underlying SenseVoice language to use for recognition.
_OPENCC_CONVERTERS: dict[str, tuple[opencc.OpenCC, str]] = {
    "zh-tw":   (opencc.OpenCC("s2twp"), "zh"),  # Taiwan Traditional + phrase conversion
    "zh-hant": (opencc.OpenCC("s2t"),   "zh"),  # Generic Traditional Chinese
    "zh-hk":   (opencc.OpenCC("s2hk"),  "zh"),  # Hong Kong Traditional
    "yue":     (opencc.OpenCC("s2hk"),  "yue"), # Cantonese (Hong Kong)
    "yue-hk":  (opencc.OpenCC("s2hk"),  "yue"), # Cantonese (Hong Kong)
    "yue-hant":(opencc.OpenCC("s2t"),   "yue"), # Cantonese in Traditional
}

# All languages including Traditional Chinese variants
_ALL_LANGUAGES = ["zh-TW", "zh-Hant", "zh-HK", "yue-HK", "yue-Hant",
                  "zh", "zh-CN", "zh-Hans", "yue", "en", "en-US", "en-GB", "ja", "ko"]

# SenseVoice tag vocabulary needed for API metadata.
EMOTION_TAGS = (
    "HAPPY", "SAD", "ANGRY", "NEUTRAL", "FEARFUL", "DISGUSTED", "SURPRISED",
)
LANGUAGE_TAGS = ("yue", "zh", "en", "ja", "ko")

_TAG_RE = re.compile(r"<\|(.*?)\|>")


def pcm16_to_float32(pcm_int16_bytes: bytes | bytearray) -> np.ndarray:
    """Convert signed 16-bit little-endian PCM bytes to float32 in [-1, 1]."""
    return np.frombuffer(pcm_int16_bytes, dtype=np.int16).astype(np.float32) / 32768.0


def strip_tags(text: str) -> str:
    """Remove SenseVoice tags such as <|yue|> or <|HAPPY|> and trim."""
    return re.sub(r"<\|.*?\|>", "", text).strip()


def extract_tags(raw_text: str) -> list[str]:
    """Return all SenseVoice tag payloads in order of appearance."""
    return _TAG_RE.findall(raw_text)


def extract_emotion(raw_text: str) -> Optional[str]:
    """Return the first SenseVoice emotion tag, or None if absent."""
    for tag in extract_tags(raw_text):
        upper = tag.upper()
        if upper in EMOTION_TAGS:
            return upper
    return None


def extract_language(raw_text: str) -> Optional[str]:
    """Return the first SenseVoice language tag, or None if absent."""
    for tag in extract_tags(raw_text):
        lower = tag.lower()
        if lower in LANGUAGE_TAGS:
            return lower
    return None


def parse_tags(raw_text: str) -> dict[str, Any]:
    """Extract SenseVoice tag metadata without altering the raw text."""
    tags = extract_tags(raw_text)
    return {
        "raw": tags,
        "language": extract_language(raw_text),
        "emotion": extract_emotion(raw_text),
    }


def _tag_payload(value: Any) -> Optional[str]:
    """Normalize '<|yue|>' or 'yue' from sherpa-onnx result attributes."""
    if not isinstance(value, str):
        return None
    match = _TAG_RE.search(value)
    payload = match.group(1) if match else value
    payload = payload.strip()
    return payload or None


def _result_tag_info(raw_text: str, result: Any) -> dict[str, Any]:
    """Collect tags from text and from sherpa-onnx result lang/emotion/event fields."""
    tag_info = parse_tags(raw_text)
    extra_tags: list[str] = []
    for attr in ("lang", "emotion", "event"):
        payload = _tag_payload(getattr(result, attr, None))
        if payload:
            extra_tags.append(payload)
    for payload in extra_tags:
        if payload not in tag_info["raw"]:
            tag_info["raw"].append(payload)
    if not tag_info["language"]:
        lang = _tag_payload(getattr(result, "lang", None))
        if lang and lang.lower() in LANGUAGE_TAGS:
            tag_info["language"] = lang.lower()
    if not tag_info["emotion"]:
        emotion = _tag_payload(getattr(result, "emotion", None))
        if emotion and emotion.upper() in EMOTION_TAGS:
            tag_info["emotion"] = emotion.upper()
    return tag_info


def select_opencc_converter(
    language: Optional[str],
    chinese_script_override: Optional[str] = None,
) -> Optional[opencc.OpenCC]:
    """Pick an OpenCC converter using the exact upstream language/override rules."""
    lang = (language or "").lower()

    if chinese_script_override == "tc":
        conv_entry = _OPENCC_CONVERTERS.get(lang)
        return conv_entry[0] if conv_entry else opencc.OpenCC("s2t")
    if chinese_script_override == "sc":
        return opencc.OpenCC("t2s")
    conv_entry = _OPENCC_CONVERTERS.get(lang)
    return conv_entry[0] if conv_entry else None


class SenseVoiceEngine:
    """Thread-safe-by-convention wrapper around sherpa-onnx SenseVoice recognizer."""

    def __init__(self, recognizer: sherpa_onnx.OfflineRecognizer) -> None:
        self.recognizer = recognizer

    @classmethod
    def load(
        cls,
        model_path: str,
        tokens_path: str,
        num_threads: int = 4,
        use_itn: bool = False,
    ) -> "SenseVoiceEngine":
        recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=model_path,
            tokens=tokens_path,
            num_threads=num_threads,
            use_itn=use_itn,
            debug=False,
        )
        return cls(recognizer)

    def transcribe_waveform(
        self,
        waveform: np.ndarray,
        sample_rate: int = 16000,
        language: Optional[str] = None,
        chinese_script_override: Optional[str] = None,
    ) -> tuple[str, dict[str, Any]]:
        """Run inference on float32 waveform, strip tags and apply OpenCC.

        Returns (processed_text, tag_info) where tag_info has raw/language/emotion.
        """
        stream = self.recognizer.create_stream()
        stream.accept_waveform(sample_rate=sample_rate, waveform=waveform)
        self.recognizer.decode_stream(stream)
        raw_text = stream.result.text.strip()

        tag_info = _result_tag_info(raw_text, stream.result)
        text = strip_tags(raw_text)

        converter = select_opencc_converter(language, chinese_script_override)
        if converter and text:
            text = converter.convert(text)
            _LOGGER.info("OpenCC converted: %s", text)

        return text, tag_info

    def transcribe(
        self,
        pcm_int16_bytes: bytes | bytearray,
        sample_rate: int = 16000,
        language: Optional[str] = None,
        chinese_script_override: Optional[str] = None,
    ) -> tuple[str, dict[str, Any]]:
        """Run inference on raw int16 PCM bytes, returning (text, tag_info)."""
        waveform = pcm16_to_float32(pcm_int16_bytes)
        return self.transcribe_waveform(
            waveform,
            sample_rate=sample_rate,
            language=language,
            chinese_script_override=chinese_script_override,
        )
