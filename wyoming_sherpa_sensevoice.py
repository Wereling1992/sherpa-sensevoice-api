import argparse
import asyncio
import logging
import os
from typing import Optional

import opencc
import sherpa_onnx
from wyoming.asr import Transcribe, Transcript
from wyoming.audio import AudioChunk, AudioStart, AudioStop
from wyoming.event import Event
from wyoming.info import AsrModel, AsrProgram, Attribution, Describe, Info
from wyoming.server import AsyncEventHandler, AsyncServer

from sensevoice_engine import (
    _ALL_LANGUAGES,
    _OPENCC_CONVERTERS,
    SenseVoiceEngine,
    pcm16_to_float32,
    select_opencc_converter,
)

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
_LOGGER = logging.getLogger(__name__)

class SherpaSenseVoiceHandler(AsyncEventHandler):
    """Handles Wyoming events for Sherpa-ONNX SenseVoice STT."""

    def __init__(self, recognizer: sherpa_onnx.OfflineRecognizer,
                 chinese_script_override: Optional[str] = None,
                 *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.recognizer = recognizer
        self.engine = SenseVoiceEngine(recognizer)
        self.chinese_script_override = chinese_script_override  # "tc", "sc", or None
        self.audio_data = bytearray()
        self.sample_rate = 16000 # Default Wyoming sample rate
        self._opencc_converter: Optional[opencc.OpenCC] = None
        self._request_language: Optional[str] = None

    async def handle_event(self, event: Event) -> bool:
        if Transcribe.is_type(event.type):
            transcribe = Transcribe.from_event(event)
            lang = (transcribe.language or "").lower()
            self._request_language = transcribe.language

            if self.chinese_script_override == "tc":
                # Force Traditional Chinese output
                self._opencc_converter = select_opencc_converter(transcribe.language, "tc")
                _LOGGER.info("Received Transcribe request (lang=%s, forced Traditional Chinese)", transcribe.language)
            elif self.chinese_script_override == "sc":
                # Force Simplified Chinese output (convert Traditional → Simplified)
                self._opencc_converter = select_opencc_converter(transcribe.language, "sc")
                _LOGGER.info("Received Transcribe request (lang=%s, forced Simplified Chinese)", transcribe.language)
            else:
                conv_entry = _OPENCC_CONVERTERS.get(lang)
                self._opencc_converter = select_opencc_converter(transcribe.language, None)
                if conv_entry:
                    _LOGGER.info(
                        "Received Transcribe request (lang=%s, will convert to Traditional Chinese)",
                        transcribe.language,
                    )
                else:
                    _LOGGER.info("Received Transcribe request (lang=%s)", transcribe.language)

        elif AudioStart.is_type(event.type):
            _LOGGER.info("Audio stream started")
            start = AudioStart.from_event(event)
            self.sample_rate = start.rate
            self.audio_data.clear()

        elif AudioChunk.is_type(event.type):
            chunk = AudioChunk.from_event(event)
            self.audio_data.extend(chunk.audio)

        elif AudioStop.is_type(event.type):
            _LOGGER.info(f"Audio stream stopped. Processing {len(self.audio_data)} bytes...")

            # Convert PCM bytes to float32 numpy array normalized to [-1, 1]
            audio_np = pcm16_to_float32(self.audio_data)

            # Run inference
            try:
                text, _tag_info = self.engine.transcribe_waveform(
                    audio_np,
                    sample_rate=self.sample_rate,
                    language=self._request_language,
                    chinese_script_override=self.chinese_script_override,
                )

                _LOGGER.info(f"Transcription: {text}")
                await self.write_event(Transcript(text=text).event())
            except Exception as e:
                _LOGGER.error(f"Inference failed: {e}")
                await self.write_event(Transcript(text="").event())

            # Close connection after transcription
            return False

        elif Describe.is_type(event.type):
            await self.write_event(
                Info(
                    asr=[
                        AsrProgram(
                            name="sherpa-sensevoice",
                            description="Sherpa-ONNX SenseVoice STT",
                            attribution=Attribution(
                                name="Alibaba Damo Academy",
                                url="https://github.com/alibaba-damo-academy/SenseVoice",
                            ),
                            installed=True,
                            version="1.0.0",
                            models=[
                                AsrModel(
                                    name="SenseVoiceSmall",
                                    description="SenseVoiceSmall model",
                                    attribution=Attribution(
                                        name="Alibaba Damo Academy",
                                        url="https://github.com/alibaba-damo-academy/SenseVoice",
                                    ),
                                    installed=True,
                                    version="1.0.0",
                                    languages=_ALL_LANGUAGES,
                                )
                            ],
                        )
                    ],
                ).event()
            )

        return True

async def main():
    parser = argparse.ArgumentParser(description="Wyoming Sherpa-ONNX SenseVoice Server")
    parser.add_argument("--model", required=True, help="Path to the SenseVoice ONNX model file")
    parser.add_argument("--tokens", required=True, help="Path to the tokens.txt file")
    parser.add_argument("--uri", default="tcp://0.0.0.0:10300", help="Wyoming server URI")
    parser.add_argument("--num-threads", type=int, default=4, help="Number of threads for inference")
    parser.add_argument("--use-itn", action="store_true", help="Enable Inverse Text Normalization")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("-tc", "--traditional-chinese", action="store_true",
                       help="Force output to Traditional Chinese (override language-based conversion)")
    group.add_argument("-sc", "--simplified-chinese", action="store_true",
                       help="Force output to Simplified Chinese (disable any Traditional Chinese conversion)")
    args = parser.parse_args()

    _LOGGER.info(f"Loading SenseVoice model from {args.model}")
    if not os.path.exists(args.model) or not os.path.exists(args.tokens):
        _LOGGER.error("Model or tokens file not found!")
        return

    engine = SenseVoiceEngine.load(
        args.model,
        args.tokens,
        num_threads=args.num_threads,
        use_itn=args.use_itn,
    )
    _LOGGER.info("Model loaded successfully")
    recognizer = engine.recognizer

    chinese_script_override = None
    if args.traditional_chinese:
        chinese_script_override = "tc"
        _LOGGER.info("Chinese script override: Traditional Chinese (--tc)")
    elif args.simplified_chinese:
        chinese_script_override = "sc"
        _LOGGER.info("Chinese script override: Simplified Chinese (--sc)")

    server = AsyncServer.from_uri(args.uri)
    _LOGGER.info(f"Ready! Listening on {args.uri}")

    # We need a factory to pass the recognizer to the handler
    def handler_factory(*args_inner, **kwargs_inner):
        return SherpaSenseVoiceHandler(recognizer, chinese_script_override, *args_inner, **kwargs_inner)

    await server.run(handler_factory)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
