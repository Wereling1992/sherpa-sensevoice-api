# sherpa-sensevoice-api

Speech-to-text server that turns audio into text on your own machine, running entirely on CPU. It hears Cantonese, Mandarin, English, Japanese and Korean. It is built on [Sherpa-ONNX](https://github.com/k2-fsa/sherpa-onnx) and [SenseVoice](https://github.com/FunAudioLLM/SenseVoice) and serves **three entry points from one process**:

- **OpenAI-compatible HTTP API** on port `2068`: `POST /v1/audio/transcriptions` (for Open WebUI, OpenAI clients and any app)
- **Simple HTTP API** on port `2068`: `POST /asr` (legacy endpoint, kept for existing clients) and `GET /health`
- **Wyoming protocol** on port `10300` (for Home Assistant)

> **Intranet use only.** The server listens on `0.0.0.0` with no login, no TLS and no rate limit. Keep it on your local network. If you need it on the internet, put it behind your own authenticating reverse proxy.

- **Data source:** model weights from [csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09) on Hugging Face (about 226 MiB), downloaded on first start into the `/app/model` folder
- **Runs as:** a standalone Docker container on CPU only, as non-root user `app`, serving HTTP on port `2068` and Wyoming on port `10300` at the same time by default (`SERVER_MODE=all`)

Source, issues, and documentation: [github.com/Wereling1992/sherpa-sensevoice-api](https://github.com/Wereling1992/sherpa-sensevoice-api)

## What's new in 0.2.1

- **Smaller Docker image:** apt packages are now installed with `--no-install-recommends`, trimming the image without changing any features.

## What's new in 0.2.0

- **Three-in-one entrypoint:** `SERVER_MODE=all` is now the default. One process starts the FastAPI server on port `2068` and the Wyoming server on port `10300` on the same event loop, sharing one SenseVoice engine and one lock. `SERVER_MODE=api` and `SERVER_MODE=wyoming` remain for isolated tests or fallback.
- **New OpenAI-compatible endpoint:** `POST /v1/audio/transcriptions` accepts WAV, MP3 and WebM uploads and returns `{"text": "..."}` (or plain text with `response_format=text`).
- **New port `2068`:** the HTTP API moved from port `8000` to `2068`. **This is a breaking change for v0.1.1 HTTP clients**; update your URLs and port mappings. Wyoming port `10300` is unchanged, so Home Assistant needs no change.
- **ffmpeg dependency:** the container now installs `ffmpeg` so MP3 and WebM recordings can be decoded to 16 kHz mono PCM. WAV still works without ffmpeg.
- **Wyoming crash recovery:** in `all` mode a crashed Wyoming task is logged and restarted automatically without taking down the HTTP API.
- **Health hint for ffmpeg:** if `ffmpeg` is missing, `/health` adds a `warning` field and the startup log mentions it; WAV uploads still work.

## Features

- **Three ways in, one process:** `POST /asr` and `POST /v1/audio/transcriptions` over HTTP on port `2068`, plus the original Wyoming protocol on port `10300`.
- **OpenAI-compatible transcription:** upload `wav`, `mp3` or `webm` with multipart field `file=`; send any `model` value (ignored); choose a `language` profile and `response_format` (`json` or `text`).
- **Cantonese-capable model:** the SenseVoice int8 model recognises Cantonese, Mandarin, English, Japanese and Korean.
- **Traditional Chinese output:** SenseVoice tags are stripped and text is converted with OpenCC. Pick a profile with `language` (`yue-HK` by default), or force a script with `TRADITIONAL_CHINESE=true` / `SIMPLIFIED_CHINESE=true`.
- **Optional emotion tag:** on `/asr`, add `?emotion=true` and the reply includes one of `HAPPY`, `SAD`, `ANGRY`, `NEUTRAL`, `FEARFUL`, `DISGUSTED`, `SURPRISED` (or `null` when the model finds none). The OpenAI endpoint does not return emotion.
- **WAV, raw PCM, MP3 or WebM:** `/asr` takes WAV or raw PCM; `/v1/audio/transcriptions` takes WAV, MP3 or WebM. Sample rates from 8 kHz to 48 kHz are accepted, and clips can be up to 120 seconds long.
- **Clear errors, no stuck engine:** malformed audio, stereo or compressed WAV, odd-sized PCM, extreme sample rates and clips over 120 seconds get HTTP 400 with a short message. A request that waits longer than `ASR_LOCK_TIMEOUT` (60 seconds by default) gets HTTP 503 `server busy` instead of hanging.
- **One job at a time:** a single engine sits behind a lock shared by HTTP and Wyoming, so requests queue. `/health` keeps answering while a job runs, and returns 503 until the model has loaded.
- **Built-in health check:** `/health` reports `ok`, `loading` or `error`. Docker probes it every 30 seconds, or opens a TCP connection to port `10300` in Wyoming-only mode.
- **Small, non-root image:** the container runs as uid `1000` (`app`) and is based on `python:3.11-slim-bookworm` with `ffmpeg`.
- **Intranet only, by design:** no account, no TLS, no rate limit. Do not expose it to the public internet.

## Installation

1. Make sure Docker is installed and running.
2. Start the container:

   ```bash
   docker run -d \
     --name sherpa-sensevoice-api \
     -p 2068:2068 \
     -p 10300:10300 \
     -v sherpa-sensevoice-models:/app/model \
     --restart unless-stopped \
     wereling1992/sherpa-sensevoice-api:0.2.1
   ```

3. First start downloads the model (about 226 MiB: `model.int8.onnx` and `tokens.txt`) into the `/app/model` volume; later starts reuse it. Watch progress with `docker logs -f sherpa-sensevoice-api`.
4. Confirm it is ready: `curl http://localhost:2068/health`. It is ready when it returns HTTP 200 with `"model_loaded": true` and `"mode": "all"`.
5. Send audio with the examples below.
6. To stop or remove it: `docker stop sherpa-sensevoice-api && docker rm sherpa-sensevoice-api`.

The model is downloaded into the volume, not baked into the image. Keep `sherpa-sensevoice-models:/app/model` mounted, otherwise a recreated container downloads everything again.

The container runs as uid `1000` (`app`). If you prefer a host folder such as `-v "$(pwd)/model:/app/model"`, make sure that folder is writable by uid `1000`, for example `sudo chown -R 1000:1000 ./model`.

Images are published for `linux/amd64` and `linux/arm64`; tags `latest` and `0.2.1` point at the same image. The container's built-in `HEALTHCHECK` calls `/health` every 30 s with a 5 s timeout and 3 retries, after a 120 s start period. In `SERVER_MODE=wyoming` it opens a TCP connection to port `10300` instead.

### Tags

Images are published on Docker Hub:

| Tag | Notes |
|---|---|
| `latest` | Current release; today points at `0.2.1` |
| `0.2.1` | Current release |

Both tags point at the same image for `linux/amd64` and `linux/arm64`.

### Docker Compose

`docker-compose.yml` in the repository builds the image locally and runs the three-in-one server:

```yaml
services:
  sherpa-sensevoice:
    build: .
    image: sherpa-sensevoice-api:0.2.1
    container_name: sherpa-sensevoice-api
    ports:
      - "2068:2068"    # HTTP API (/asr + OpenAI-compatible /v1/audio/transcriptions)
      - "10300:10300"  # Wyoming protocol (Home Assistant)
    volumes:
      - ./model:/app/model
    environment:
      SERVER_MODE: all
      MODEL_REPO: csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09
      NUM_THREADS: "4"
      ASR_MAX_CONCURRENCY: "1"
    restart: unless-stopped
```

Run it with:

```bash
docker compose up -d --build
```

This builds `sherpa-sensevoice-api:0.2.1` from source, publishes both ports, and keeps the model in `./model`. `--build` rebuilds the local image from the repository.

### Home Assistant (Wyoming)

The Wyoming protocol is enabled in the default `all` mode, so no extra configuration is needed. Publish port `10300` (as in the Docker command above), then:

1. Open Home Assistant and go to **Settings → Devices & Services**.
2. Click **Add Integration** and search for **Wyoming Protocol**.
3. Enter the LAN IP address of the Docker machine and port `10300`.
4. Go to **Settings → Voice Assistants** and pick this server as the Speech-to-Text engine.

To run a Wyoming-only server (no HTTP API, useful for isolated testing or fallback), start the container with `SERVER_MODE=wyoming` and publish port `10300`:

```bash
docker run -d \
  --name wyoming-sherpa-sensevoice \
  -p 10300:10300 \
  -v sherpa-sensevoice-models:/app/model \
  -e SERVER_MODE=wyoming \
  --restart unless-stopped \
  wereling1992/sherpa-sensevoice-api:0.2.1
```

Wyoming mode keeps the upstream behaviour: `Describe`, `Transcribe`, automatic OpenCC by language code, and the `TRADITIONAL_CHINESE` / `SIMPLIFIED_CHINESE` overrides (the same as the upstream `-tc` / `-sc` flags).

### Open WebUI

Point Open WebUI's Speech-to-Text (STT) settings at this server:

- **STT Engine:** OpenAI (or "OpenAI API" depending on your Open WebUI version)
- **STT Base URL:** `http://<host>:2068/v1`
- **API Key:** any non-empty placeholder, for example `not-needed` (the server does not check it)
- **STT Model:** any value, for example `whisper-1` or `sensevoice` (the server ignores `model` and always uses SenseVoice)
- **Language:** optional; leave default for Cantonese (`yue-HK`), or set `zh-TW`, `zh-HK`, `yue`, `en`, etc.

Open WebUI records from the browser, usually as WebM, so the container ships `ffmpeg` to decode it. Test the wiring from the Docker host:

```bash
curl -s -X POST 'http://localhost:2068/v1/audio/transcriptions' \
  -F 'file=@sample.webm' \
  -F 'model=whisper-1'
```

```json
{"text":"呢幾個字都表達唔到我想講嘅意思"}
```

## Configuration

All settings are environment variables, so no configuration file is needed.

| Variable | Default | Description |
|---|---|---|
| `SERVER_MODE` | `all` | `all` runs HTTP API + Wyoming in one process (default); `api` runs only the HTTP API on port `2068`; `wyoming` runs only the Wyoming server on port `10300`. Any other value stops the container before the model is downloaded. |
| `MODEL_REPO` | `csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09` | Hugging Face repo used for the first-start download |
| `MODEL_DIR` | `/app/model` | Folder holding `model.int8.onnx` and `tokens.txt`; mount a volume here |
| `NUM_THREADS` | `4` | CPU threads for inference |
| `ASR_MAX_CONCURRENCY` | `1` | Reserved for future tuning. This version runs every request one at a time on a single engine lock shared by HTTP and Wyoming; a value above `1` logs a warning and still runs one at a time. |
| `ASR_LOCK_TIMEOUT` | `60` | Seconds a request waits for the engine before returning HTTP 503 `server busy`. An invalid or non-positive value falls back to `60` with a warning. |
| `USE_ITN` | `1` | `0`, `false` or `no` turns off inverse text normalization (number and punctuation formatting). Read by `api_server.py` when it starts; the container entrypoint always passes `--use-itn`, so Docker runs keep it on. |
| `API_HOST` | `0.0.0.0` | Listen address for the HTTP API (intranet only) |
| `API_PORT` | `2068` | Listen port for the HTTP API |
| `WYOMING_PORT` | `10300` | Listen port for Wyoming in `all` / `wyoming` modes |
| `WYOMING_URI` | `tcp://0.0.0.0:10300` | Full Wyoming bind URI when running `api_server.py` directly with `SERVER_MODE=all` |
| `FFMPEG_BIN` | `ffmpeg` | Path or name of the ffmpeg binary used for MP3/WebM decoding |
| `TRADITIONAL_CHINESE` | (not set) | `true` or `1` forces Traditional Chinese output in HTTP and Wyoming modes |
| `SIMPLIFIED_CHINESE` | (not set) | `true` or `1` forces Simplified Chinese output in HTTP and Wyoming modes. If both are set, Traditional wins. |

## API

The interactive docs are at `http://<host>:2068/docs`, and the OpenAPI schema is at `/openapi.json`. There is no authentication.

### `GET /health`

```bash
curl -s http://localhost:2068/health
```

Model loaded (HTTP 200):

```json
{"status":"ok","model_loaded":true,"mode":"all","version":"0.2.1"}
```

Still loading, or loading failed (HTTP 503):

```json
{"status":"loading","model_loaded":false,"mode":"all","version":"0.2.1"}
```

When loading failed, `status` is `"error"` and the HTTP code is still 503. In `SERVER_MODE=api` the `mode` field is `"api"`; in `all` it is `"all"`.

If `ffmpeg` is not installed, `/health` adds a `warning` field explaining that MP3/WebM uploads are unavailable while WAV uploads still work, for example:

```json
{"status":"ok","model_loaded":true,"mode":"all","version":"0.2.1","warning":"ffmpeg not found: mp3/webm uploads are unavailable; WAV uploads still work"}
```

### `POST /v1/audio/transcriptions` (OpenAI-compatible)

Send a multipart form with one audio file and get back JSON with the recognised text. This endpoint is compatible with OpenAI STT clients and Open WebUI.

| Form field | Required | Default | Description |
|---|---|---|---|
| `file` | yes | — | Audio upload: `wav`, `mp3` or `webm`. WAV is decoded by Python; MP3/WebM are decoded with `ffmpeg` to 16 kHz mono PCM. |
| `model` | no | — | Accepted for client compatibility and ignored; the server always uses the single SenseVoice engine. Any value is accepted. |
| `language` | no | `yue-HK` | OpenCC profile for Traditional Chinese conversion. Same table as `/asr`; other values such as `en` skip conversion. This does not force the model language. |
| `response_format` | no | `json` | `json` returns `{"text":"..."}`; `text` returns the plain text body. Any other value returns HTTP 400. |

The endpoint returns only `text`; it does not return `language` or `emotion` (use `/asr?emotion=true` if you need them). The `?emotion=true` query parameter has no effect here.

WAV upload:

```bash
curl -s -X POST 'http://localhost:2068/v1/audio/transcriptions' \
  -F 'file=@sample.wav' \
  -F 'model=whisper-1'
```

```json
{"text":"呢幾個字都表達唔到我想講嘅意思"}
```

WebM upload (for example Open WebUI browser recordings), JSON response:

```bash
curl -s -X POST 'http://localhost:2068/v1/audio/transcriptions' \
  -F 'file=@sample.webm' \
  -F 'model=whisper-1' \
  -F 'response_format=json'
```

MP3 upload, plain text response, with a language profile:

```bash
curl -s -X POST 'http://localhost:2068/v1/audio/transcriptions' \
  -F 'file=@sample.mp3' \
  -F 'language=yue' \
  -F 'response_format=text'
```

OpenAI Python client:

```python
from openai import OpenAI

client = OpenAI(base_url="http://localhost:2068/v1", api_key="not-needed")
with open("sample.webm", "rb") as audio:
    result = client.audio.transcriptions.create(
        model="whisper-1",  # accepted and ignored
        file=audio,
    )
print(result.text)
```

Errors use the same JSON form as `/asr`, `{"error":"..."}`:

| HTTP | When | Response |
|---|---|---|
| 400 | Missing `file`, non-multipart request, unsupported `response_format`, bad WAV, MP3/WebM that ffmpeg cannot decode, audio over 120 seconds | `{"error":"..."}` |
| 503 | Model still loading or failed to load | `{"error":"model not loaded"}` |
| 503 | `ffmpeg` is not installed and an MP3/WebM file was uploaded | `{"error":"ffmpeg is not installed: ..."}` |
| 503 | The engine stays busy longer than `ASR_LOCK_TIMEOUT` | `{"error":"server busy"}` |
| 500 | The engine raised an error during inference; the error is logged and the server keeps running | `{"error":"inference failed"}` |

### `POST /asr`

Send one audio clip and get back JSON with the text, language and optionally emotion. Query parameters:

| Parameter | Default | Description |
|---|---|---|
| `format` | `wav` | `wav` (multipart field `file=` or raw WAV body) or `pcm` (raw body) |
| `sample_rate` | `16000` | Sample rate for raw PCM, 8–48 kHz. WAV files use the rate in their header and share the same range. |
| `language` | `yue-HK` | OpenCC profile used for Traditional Chinese conversion. See [Audio and Recognition](#audio-and-recognition). Other values, such as `en`, skip conversion. |
| `emotion` | `false` | `true` adds an `emotion` field to the reply |

Response fields:

| Field | Description |
|---|---|
| `text` | Recognised text with SenseVoice tags removed and OpenCC conversion applied |
| `language` | Language the model heard: `yue`, `zh`, `en`, `ja` or `ko`, or `und` when no tag is found. This is separate from the `language` query setting. |
| `emotion` | Only with `emotion=true`: one of `HAPPY`, `SAD`, `ANGRY`, `NEUTRAL`, `FEARFUL`, `DISGUSTED`, `SURPRISED`, or `null` |

### Example Requests (`/asr`)

WAV file with the multipart `file=` field:

```bash
curl -s -X POST 'http://localhost:2068/asr' \
  -F 'file=@sample.wav'
```

```json
{"text":"呢幾個字都表達唔到我想講嘅意思","language":"yue"}
```

With the emotion tag:

```bash
curl -s -X POST 'http://localhost:2068/asr?emotion=true' \
  -F 'file=@sample.wav'
```

```json
{"text":"呢幾個字都表達唔到我想講嘅意思","language":"yue","emotion":"NEUTRAL"}
```

Raw 16-bit PCM with `?format=pcm`:

```bash
curl -s -X POST 'http://localhost:2068/asr?format=pcm&sample_rate=16000&emotion=true' \
  -H 'Content-Type: application/octet-stream' \
  --data-binary @audio.pcm
```

A raw WAV body also works, as long as the request is not sent as a form, for example `curl -H 'Content-Type: application/octet-stream' --data-binary @sample.wav`. With curl's default `application/x-www-form-urlencoded` content type the body is parsed as a form and you get `400 missing WAV file`; add the header above. Raw PCM is read from the body directly, so any content type works there.

### Error Responses (`/asr`)

Errors come back as JSON in the form `{"error":"..."}`.

| HTTP | When | Response |
|---|---|---|
| 400 | Invalid or missing audio, bad WAV, unknown `format`, `sample_rate` outside 8–48 kHz, audio over 120 seconds, odd-sized PCM body | `{"error":"..."}` |
| 503 | Model still loading or failed to load | `{"error":"model not loaded"}` |
| 503 | The engine stays busy longer than `ASR_LOCK_TIMEOUT` | `{"error":"server busy"}` |
| 500 | The engine raised an error during inference; the error is logged and the server keeps running | `{"error":"inference failed"}` |

## Audio and Recognition

- **WAV:** uncompressed 16-bit PCM, mono. Sample rate 8–48 kHz, read from the file header. A non-16 kHz WAV is passed to the engine at its own rate, the same way the upstream Wyoming server does it.
- **Raw PCM (`/asr?format=pcm`):** signed 16-bit little-endian, mono. The byte length must be a multiple of 2. `sample_rate` defaults to `16000` and must be between 8 and 48 kHz.
- **MP3 / WebM (`/v1/audio/transcriptions`):** decoded with `ffmpeg` to 16 kHz mono signed 16-bit PCM, then sent to the same engine. The container image includes `ffmpeg`; for a local source install, install it with your system package manager (for example `apt-get install ffmpeg` or `brew install ffmpeg`).
- **Length limit:** 120 seconds for WAV, raw PCM and ffmpeg-decoded audio. Longer clips return HTTP 400 `audio too long: ...`.
- **Whole clips only:** one request transcribes one clip. There are no partial results and no streaming transcription.
- **Tag stripping and OpenCC:** every `<|...|>` tag is removed before conversion. Conversion depends on the `language` setting sent to `/asr` or `/v1/audio/transcriptions`, or the language sent by the Wyoming client:

  | `language` setting | OpenCC profile |
  |---|---|
  | `yue-HK` (default), `yue`, `zh-HK` | `s2hk` (Hong Kong Traditional) |
  | `zh-TW` | `s2twp` (Taiwan Traditional with phrase conversion) |
  | `zh-Hant`, `yue-Hant` | `s2t` (generic Traditional) |
  | anything else, such as `en` | none, no conversion |

  Note that `zh` is not a conversion profile: it skips conversion, and the model's own output is Simplified Chinese, so `zh` returns Simplified text. Use `zh-HK`, `yue-HK` or `zh-TW` when you need Traditional characters.

- **Script overrides:** `TRADITIONAL_CHINESE=true` (or `1`) forces Traditional Chinese: it uses the profile for the language when there is one, otherwise `s2t`. `SIMPLIFIED_CHINESE=true` (or `1`) converts to Simplified with `t2s`. If both are set, Traditional wins.
- **Emotion:** only returned by `/asr?emotion=true`. The seven tags are `HAPPY`, `SAD`, `ANGRY`, `NEUTRAL`, `FEARFUL`, `DISGUSTED`, `SURPRISED`; if none is found the value is `null`. The OpenAI-compatible endpoint never returns emotion.
- **One request at a time:** the engine is shared by HTTP and Wyoming on one process and protected by one lock. A long clip makes later requests wait; if the wait passes `ASR_LOCK_TIMEOUT`, the waiting request gets HTTP 503 `server busy`.

### Performance

Measured on an Apple M1 (16 GB) Apple Silicon build machine inside a `linux/arm64` Docker container, not on a Raspberry Pi. `NUM_THREADS=4`, ITN on, two warm-up runs and ten timed runs per clip, clips from the model repo's `test_wavs/yue*.wav`.

| Clip | Length (s) | Mean latency (ms) | p95 latency (ms) | Mean wall/audio second | p95 wall/audio second |
|---|---:|---:|---:|---:|---:|
| `yue.wav` | 5.15 | 125.9 | 127.1 | 0.0245 | 0.0247 |
| `yue-0.wav` | 3.07 | 80.8 | 82.0 | 0.0263 | 0.0267 |
| `yue-13.wav` | 10.62 | 267.4 | 274.7 | 0.0252 | 0.0259 |
| `yue-1.wav` | 15.10 | 419.7 | 428.1 | 0.0278 | 0.0283 |
| `yue-6.wav` | 30.59 | 1361.9 | 1502.9 | 0.0445 | 0.0491 |

- **Model load:** about 0.94 seconds inside the container once the files are downloaded.
- **Memory:** the idle API container uses about 476 MiB (`docker stats`). The server process peaked at 595.8 MiB RSS during inference (`VmHWM`, 30.59 s clip across 30 HTTP requests). The benchmark process peaked at about 580 MB.
- **Raspberry Pi (estimate, not measured on a Pi):** about 0.6 GB of memory needed. A Pi 4 with 4 GB or a Pi 5 with 4 GB+ can hold it; a Pi 4 with 2 GB is probably too tight alongside Home Assistant OS and other add-ons. CPU speed is estimated at roughly 0.2–0.4 wall seconds per audio second, still faster than real time. Measure on your own Pi before relying on it.

## Troubleshooting

- **Container exits with `Unknown SERVER_MODE=...`:** use `all`, `api` or `wyoming`. The check runs before any download, so nothing is fetched.
- **`/health` returns 503 with `"status":"loading"`:** the model is still loading in the background; wait a moment and check again.
- **`/health` returns 503 with `"status":"error"`:** `model.int8.onnx` or `tokens.txt` is missing from `MODEL_DIR`, or the model failed to load. Check `docker logs sherpa-sensevoice-api` and make sure the `/app/model` volume contains both files.
- **`/health` includes a `warning` about ffmpeg:** `ffmpeg` is not on `PATH` (or `FFMPEG_BIN` is wrong). Install `ffmpeg` or use the official image; WAV uploads still work without it.
- **`503 {"error":"model not loaded"}` from `/asr` or `/v1/audio/transcriptions`:** the model has not finished loading or failed to load; see the two items above.
- **`503 {"error":"ffmpeg is not installed: ..."}`:** MP3/WebM needs `ffmpeg`; install it or convert the audio to WAV first. The official Docker image already includes it.
- **`503 {"error":"server busy"}`:** another request held the engine longer than `ASR_LOCK_TIMEOUT` (default 60 seconds). Retry, send shorter audio, or raise the timeout.
- **`400` with `sample_rate must be between ...`:** send a realistic speech sample rate (8–48 kHz). This applies to raw PCM `sample_rate` and to the rate inside a WAV header.
- **`400` with `audio too long`:** the clip is longer than 120 seconds; split it into shorter clips.
- **`400` with `WAV must be ...` or `invalid WAV`:** the WAV must be uncompressed, 16-bit, mono PCM. A conversion example: `ffmpeg -i input.mp3 -ar 16000 -ac 1 -c:a pcm_s16le sample.wav`.
- **`400` with `PCM body length must be a multiple of 2 bytes`:** raw PCM is int16, two bytes per sample; trim or re-encode the audio.
- **`400` with `missing WAV file`:** send the WAV as a multipart `file=` field, as a raw body, or use `?format=pcm` for raw PCM.
- **`400` with `missing file field` on `/v1/audio/transcriptions`:** send a multipart form with `-F 'file=@sample.webm'`; a raw body is not accepted on the OpenAI endpoint.
- **`400` with `ffmpeg failed to decode audio`:** the MP3/WebM file is corrupt or not audio; re-export it or convert to WAV.
- **`400` with `empty PCM body` for an M4A or MP4 upload:** the upload is streamed into `ffmpeg` through a pipe, and MP4/M4A files often need seeking to read their index. Re-export with `-movflags +faststart`, or convert to WAV, MP3 or WebM.
- **`400` with `format must be 'wav' or 'pcm'`:** only those two `format` values exist on `/asr`.
- **`500 {"error":"inference failed"}`:** the engine threw an error; the details are in the logs and the server keeps running. Check `docker logs sherpa-sensevoice-api`.
- **Container cannot write the model into `./model`:** the container runs as uid `1000`. Run `sudo chown -R 1000:1000 ./model`, or use a named volume as in the Docker command above.
- **Health check is unhealthy after changing `API_PORT`:** the built-in check reads the container's `API_PORT` env var and probes `http://127.0.0.1:${API_PORT}/health` (default `2068`) in `all` / `api` modes. Make sure `API_PORT` matches the port uvicorn is listening on.
- **Health check is unhealthy after changing `WYOMING_PORT`:** in `SERVER_MODE=wyoming` the built-in check connects to port `10300`, which is hard-coded in the Dockerfile. Leave `WYOMING_PORT` at `10300`, or override the health check.
- **Home Assistant cannot reach the server:** use the Docker host's LAN IP and port `10300`, and make sure the container publishes `-p 10300:10300`. The default `SERVER_MODE=all` already runs Wyoming.
- **Old v0.1.1 client gets connection refused:** the HTTP port changed from `8000` to `2068` in v0.2.0; update the base URL and port mapping.
- **Model downloads again after recreating the container:** keep `/app/model` mounted on a volume.
- **Check the logs:** `docker logs -f sherpa-sensevoice-api`.
- **Check container health:** `docker inspect --format '{{.State.Health.Status}}' sherpa-sensevoice-api`.

## Building from Source

Docker is the simplest route. For a local build:

```bash
docker build -t sherpa-sensevoice-api:0.2.1 .
```

Multi-architecture build:

```bash
docker buildx build --platform linux/amd64,linux/arm64 \
  -t wereling1992/sherpa-sensevoice-api:0.2.1 --push .
```

Running without Docker needs Python 3.11, `ffmpeg` for MP3/WebM uploads, and the dependencies from `pyproject.toml`:

```bash
python3.11 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/python download_model.py --out ./model
```

Start the three-in-one server directly (HTTP on `2068`, Wyoming on `10300`; the model folder is read from `MODEL_DIR`):

```bash
MODEL_DIR=./model .venv/bin/python api_server.py --host 0.0.0.0 --port 2068 --server-mode all
```

To start only the HTTP API:

```bash
MODEL_DIR=./model SERVER_MODE=api .venv/bin/python api_server.py --host 0.0.0.0 --port 2068
```

To start only the Wyoming server directly:

```bash
.venv/bin/python wyoming_sherpa_sensevoice.py \
  --model ./model/model.int8.onnx \
  --tokens ./model/tokens.txt \
  --uri tcp://0.0.0.0:10300 --use-itn
```

When `api_server.py` is started directly, `USE_ITN=0` turns off ITN (smart number and punctuation formatting). The container entrypoint always passes `--use-itn`, so Docker runs keep it on.

## Development

This repository has no CI workflow; the checks run locally:

```bash
python3.11 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
.venv/bin/ruff check sensevoice_engine.py api_server.py wyoming_sherpa_sensevoice.py bench/bench_latency.py tests
.venv/bin/mypy sensevoice_engine.py api_server.py wyoming_sherpa_sensevoice.py
```

There are 198 tests. 178 are unit tests that need no model; 20 are integration tests: 13 start real Docker containers (skipped automatically when the local image `sherpa-sensevoice-api:0.2.1` or `./model/model.int8.onnx` is missing) and 7 start a real `api_server.py` process in `SERVER_MODE=all` (skipped when the model or `ffmpeg` is missing). `download_model.py` is kept verbatim from upstream and is excluded from lint and type checks.

Benchmark (`bench/bench_latency.py`, inside the container or a host virtual environment):

```bash
docker run --rm --entrypoint python3 \
  -v "$(pwd)/bench:/bench:ro" \
  -v "$(pwd)/model:/app/model:ro" \
  -v /path/to/wavs:/audio:ro \
  sherpa-sensevoice-api:0.2.1 \
  /bench/bench_latency.py \
  --wav /audio/yue.wav /audio/yue-6.wav \
  --repeats 10 --warmup 2 --num-threads 4 \
  --label "Apple M1 (non-Pi)"
```

The integration test uses `tests/fixtures/yue.wav` (from the model repo's `test_wavs/yue.wav`); the expected text is 「呢幾個字都表達唔到我想講嘅意思」.

## License

MIT. See [LICENSE](https://github.com/Wereling1992/sherpa-sensevoice-api/blob/main/LICENSE). The licence file keeps the upstream copyright notice: Copyright (c) 2026 Quintus Leung.

## Credits

- Upstream base: [quintusl/docker-wyoming-sherpa-sensevoice](https://github.com/quintusl/docker-wyoming-sherpa-sensevoice) (MIT)
- [Sherpa-ONNX](https://github.com/k2-fsa/sherpa-onnx) (k2-fsa)
- [SenseVoice](https://github.com/FunAudioLLM/SenseVoice) (FunAudioLLM / Alibaba Damo Academy)
- [Wyoming Protocol](https://github.com/rhasspy/wyoming) (Nabu Casa / Rhasspy)
- [OpenCC](https://github.com/BYVoid/OpenCC) (`opencc-python-reimplemented`)

This page mirrors the GitHub README: [Wereling1992/sherpa-sensevoice-api](https://github.com/Wereling1992/sherpa-sensevoice-api#readme).
