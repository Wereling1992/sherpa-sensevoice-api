"""HTTP API entrypoint for Sherpa-ONNX SenseVoice STT (Cantonese-capable)."""

from __future__ import annotations

import argparse
import asyncio
import io
import logging
import os
import shutil
import subprocess
import threading
import wave
from contextlib import asynccontextmanager, suppress
from typing import Any, AsyncIterator, Callable, Optional

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from starlette.concurrency import run_in_threadpool

from sensevoice_engine import SenseVoiceEngine
from wyoming_sherpa_sensevoice import create_wyoming_server

APP_VERSION = "0.2.0"
DEFAULT_LANGUAGE = "yue-HK"
DEFAULT_MODEL_DIR = "/app/model"
DEFAULT_PORT = 2068
DEFAULT_WYOMING_URI = "tcp://0.0.0.0:10300"
VALID_SERVER_MODES = ("all", "api", "wyoming")
FFMPEG_TIMEOUT_SECONDS = 30.0
FFMPEG_OUTPUT_MAX_SECONDS = 121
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


class FfmpegUnavailableError(RuntimeError):
    """Raised when mp3/webm decoding is requested but ffmpeg is not installed."""


def _resolve_server_mode(server_mode: Optional[str] = None) -> str:
    """Resolve and validate SERVER_MODE (default: 'all' = HTTP API + Wyoming)."""
    if server_mode is None:
        server_mode = os.environ.get("SERVER_MODE", "all")
    mode = (server_mode or "all").strip().lower()
    if mode not in VALID_SERVER_MODES:
        raise ValueError(f"Unknown SERVER_MODE={server_mode!r} (expected 'all', 'api' or 'wyoming')")
    return mode


def _ffmpeg_bin() -> str:
    return os.environ.get("FFMPEG_BIN", "ffmpeg")


def _ffmpeg_available() -> bool:
    return shutil.which(_ffmpeg_bin()) is not None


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
    """Read ASR_MAX_CONCURRENCY; the single engine lock still serializes requests."""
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


def decode_with_ffmpeg(data: bytes) -> bytes:
    """Decode mp3/webm/other audio bytes to raw 16 kHz mono signed 16-bit PCM."""
    if not data:
        raise AudioFormatError("empty audio body")
    cmd = [
        _ffmpeg_bin(),
        "-nostdin",
        "-hide_banner",
        "-loglevel", "error",
        "-i", "pipe:0",
        "-map", "0:a:0",
        "-vn",
        "-t", str(FFMPEG_OUTPUT_MAX_SECONDS),
        "-f", "s16le",
        "-acodec", "pcm_s16le",
        "-ac", "1",
        "-ar", "16000",
        "pipe:1",
    ]
    try:
        proc = subprocess.run(
            cmd,
            input=data,
            capture_output=True,
            timeout=FFMPEG_TIMEOUT_SECONDS,
            check=False,
        )
    except FileNotFoundError as exc:
        raise FfmpegUnavailableError(
            "ffmpeg is not installed: mp3/webm uploads are unavailable; send WAV instead"
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise AudioFormatError("ffmpeg timed out while decoding audio") from exc
    if proc.returncode != 0:
        lines = proc.stderr.decode("utf-8", errors="replace").strip().splitlines()
        detail = lines[-1] if lines else f"exit code {proc.returncode}"
        raise AudioFormatError(f"ffmpeg failed to decode audio: {detail}")
    return proc.stdout


def _looks_like_wav(data: bytes, filename: str, content_type: str) -> bool:
    name = (filename or "").lower()
    ctype = (content_type or "").lower()
    if name.endswith(".wav") or ctype in {"audio/wav", "audio/x-wav", "audio/wave"}:
        return True
    return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE"


def decode_uploaded_audio(data: bytes, filename: str = "", content_type: str = "") -> tuple[bytes, int]:
    """Decode an uploaded wav/mp3/webm file into (pcm_int16, sample_rate)."""
    if not data:
        raise AudioFormatError("empty audio body")
    if _looks_like_wav(data, filename, content_type):
        return parse_wav_bytes(data)
    pcm = decode_with_ffmpeg(data)
    return parse_raw_pcm(pcm, 16000)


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
        mode: str = "api",
    ) -> None:
        self.engine: Optional[SenseVoiceEngine] = engine
        self.mode = mode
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
                "ASR_MAX_CONCURRENCY=%d requested, but this server uses one shared engine "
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
        body: dict[str, Any] = {
            "status": "ok" if self.model_loaded else ("error" if self.load_error else "loading"),
            "model_loaded": self.model_loaded,
            "mode": self.mode,
            "version": APP_VERSION,
        }
        if not _ffmpeg_available():
            body["warning"] = (
                "ffmpeg not found: mp3/webm uploads are unavailable; WAV uploads still work"
            )
        return (200 if self.model_loaded else 503), body


async def _close_wyoming_server(server: Any) -> None:
    with suppress(Exception):
        await server.stop()
    inner = getattr(server, "_server", None)
    if inner is not None:
        with suppress(Exception):
            inner.close()
            await inner.wait_closed()


async def _wyoming_supervisor(
    state: ASRState,
    uri: str,
    chinese_script_override: Optional[str],
    create_server: Optional[Callable[..., Any]] = None,
    restart_delay: float = 1.0,
) -> None:
    """Run the Wyoming server as an asyncio task; restart it if it crashes."""
    if create_server is None:
        create_server = create_wyoming_server
    attempt = 0
    load_error_logged = False
    while True:
        engine = state.engine if state.model_loaded else None
        if engine is None:
            if state.load_error:
                if not load_error_logged:
                    _LOGGER.error("Wyoming server not started: model failed to load: %s", state.load_error)
                    load_error_logged = True
                await asyncio.sleep(max(restart_delay, 0.5))
            else:
                await asyncio.sleep(0.1)
            continue
        load_error_logged = False
        server: Any = None
        try:
            server, handler_factory = create_server(engine, chinese_script_override, uri, state.lock)
            _LOGGER.info("Starting Wyoming server on %s (shared engine)", uri)
            await server.start(handler_factory)
            _LOGGER.info("Wyoming server listening on %s", uri)
            attempt = 0
            await asyncio.Future()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            attempt += 1
            _LOGGER.exception(
                "Wyoming server crashed on %s (attempt %d): %s; restarting in %.1fs",
                uri, attempt, exc, restart_delay,
            )
            await asyncio.sleep(restart_delay)
        finally:
            if server is not None:
                await _close_wyoming_server(server)


def create_app(
    engine: Optional[SenseVoiceEngine] = None,
    model_path: Optional[str] = None,
    tokens_path: Optional[str] = None,
    num_threads: Optional[int] = None,
    use_itn: Optional[bool] = None,
    auto_load: bool = True,
    server_mode: Optional[str] = None,
    wyoming_uri: Optional[str] = None,
    wyoming_restart_delay: float = 1.0,
) -> FastAPI:
    """Build the FastAPI app; tests can inject a fake engine."""
    mode = _resolve_server_mode(server_mode)
    if mode == "wyoming":
        raise ValueError("SERVER_MODE=wyoming must be started via run.sh (wyoming_sherpa_sensevoice.py)")
    if wyoming_uri is None:
        wyoming_uri = os.environ.get("WYOMING_URI", DEFAULT_WYOMING_URI)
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
        mode=mode,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        state.start_background_load()
        if not _ffmpeg_available():
            _LOGGER.warning(
                "ffmpeg not found: mp3/webm uploads to /v1/audio/transcriptions will fail; "
                "WAV uploads still work"
            )
        wyoming_task: Optional[asyncio.Task[None]] = None
        if mode == "all":
            wyoming_task = asyncio.create_task(
                _wyoming_supervisor(
                    state,
                    wyoming_uri,
                    _script_override_from_env(),
                    restart_delay=wyoming_restart_delay,
                ),
                name="wyoming-server",
            )
        try:
            yield
        finally:
            if wyoming_task is not None:
                wyoming_task.cancel()
                with suppress(asyncio.CancelledError):
                    await wyoming_task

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

    @app.post("/v1/audio/transcriptions")
    async def audio_transcriptions(request: Request) -> Any:
        """OpenAI-compatible transcription: multipart file + optional language/response_format."""
        if not state.model_loaded or state.engine is None:
            return JSONResponse(status_code=503, content={"error": "model not loaded"})

        content_type = request.headers.get("content-type", "").lower()
        if not content_type.startswith("multipart/form-data"):
            return JSONResponse(
                status_code=400,
                content={"error": "multipart/form-data with field 'file' is required"},
            )
        try:
            form = await request.form(max_part_size=MAX_AUDIO_BYTES)
        except Exception as exc:
            return JSONResponse(status_code=400, content={"error": f"invalid form body: {exc}"})

        upload = form.get("file")
        if upload is None:
            return JSONResponse(
                status_code=400,
                content={"error": "missing file field: send multipart/form-data with field 'file'"},
            )
        if isinstance(upload, str):
            return JSONResponse(
                status_code=400,
                content={"error": "field 'file' must be an uploaded file, not a plain form field"},
            )

        # 'model' is accepted for OpenAI client compatibility but intentionally ignored.
        raw_language = form.get("language")
        language = (
            raw_language.strip()
            if isinstance(raw_language, str) and raw_language.strip()
            else DEFAULT_LANGUAGE
        )
        raw_format = form.get("response_format")
        response_format = (
            raw_format.strip().lower()
            if isinstance(raw_format, str) and raw_format.strip()
            else "json"
        )
        if response_format not in {"json", "text"}:
            return JSONResponse(
                status_code=400,
                content={"error": "response_format must be 'json' or 'text'"},
            )

        data = await upload.read()
        try:
            pcm, rate = await run_in_threadpool(
                decode_uploaded_audio,
                data,
                upload.filename or "",
                upload.content_type or "",
            )
        except FfmpegUnavailableError as exc:
            return JSONResponse(status_code=503, content={"error": str(exc)})
        except AudioFormatError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

        try:
            text, _tag_info = await run_in_threadpool(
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

        if response_format == "text":
            return PlainTextResponse(content=text, status_code=200)
        return JSONResponse(status_code=200, content={"text": text})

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
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("API_PORT", str(DEFAULT_PORT))),
        help="HTTP API bind port",
    )
    parser.add_argument(
        "--server-mode",
        default=os.environ.get("SERVER_MODE", "all"),
        help="'all' (HTTP API + Wyoming, default) or 'api' (HTTP API only)",
    )
    parser.add_argument(
        "--wyoming-uri",
        default=os.environ.get("WYOMING_URI", DEFAULT_WYOMING_URI),
        help="Wyoming listen URI used when --server-mode all",
    )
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
        server_mode=args.server_mode,
        wyoming_uri=args.wyoming_uri,
    )
    import uvicorn

    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
