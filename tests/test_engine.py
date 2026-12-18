"""Unit tests for sensevoice_engine (no real model)."""

from __future__ import annotations

import numpy as np
import opencc
import pytest

from sensevoice_engine import (
    _ALL_LANGUAGES,
    _OPENCC_CONVERTERS,
    EMOTION_TAGS,
    LANGUAGE_TAGS,
    SenseVoiceEngine,
    extract_emotion,
    extract_language,
    extract_tags,
    parse_tags,
    pcm16_to_float32,
    select_opencc_converter,
    strip_tags,
)
from tests.helpers import FakeRecognizer

# --- strip_tags ---


def test_strip_tags_removes_language_emotion_event_tags() -> None:
    raw = "<|yue|><|HAPPY|><|Speech|><|withitn|>今日天氣好好"
    assert strip_tags(raw) == "今日天氣好好"


def test_strip_tags_plain_text_unchanged() -> None:
    assert strip_tags("  hello world  ") == "hello world"


def test_strip_tags_mixed_tags_trims_and_keeps_inner_spaces() -> None:
    raw = "  <|zh|><|NEUTRAL|>你好 世界 <|woitn|>  "
    assert strip_tags(raw) == "你好 世界"


def test_strip_tags_empty_string() -> None:
    assert strip_tags("") == ""


def test_strip_tags_leaves_unclosed_or_malformed_tag_alone() -> None:
    assert strip_tags("hello <|yue| world") == "hello <|yue| world"
    assert strip_tags("a < b > c") == "a < b > c"


# --- OpenCC table and selector ---


@pytest.mark.parametrize(
    ("lang", "profile", "base"),
    [
        ("zh-tw", "s2twp", "zh"),
        ("zh-hant", "s2t", "zh"),
        ("zh-hk", "s2hk", "zh"),
        ("yue", "s2hk", "yue"),
        ("yue-hk", "s2hk", "yue"),
        ("yue-hant", "s2t", "yue"),
    ],
)
def test_opencc_table_matches_upstream(lang: str, profile: str, base: str) -> None:
    assert set(_OPENCC_CONVERTERS) == {"zh-tw", "zh-hant", "zh-hk", "yue", "yue-hk", "yue-hant"}
    converter, base_language = _OPENCC_CONVERTERS[lang]
    assert base_language == base
    assert converter.convert("今日天气真系好好") == opencc.OpenCC(profile).convert("今日天气真系好好")
    assert converter.convert("今日天气真系好好") == "今日天氣真繫好好"


def test_opencc_all_languages_list_preserved() -> None:
    assert len(_ALL_LANGUAGES) == 14
    for expected in ("zh-TW", "zh-Hant", "zh-HK", "yue-HK", "yue-Hant", "yue", "en", "ja", "ko"):
        assert expected in _ALL_LANGUAGES


@pytest.mark.parametrize("lang", ["zh-TW", "zh-tw", "ZH-TW", "zh-Hant", "zh-HK", "yue", "yue-HK", "yue-Hant"])
def test_select_opencc_converter_known_language(lang: str) -> None:
    converter = select_opencc_converter(lang)
    assert converter is not None
    assert converter.convert("今天天气很好") == "今天天氣很好"


@pytest.mark.parametrize("lang", [None, "", "zh", "zh-CN", "zh-Hans", "en", "ja", "ko", "unknown"])
def test_select_opencc_converter_none_for_non_traditional_profile(lang: str | None) -> None:
    assert select_opencc_converter(lang) is None


def test_select_opencc_converter_tc_override_uses_table_for_known_language() -> None:
    converter = select_opencc_converter("yue-HK", "tc")
    assert converter is not None
    # yue-HK maps to s2hk; same output as s2hk reference
    assert converter.convert("今天天气") == opencc.OpenCC("s2hk").convert("今天天气")


def test_select_opencc_converter_tc_override_falls_back_to_s2t() -> None:
    converter = select_opencc_converter("en", "tc")
    assert converter is not None
    assert converter.convert("这个软件很好用") == opencc.OpenCC("s2t").convert("这个软件很好用")


def test_select_opencc_converter_sc_override_is_t2s() -> None:
    converter = select_opencc_converter("yue-HK", "sc")
    assert converter is not None
    assert converter.convert("今日天氣真繫好好") == "今日天气真系好好"


# --- PCM conversion ---


def test_pcm16_to_float32_scale_and_dtype() -> None:
    pcm = np.array([0, 16384, -16384, 32767, -32768], dtype=np.int16).tobytes()
    out = pcm16_to_float32(pcm)
    assert out.dtype == np.float32
    assert out.shape == (5,)
    np.testing.assert_allclose(out, [0.0, 0.5, -0.5, 32767 / 32768.0, -1.0], rtol=0, atol=1e-6)


def test_pcm16_to_float32_empty() -> None:
    out = pcm16_to_float32(b"")
    assert out.dtype == np.float32
    assert out.shape == (0,)


def test_pcm16_to_float32_accepts_bytearray() -> None:
    out = pcm16_to_float32(bytearray(b"\x00\x40"))
    np.testing.assert_allclose(out, [0.5])


def test_pcm16_to_float32_odd_byte_count_raises() -> None:
    with pytest.raises(ValueError):
        pcm16_to_float32(b"\x00\x00\x00")


# --- tag extraction ---


def test_extract_tags_returns_payloads_in_order() -> None:
    assert extract_tags("<|yue|><|HAPPY|><|Speech|>text") == ["yue", "HAPPY", "Speech"]


def test_extract_emotion_all_known_tags() -> None:
    for emotion in EMOTION_TAGS:
        assert extract_emotion(f"<|{emotion.lower()}|>text") == emotion


def test_extract_emotion_missing_returns_none() -> None:
    assert extract_emotion("plain text") is None
    assert extract_emotion("<|yue|><|Speech|>text") is None


@pytest.mark.parametrize("language", LANGUAGE_TAGS)
def test_extract_language_all_known_tags(language: str) -> None:
    raw = f"hello<|{language.upper()}|>"
    assert extract_language(raw) == language


def test_extract_language_missing_returns_none() -> None:
    assert extract_language("<|HAPPY|><|Speech|>") is None


def test_parse_tags_combines_metadata() -> None:
    info = parse_tags("<|zh|><|SAD|><|BGM|>你好")
    assert info == {"raw": ["zh", "SAD", "BGM"], "language": "zh", "emotion": "SAD"}


# --- SenseVoiceEngine with fake recognizer ---


def test_engine_transcribe_waveform_strips_and_converts() -> None:
    rec = FakeRecognizer(text="<|yue|><|HAPPY|>今日天气真系好好<|Speech|>")
    engine = SenseVoiceEngine(rec)
    waveform = pcm16_to_float32(b"\x00\x00" * 16)
    text, tags = engine.transcribe_waveform(waveform, sample_rate=16000, language="yue-HK")
    assert text == "今日天氣真繫好好"
    assert "<|" not in text
    assert tags["language"] == "yue"
    assert tags["emotion"] == "HAPPY"
    assert tags["raw"] == ["yue", "HAPPY", "Speech"]


def test_engine_transcribe_pcm_passes_sample_rate() -> None:
    rec = FakeRecognizer(text="<|en|><|NEUTRAL|>hello")
    engine = SenseVoiceEngine(rec)
    text, tags = engine.transcribe(b"\x00\x00" * 8, sample_rate=8000, language="en")
    assert text == "hello"
    assert tags["language"] == "en"
    stream = rec.streams[-1]
    assert stream.accepted[0][0] == 8000
    assert stream.accepted[0][1].shape == (8,)


def test_engine_uses_result_attributes_when_text_has_no_tags() -> None:
    rec = FakeRecognizer(
        text="呢幾個字都表達唔到我想講嘅意思",
        lang="<|yue|>",
        emotion="<|SAD|>",
        event="<|Speech|>",
    )
    engine = SenseVoiceEngine(rec)
    text, tags = engine.transcribe(b"\x00\x00" * 4, language="yue-HK")
    assert text == "呢幾個字都表達唔到我想講嘅意思"
    assert tags["language"] == "yue"
    assert tags["emotion"] == "SAD"
    assert "yue" in tags["raw"] and "SAD" in tags["raw"] and "Speech" in tags["raw"]


def test_engine_prefers_tags_embedded_in_text() -> None:
    rec = FakeRecognizer(text="<|ja|><|ANGRY|>テスト", lang="<|yue|>", emotion="<|HAPPY|>")
    engine = SenseVoiceEngine(rec)
    text, tags = engine.transcribe(b"\x00\x00" * 4, language="yue-HK")
    assert text == "テスト"
    assert tags["language"] == "ja"
    assert tags["emotion"] == "ANGRY"


def test_engine_no_tags_gives_none_language_and_emotion() -> None:
    rec = FakeRecognizer(text="hello", lang=None, emotion=None, event=None)
    engine = SenseVoiceEngine(rec)
    text, tags = engine.transcribe(b"\x00\x00" * 4)
    assert text == "hello"
    assert tags == {"raw": [], "language": None, "emotion": None}


def test_engine_tc_override_converts_even_without_language() -> None:
    rec = FakeRecognizer(text="这个软件很好用", lang=None, emotion=None, event=None)
    engine = SenseVoiceEngine(rec)
    text, _ = engine.transcribe(b"\x00\x00" * 4, chinese_script_override="tc")
    assert text == opencc.OpenCC("s2t").convert("这个软件很好用")


def test_engine_sc_override_converts_traditional_to_simplified() -> None:
    rec = FakeRecognizer(text="這個軟體很好用", lang=None, emotion=None, event=None)
    engine = SenseVoiceEngine(rec)
    text, _ = engine.transcribe(b"\x00\x00" * 4, chinese_script_override="sc")
    assert text == opencc.OpenCC("t2s").convert("這個軟體很好用")


def test_engine_propagates_recognizer_error() -> None:
    rec = FakeRecognizer(error=RuntimeError("boom"))
    engine = SenseVoiceEngine(rec)
    with pytest.raises(RuntimeError, match="boom"):
        engine.transcribe(b"\x00\x00" * 4)
