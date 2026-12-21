# sherpa-sensevoice-api

Speech-to-text server that turns audio into text on your own machine, running entirely on CPU. It hears Cantonese, Mandarin, English, Japanese and Korean. It is built on [Sherpa-ONNX](https://github.com/k2-fsa/sherpa-onnx) and [SenseVoice](https://github.com/FunAudioLLM/SenseVoice), and gives you two ways in: a simple HTTP API on port `8000` for any app, and the Wyoming protocol on port `10300` for Home Assistant.

> **Intranet use only.** The server listens on `0.0.0.0` with no login, no TLS and no rate limit. Keep it on your local network. If you need it on the internet, put it behind your own authenticating reverse proxy.

- **Data source:** model weights from [csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09) on Hugging Face (about 226 MiB), downloaded on first start into the `/app/model` folder
- **Runs as:** a standalone Docker container on CPU only, as non-root user `app`, serving the HTTP API on port `8000` by default, or the Wyoming protocol on port `10300` when `SERVER_MODE=wyoming`

Source, issues, and documentation: [github.com/Wereling1992/sherpa-sensevoice-api](https://github.com/Wereling1992/sherpa-sensevoice-api)

## Features

- **Two ways in:** the same speech engine serves `POST /asr` over HTTP on port `8000` and the original Wyoming protocol on port `10300` (set `SERVER_MODE=wyoming`).
- **Cantonese-capable model:** the SenseVoice int8 model recognises Cantonese, Mandarin, English, Japanese and Korean.
- **Traditional Chinese output:** SenseVoice tags are stripped and text is converted with OpenCC. Pick a profile with `?language=` (`yue-HK` by default), or force a script with `TRADITIONAL_CHINESE=true` / `SIMPLIFIED_CHINESE=true`.
- **Optional emotion tag:** add `?emotion=true` and the reply includes one of `HAPPY`, `SAD`, `ANGRY`, `NEUTRAL`, `FEARFUL`, `DISGUSTED`, `SURPRISED` (or `null` when the model finds none).
- **WAV or raw PCM:** send a 16-bit mono WAV file (multipart field `file=` or raw body), or raw 16-bit PCM with `?format=pcm&sample_rate=16000`. Sample rates from `8000` to `48000` Hz are accepted, and clips can be up to 120 seconds long.
- **Clear errors, no stuck engine:** malformed audio, stereo or compressed WAV, odd-sized PCM, extreme sample rates and clips over 120 seconds get HTTP 400 with a short message. A request that waits longer than `ASR_LOCK_TIMEOUT` (60 seconds by default) gets HTTP 503 `server busy` instead of hanging.
- **One job at a time:** a single engine sits behind a lock, so requests queue. `/health` keeps answering while a job runs, and returns 503 until the model has loaded.
- **Built-in health check:** `/health` reports `ok`, `loading` or `error`. Docker probes it every 30 seconds, or opens a TCP connection to port `10300` in Wyoming mode.
- **Small, non-root image:** about 107 MB compressed (linux/amd64) / 108 MB (linux/arm64). The container runs as uid `1000` (`app`).
- **Intranet only, by design:** no account, no TLS, no rate limit. Do not expose it to the public internet.

## Installation

1. Make sure Docker is installed and running.
2. Start the container:

   ```bash
   docker run -d \
     --name sherpa-sensevoice-api \
     -p 8000:8000 \
     -v sherpa-sensevoice-models:/app/model \
     --restart unless-stopped \
     wereling1992/sherpa-sensevoice-api:0.1.1
   ```

3. First start downloads the model (about 226 MiB: `model.int8.onnx` and `tokens.txt`) into the `/app/model` volume; later starts reuse it. Watch progress with `docker logs -f sherpa-sensevoice-api`.
4. Confirm it is ready: `curl http://localhost:8000/health`. It is ready when it returns HTTP 200 with `"model_loaded": true`.
5. Send audio with the examples below.
6. To stop or remove it: `docker stop sherpa-sensevoice-api && docker rm sherpa-sensevoice-api`.

The model is downloaded into the volume, not baked into the image. Keep `sherpa-sensevoice-models:/app/model` mounted, otherwise a recreated container downloads everything again.

The container runs as uid `1000` (`app`). If you prefer a host folder such as `-v "$(pwd)/model:/app/model"`, make sure that folder is writable by uid `1000`, for example `sudo chown -R 1000:1000 ./model`.

Images are published for `linux/amd64` and `linux/arm64`; tags `latest` and `0.1.1` point at the same image. The container's built-in `HEALTHCHECK` calls `/health` every 30 s with a 5 s timeout and 3 retries, after a 120 s start period. In Wyoming mode it opens a TCP connection to port `10300` instead.

### Docker Compose

`docker-compose.yml` in the repository builds the image locally and runs it:

```yaml
services:
  sherpa-sensevoice:
    build: .
    image: sherpa-sensevoice-api:0.1.1
    container_name: sherpa-sensevoice-api
    ports:
      - "8000:8000"    # HTTP API
      - "10300:10300"  # Wyoming (used when SERVER_MODE=wyoming)
    volumes:
      - ./model:/app/model
    environment:
      SERVER_MODE: api
      MODEL_REPO: csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09
      NUM_THREADS: "4"
      ASR_MAX_CONCURRENCY: "1"
    restart: unless-stopped
```

Run it with:

```bash
docker compose up -d --build
```

This builds `sherpa-sensevoice-api:0.1.1` from source, publishes both ports, and keeps the model in `./model`. `--build` rebuilds the local image from the repository.

### Tags

Images are published on Docker Hub:

| Tag | Notes |
|---|---|
| `latest` | Current release; today points at `0.1.1` |
| `0.1.1` | Current release |

Both tags point at the same image (amd64 106.6 MB / arm64 108.1 MB compressed) for `linux/amd64` and `linux/arm64`.

### Home Assistant (Wyoming Mode)

The HTTP API is the default mode. To use the original Wyoming entry point instead, start the container with `SERVER_MODE=wyoming` and publish port `10300`:

```bash
docker run -d \
  --name wyoming-sherpa-sensevoice \
  -p 10300:10300 \
  -v sherpa-sensevoice-models:/app/model \
  -e SERVER_MODE=wyoming \
  --restart unless-stopped \
  wereling1992/sherpa-sensevoice-api:0.1.1
```

Then:

1. Open Home Assistant and go to **Settings → Devices & Services**.
2. Click **Add Integration** and search for **Wyoming Protocol**.
3. Enter the LAN IP address of the Docker machine and port `10300`.
4. Go to **Settings → Voice Assistants** and pick this server as the Speech-to-Text engine.

Wyoming mode keeps the upstream behaviour: `Describe`, `Transcribe`, automatic OpenCC by language code, and the `TRADITIONAL_CHINESE` / `SIMPLIFIED_CHINESE` overrides (the same as the upstream `-tc` / `-sc` flags).

## Configuration

All settings are environment variables, so no configuration file is needed.

| Variable | Default | Description |
|---|---|---|
| `SERVER_MODE` | `api` | `api` for the HTTP API or `wyoming` for the Wyoming server. Any other value stops the container before the model is downloaded. |
| `MODEL_REPO` | `csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09` | Hugging Face repo used for the first-start download |
| `MODEL_DIR` | `/app/model` | Folder holding `model.int8.onnx` and `tokens.txt`; mount a volume here |
| `NUM_THREADS` | `4` | CPU threads for inference |
| `ASR_MAX_CONCURRENCY` | `1` | Reserved for future tuning. v0.1.1 runs every request one at a time on a single engine lock; a value above `1` logs a warning and still runs one at a time. |
| `ASR_LOCK_TIMEOUT` | `60` | Seconds a request waits for the engine before returning HTTP 503 `server busy`. An invalid or non-positive value falls back to `60` with a warning. |
| `API_HOST` | `0.0.0.0` | Listen address for the HTTP API (intranet only) |
| `API_PORT` | `8000` | Listen port for the HTTP API |
| `TRADITIONAL_CHINESE` | (not set) | `true` or `1` forces Traditional Chinese output in API and Wyoming modes |
| `SIMPLIFIED_CHINESE` | (not set) | `true` or `1` forces Simplified Chinese output in API and Wyoming modes. If both are set, Traditional wins. |

## API

The interactive docs are at `http://<host>:8000/docs`, and the OpenAPI schema is at `/openapi.json`. There is no authentication.

### `GET /health`

```bash
curl -s http://localhost:8000/health
```

Model loaded (HTTP 200):

```json
{"status":"ok","model_loaded":true,"mode":"api","version":"0.1.1"}
```

Still loading, or loading failed (HTTP 503):

```json
{"status":"loading","model_loaded":false,"mode":"api","version":"0.1.1"}
```

When loading failed, `status` is `"error"` and the HTTP code is still 503.

### `POST /asr`

Send one audio clip and get back JSON with the text. Query parameters:

| Parameter | Default | Description |
|---|---|---|
| `format` | `wav` | `wav` (multipart field `file=` or raw WAV body) or `pcm` (raw body) |
| `sample_rate` | `16000` | Sample rate for raw PCM, `8000`–`48000` Hz. WAV files use the rate in their header and share the same range. |
| `language` | `yue-HK` | OpenCC profile used for Traditional Chinese conversion. See [Audio and Recognition](#audio-and-recognition). Other values, such as `en`, skip conversion. |
| `emotion` | `false` | `true` adds an `emotion` field to the reply |

Response fields:

| Field | Description |
|---|---|
| `text` | Recognised text with SenseVoice tags removed and OpenCC conversion applied |
| `language` | Language the model heard: `yue`, `zh`, `en`, `ja` or `ko`, or `und` when no tag is found. This is separate from the `language` query setting. |
| `emotion` | Only with `emotion=true`: one of `HAPPY`, `SAD`, `ANGRY`, `NEUTRAL`, `FEARFUL`, `DISGUSTED`, `SURPRISED`, or `null` |

### Example Requests

WAV file with the multipart `file=` field:

```bash
curl -s -X POST 'http://localhost:8000/asr' \
  -F 'file=@sample.wav'
```

```json
{"text":"呢幾個字都表達唔到我想講嘅意思","language":"yue"}
```

With the emotion tag:

```bash
curl -s -X POST 'http://localhost:8000/asr?emotion=true' \
  -F 'file=@sample.wav'
```

```json
{"text":"呢幾個字都表達唔到我想講嘅意思","language":"yue","emotion":"NEUTRAL"}
```

Raw 16-bit PCM with `?format=pcm`:

```bash
curl -s -X POST 'http://localhost:8000/asr?format=pcm&sample_rate=16000&emotion=true' \
  -H 'Content-Type: application/octet-stream' \
  --data-binary @audio.pcm
```

A raw WAV body also works without a form, for example `curl --data-binary @sample.wav` with no form content type. For raw PCM, both `application/octet-stream` and curl's default `application/x-www-form-urlencoded` content type work.

### Error Responses

Errors come back as JSON in the form `{"error":"..."}`.

| HTTP | When | Response |
|---|---|---|
| 400 | Invalid or missing audio, bad WAV, unknown `format`, `sample_rate` outside `8000`–`48000`, audio over 120 seconds, odd-sized PCM body | `{"error":"..."}` |
| 503 | Model still loading or failed to load | `{"error":"model not loaded"}` |
| 503 | The engine stays busy longer than `ASR_LOCK_TIMEOUT` | `{"error":"server busy"}` |
| 500 | The engine raised an error during inference; the error is logged and the server keeps running | `{"error":"inference failed"}` |

## Audio and Recognition

- **WAV:** uncompressed 16-bit PCM, mono. Sample rate `8000`–`48000` Hz, read from the file header. A non-16 kHz WAV is passed to the engine at its own rate, the same way the upstream Wyoming server does it.
- **Raw PCM:** signed 16-bit little-endian, mono. The byte length must be a multiple of 2. `sample_rate` defaults to `16000` and must be `8000`–`48000` Hz.
- **Length limit:** 120 seconds for both WAV and raw PCM (checked against the sample rate). Longer clips return HTTP 400 `audio too long: ...`.
- **Whole clips only:** one request transcribes one clip. There are no partial results and no streaming transcription.
- **Tag stripping and OpenCC:** every `<|...|>` tag is removed before conversion. Conversion depends on the `language` query setting (API) or the language sent by the client (Wyoming):

  | `language` setting | OpenCC profile |
  |---|---|
  | `yue-HK` (default), `yue`, `zh-HK` | `s2hk` (Hong Kong Traditional) |
  | `zh-TW` | `s2twp` (Taiwan Traditional with phrase conversion) |
  | `zh-Hant`, `yue-Hant` | `s2t` (generic Traditional) |
  | anything else, such as `en` | none, no conversion |

- **Script overrides:** `TRADITIONAL_CHINESE=true` (or `1`) forces Traditional Chinese: it uses the profile for the language when there is one, otherwise `s2t`. `SIMPLIFIED_CHINESE=true` (or `1`) converts to Simplified with `t2s`. If both are set, Traditional wins.
- **Emotion:** only returned when `emotion=true`. The seven tags are `HAPPY`, `SAD`, `ANGRY`, `NEUTRAL`, `FEARFUL`, `DISGUSTED`, `SURPRISED`; if none is found the value is `null`.
- **One request at a time:** the engine is shared and protected by a lock. A long clip makes later requests wait; if the wait passes `ASR_LOCK_TIMEOUT`, the waiting request gets HTTP 503 `server busy`.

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

- **Container exits with `Unknown SERVER_MODE=...`:** use `api` or `wyoming`. The check runs before any download, so nothing is fetched.
- **`/health` returns 503 with `"status":"loading"`:** the model is still loading in the background; wait a moment and check again.
- **`/health` returns 503 with `"status":"error"`:** `model.int8.onnx` or `tokens.txt` is missing from `MODEL_DIR`, or the model failed to load. Check `docker logs sherpa-sensevoice-api` and make sure the `/app/model` volume contains both files.
- **`503 {"error":"model not loaded"}` from `/asr`:** the model has not finished loading or failed to load; see the two items above.
- **`503 {"error":"server busy"}`:** another request held the engine longer than `ASR_LOCK_TIMEOUT` (default 60 seconds). Retry, send shorter audio, or raise the timeout.
- **`400` with `sample_rate must be between 8000 and 48000`:** send a realistic speech sample rate. This applies to raw PCM `sample_rate` and to the rate inside a WAV header.
- **`400` with `audio too long`:** the clip is longer than 120 seconds; split it into shorter clips.
- **`400` with `WAV must be ...` or `invalid WAV`:** the WAV must be uncompressed, 16-bit, mono PCM. A conversion example: `ffmpeg -i input.mp3 -ar 16000 -ac 1 -c:a pcm_s16le sample.wav`.
- **`400` with `PCM body length must be a multiple of 2 bytes`:** raw PCM is int16, two bytes per sample; trim or re-encode the audio.
- **`400` with `missing WAV file`:** send the WAV as a multipart `file=` field, as a raw body, or use `?format=pcm` for raw PCM.
- **`400` with `format must be 'wav' or 'pcm'`:** only those two `format` values exist.
- **`500 {"error":"inference failed"}`:** the engine threw an error; the details are in the logs and the server keeps running. Check `docker logs sherpa-sensevoice-api`.
- **Container cannot write the model into `./model`:** the container runs as uid `1000`. Run `sudo chown -R 1000:1000 ./model`, or use a named volume as in the Docker command above.
- **Health check is unhealthy after changing `API_PORT`:** the built-in check always probes `127.0.0.1:8000` in API mode; keep port `8000` inside the container or override the health check.
- **Home Assistant cannot reach the server:** use the Docker host's LAN IP and port `10300`, and make sure the container was started with `SERVER_MODE=wyoming` and `-p 10300:10300`.
- **Model downloads again after recreating the container:** keep `/app/model` mounted on a volume.
- **Check the logs:** `docker logs -f sherpa-sensevoice-api`.
- **Check container health:** `docker inspect --format '{{.State.Health.Status}}' sherpa-sensevoice-api`.

## Building from Source

Docker is the simplest route. For a local build:

```bash
docker build -t sherpa-sensevoice-api:0.1.1 .
```

Multi-architecture build:

```bash
docker buildx build --platform linux/amd64,linux/arm64 \
  -t wereling1992/sherpa-sensevoice-api:0.1.1 --push .
```

Running without Docker needs Python 3.11 and the dependencies from `pyproject.toml`:

```bash
python3.11 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/python download_model.py --out ./model
```

Start the HTTP API directly (the model folder is read from `MODEL_DIR`):

```bash
MODEL_DIR=./model .venv/bin/python api_server.py --host 0.0.0.0 --port 8000
```

To start the Wyoming server directly:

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

There are 140 tests. 133 are unit tests that need no model; 7 are Docker integration tests that start real containers and are skipped automatically when the local image `sherpa-sensevoice-api:0.1.1` or `./model/model.int8.onnx` is missing. `download_model.py` is kept verbatim from upstream and is excluded from lint and type checks.

Benchmark (`bench/bench_latency.py`, inside the container or a host virtual environment):

```bash
docker run --rm --entrypoint python3 \
  -v "$(pwd)/bench:/bench:ro" \
  -v "$(pwd)/model:/app/model:ro" \
  -v /path/to/wavs:/audio:ro \
  sherpa-sensevoice-api:0.1.1 \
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
