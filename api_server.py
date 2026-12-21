"""HTTP API entrypoint for Sherpa-ONNX SenseVoice STT (Cantonese-capable)."""

from __future__ import annotations

import argparse
import io
import logging
import os
import threading
import wave
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Optional

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from sensevoice_engine import SenseVoiceEngine

APP_VERSION = "0.1.1"
DEFAULT_LANGUAGE = "yue-HK"
DEFAULT_MODEL_DIR = "/app/model"
# Realistic speech sample rates only; extreme rates make the sherpa-onnx
# resampler burn CPU (or die) and block the shared engine lock forever.
MIN_SAMPLE_RATE = 8000
MAX_SAMPLE_RATE = 48000
# Cap audio length so one request can never hold the engine lock for minutes.
MAX_AUDIO_SECONDS = 120.0
MAX_AUDIO_BYTES = int(MAX_AUDIO_SECONDS * MAX_SAMPLE_RATE * 2)

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
_LOGGER = logging.getLogger(__name__)


class AudioFormatError(ValueError):
    """Raised when the request audio cannot be decoded as supported PCM."""


class ModelNotLoadedError(RuntimeError):
    """Raised when inference is requested before the model finished loading."""


class ServerBusyError(RuntimeError):
    """Raised when the shared engine lock is held longer than the wait timeout."""


def _validate_sample_rate(sample_rate: int) -> None:
    """Reject sample rates outside the realistic speech range."""
    if not MIN_SAMPLE_RATE <= sample_rate <= MAX_SAMPLE_RATE:
        raise AudioFormatError(
            f"sample_rate must be between {MIN_SAMPLE_RATE} and {MAX_SAMPLE_RATE}"
        )


def _validate_duration(num_frames: int, sample_rate: int) -> None:
    """Reject audio longer than MAX_AUDIO_SECONDS."""
    duration = num_frames / sample_rate
    if duration > MAX_AUDIO_SECONDS:
        raise AudioFormatError(f"audio too long: {duration:.1f}s (max {MAX_AUDIO_SECONDS:.0f}s)")


def _parse_max_concurrency() -> int:
    """Read ASR_MAX_CONCURRENCY; v0.1.1 still serializes on the single engine lock."""
    raw = os.environ.get("ASR_MAX_CONCURRENCY", "1")
    try:
        value = int(raw)
    except ValueError:
        _LOGGER.warning("Invalid ASR_MAX_CONCURRENCY=%r, falling back to 1", raw)
        return 1
    return max(1, value)


def _parse_lock_timeout() -> float:
    """Read ASR_LOCK_TIMEOUT (seconds to wait for the shared engine lock)."""
    raw = os.environ.get("ASR_LOCK_TIMEOUT", "60")
    try:
        value = float(raw)
    except ValueError:
        _LOGGER.warning("Invalid ASR_LOCK_TIMEOUT=%r, falling back to 60", raw)
        return 60.0
    return value if value > 0 else 60.0


def _script_override_from_env() -> Optional[str]:
    traditional = os.environ.get("TRADITIONAL_CHINESE", "").strip().lower()
    simplified = os.environ.get("SIMPLIFIED_CHINESE", "").strip().lower()
    if traditional in {"true", "1"}:
        return "tc"
    if simplified in {"true", "1"}:
        return "sc"
    return None


def parse_wav_bytes(data: bytes) -> tuple[bytes, int]:
    """Decode uncompressed 16-bit mono PCM WAV bytes into (pcm, sample_rate)."""
    if not data:
        raise AudioFormatError("empty audio body")
    try:
        with wave.open(io.BytesIO(data), "rb") as wav:
            if wav.getcomptype() != "NONE":
                raise AudioFormatError("WAV must be uncompressed PCM")
            if wav.getsampwidth() != 2:
                raise AudioFormatError("WAV must be 16-bit PCM (sampwidth=2)")
            if wav.getnchannels() != 1:
                raise AudioFormatError("WAV must be mono (channels=1)")
            sample_rate = wav.getframerate()
            _validate_sample_rate(sample_rate)
            num_frames = wav.getnframes()
            _validate_duration(num_frames, sample_rate)
            pcm = wav.readframes(num_frames)
    except AudioFormatError:
        raise
    except (wave.Error, EOFError, ValueError) as exc:
        detail = str(exc) or "not a valid RIFF/WAVE file"
        raise AudioFormatError(f"invalid WAV: {detail}") from exc
    if not pcm:
        raise AudioFormatError("WAV contains no audio frames")
    if len(pcm) % 2 != 0:
        raise AudioFormatError("WAV PCM data length must be a multiple of 2 bytes")
    return pcm, sample_rate


def parse_raw_pcm(data: bytes, sample_rate: int) -> tuple[bytes, int]:
    """Validate raw signed 16-bit little-endian mono PCM bytes."""
    if not data:
        raise AudioFormatError("empty PCM body")
    if len(data) % 2 != 0:
        raise AudioFormatError("PCM body length must be a multiple of 2 bytes (int16)")
    _validate_sample_rate(sample_rate)
    _validate_duration(len(data) // 2, sample_rate)
    return data, sample_rate


_MISSING_WAV_MESSAGE = (
    "missing WAV file: send multipart/form-data with field 'file', or use ?format=pcm"
)


async def read_wav_upload(request: Request) -> bytes:
    """Return WAV bytes from a multipart 'file' field, or the raw body.

    The body is read here rather than via a FastAPI ``File(...)`` parameter:
    with a File parameter FastAPI parses form bodies first, so a plain
    urlencoded body got consumed before ``request.body()`` and raised
    ``RuntimeError: Stream consumed`` (HTTP 500).
    """
    content_type = request.headers.get("content-type", "").lower()
    if content_type.startswith(("multipart/form-data", "application/x-www-form-urlencoded")):
        try:
            form = await request.form(max_part_size=MAX_AUDIO_BYTES)
        except Exception as exc:
            raise AudioFormatError(f"invalid form body: {exc}") from exc
        upload = form.get("file")
        if upload is None:
            raise AudioFormatError(_MISSING_WAV_MESSAGE)
        if isinstance(upload, str):
            raise AudioFormatError("field 'file' must be an uploaded file, not a plain form field")
        return await upload.read()
    raw = await request.body()
    if not raw:
        raise AudioFormatError(_MISSING_WAV_MESSAGE)
    return raw


class ASRState:
    """Holds the single shared engine, serialization lock and load state."""

    def __init__(
        self,
        engine: Optional[SenseVoiceEngine] = None,
        model_path: str = "",
        tokens_path: str = "",
        num_threads: int = 4,
        use_itn: bool = True,
        auto_load: bool = True,
    ) -> None:
        self.engine: Optional[SenseVoiceEngine] = engine
        self.lock = threading.Lock()
        self.model_loaded = engine is not None
        self.load_error: Optional[str] = None
        self.max_concurrency = _parse_max_concurrency()
        self.lock_timeout = _parse_lock_timeout()
        self._model_path = model_path
        self._tokens_path = tokens_path
        self._num_threads = num_threads
        self._use_itn = use_itn
        self._auto_load = auto_load and engine is None
        self._load_thread: Optional[threading.Thread] = None
        self._load_started = False
        if self._auto_load and self.max_concurrency > 1:
            _LOGGER.warning(
                "ASR_MAX_CONCURRENCY=%d requested, but v0.1.1 uses one shared engine "
                "serialized by a lock (effective concurrency 1)",
                self.max_concurrency,
            )

    def start_background_load(self) -> None:
        if not self._auto_load or self._load_started:
            return
        self._load_started = True
        self._load_thread = threading.Thread(target=self._load, name="sensevoice-model-load", daemon=True)
        self._load_thread.start()

    def _load(self) -> None:
        try:
            _LOGGER.info("Loading SenseVoice model from %s", self._model_path)
            if not os.path.exists(self._model_path) or not os.path.exists(self._tokens_path):
                raise FileNotFoundError("Model or tokens file not found!")
            engine = SenseVoiceEngine.load(
                self._model_path,
                self._tokens_path,
                num_threads=self._num_threads,
                use_itn=self._use_itn,
            )
            self.engine = engine
            self.model_loaded = True
            _LOGGER.info("Model loaded successfully")
        except Exception as exc:
            self.load_error = str(exc)
            _LOGGER.exception("Model load failed: %s", exc)

    def transcribe(
        self,
        pcm: bytes,
        sample_rate: int,
        language: Optional[str],
        chinese_script_override: Optional[str],
    ) -> tuple[str, dict[str, Any]]:
        engine = self.engine
        if engine is None or not self.model_loaded:
            raise ModelNotLoadedError("model not loaded")
        if not self.lock.acquire(timeout=self.lock_timeout):
            raise ServerBusyError(f"engine busy for more than {self.lock_timeout:.0f}s")
        try:
            return engine.transcribe(
                pcm,
                sample_rate=sample_rate,
                language=language,
                chinese_script_override=chinese_script_override,
            )
        finally:
            self.lock.release()

    def health(self) -> tuple[int, dict[str, Any]]:
        if self.model_loaded:
            return 200, {
                "status": "ok",
                "model_loaded": True,
                "mode": "api",
                "version": APP_VERSION,
            }
        status = "error" if self.load_error else "loading"
        return 503, {
            "status": status,
            "model_loaded": False,
            "mode": "api",
            "version": APP_VERSION,
        }


def create_app(
    engine: Optional[SenseVoiceEngine] = None,
    model_path: Optional[str] = None,
    tokens_path: Optional[str] = None,
    num_threads: Optional[int] = None,
    use_itn: Optional[bool] = None,
    auto_load: bool = True,
) -> FastAPI:
    """Build the FastAPI app; tests can inject a fake engine."""
    if model_path is None:
        model_dir = os.environ.get("MODEL_DIR", DEFAULT_MODEL_DIR)
        model_path = os.path.join(model_dir, "model.int8.onnx")
    if tokens_path is None:
        model_dir = os.environ.get("MODEL_DIR", DEFAULT_MODEL_DIR)
        tokens_path = os.path.join(model_dir, "tokens.txt")
    if num_threads is None:
        try:
            num_threads = int(os.environ.get("NUM_THREADS", "4"))
        except ValueError:
            num_threads = 4
    if use_itn is None:
        use_itn = os.environ.get("USE_ITN", "1").strip().lower() not in {"0", "false", "no"}

    state = ASRState(
        engine=engine,
        model_path=model_path,
        tokens_path=tokens_path,
        num_threads=num_threads,
        use_itn=use_itn,
        auto_load=auto_load,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        state.start_background_load()
        yield

    app = FastAPI(
        title="Sherpa SenseVoice API",
        version=APP_VERSION,
        description="Cantonese-capable Sherpa-ONNX SenseVoice speech-to-text HTTP API. Intranet use only.",
        lifespan=lifespan,
    )
    app.state.asr_state = state

    @app.get("/health")
    async def health() -> JSONResponse:
        status_code, body = state.health()
        return JSONResponse(status_code=status_code, content=body)

    @app.post("/asr")
    async def asr(
        request: Request,
        format: str = Query(
            "wav",
            description="Audio format: 'wav' (multipart file= or raw WAV body) or 'pcm' (raw body)",
        ),
        sample_rate: int = Query(16000, description="Sample rate for raw PCM input (8000-48000)"),
        language: str = Query(DEFAULT_LANGUAGE, description="Language hint for OpenCC Traditional Chinese profile"),
        emotion: bool = Query(False, description="Include SenseVoice emotion tag in the response"),
    ) -> JSONResponse:
        if not state.model_loaded or state.engine is None:
            return JSONResponse(status_code=503, content={"error": "model not loaded"})

        audio_format = (format or "wav").lower()
        try:
            if audio_format == "wav":
                raw_wav = await read_wav_upload(request)
                pcm, rate = parse_wav_bytes(raw_wav)
            elif audio_format == "pcm":
                raw_pcm = await request.body()
                pcm, rate = parse_raw_pcm(raw_pcm, sample_rate)
            else:
                raise AudioFormatError("format must be 'wav' or 'pcm'")
        except AudioFormatError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

        try:
            text, tag_info = await run_in_threadpool(
                state.transcribe,
                pcm,
                rate,
                language,
                _script_override_from_env(),
            )
        except ModelNotLoadedError:
            return JSONResponse(status_code=503, content={"error": "model not loaded"})
        except ServerBusyError:
            return JSONResponse(status_code=503, content={"error": "server busy"})
        except Exception as exc:
            _LOGGER.exception("Inference failed: %s", exc)
            return JSONResponse(status_code=500, content={"error": "inference failed"})

        body: dict[str, Any] = {
            "text": text,
            "language": tag_info.get("language") or "und",
        }
        if emotion:
            body["emotion"] = tag_info.get("emotion")
        return JSONResponse(status_code=200, content=body)

    return app


def build_arg_parser() -> argparse.ArgumentParser:
    model_dir = os.environ.get("MODEL_DIR", DEFAULT_MODEL_DIR)
    parser = argparse.ArgumentParser(description="Sherpa-ONNX SenseVoice HTTP API Server")
    parser.add_argument(
        "--model",
        default=os.environ.get("MODEL_PATH", os.path.join(model_dir, "model.int8.onnx")),
        help="Path to the SenseVoice ONNX model file",
    )
    parser.add_argument(
        "--tokens",
        default=os.environ.get("TOKENS_PATH", os.path.join(model_dir, "tokens.txt")),
        help="Path to the tokens.txt file",
    )
    parser.add_argument("--host", default=os.environ.get("API_HOST", "0.0.0.0"), help="Bind host")
    parser.add_argument("--port", type=int, default=int(os.environ.get("API_PORT", "8000")), help="Bind port")
    parser.add_argument(
        "--num-threads",
        type=int,
        default=int(os.environ.get("NUM_THREADS", "4")),
        help="Number of threads for inference",
    )
    parser.add_argument(
        "--use-itn",
        action="store_true",
        default=os.environ.get("USE_ITN", "1").strip().lower() not in {"0", "false", "no"},
        help="Enable Inverse Text Normalization",
    )
    return parser


def main() -> None:
    args = build_arg_parser().parse_args()
    app = create_app(
        model_path=args.model,
        tokens_path=args.tokens,
        num_threads=args.num_threads,
        use_itn=args.use_itn,
    )
    import uvicorn

    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
