# sherpa-sensevoice-api

將錄音轉成文字嘅語音辨識（STT）伺服器，完全喺你自己部機、只用 CPU 運行。聽得明粵語、國語、英文、日文同韓文。建基於 [Sherpa-ONNX](https://github.com/k2-fsa/sherpa-onnx) 同 [SenseVoice](https://github.com/FunAudioLLM/SenseVoice)，**同一個 process 同時提供三個入口**：

- **OpenAI-compatible HTTP API**（port `2068`）：`POST /v1/audio/transcriptions`，畀 Open WebUI、OpenAI client 同任何 app 用
- **簡單 HTTP API**（port `2068`）：`POST /asr`（保留畀舊 client）同 `GET /health`
- **Wyoming protocol**（port `10300`）：畀 Home Assistant 用

> **只限內網使用。** 伺服器監聽 `0.0.0.0`，冇登入、冇 TLS、冇 rate limit。請保持喺你嘅區網入面。如果真係要出公網，請自己放喺有認證嘅 reverse proxy 後面。

[![Docker Pulls](https://img.shields.io/docker/pulls/wereling1992/sherpa-sensevoice-api)](https://hub.docker.com/r/wereling1992/sherpa-sensevoice-api)
[![License](https://img.shields.io/github/license/Wereling1992/sherpa-sensevoice-api.svg)](LICENSE)

- **資料來源：** 模型權重嚟自 Hugging Face 嘅 [csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09)（約 226 MiB），第一次啟動下載到 `/app/model`
- **運行方式：** 獨立 Docker container，只用 CPU，以非 root 用戶 `app` 運行；預設 `SERVER_MODE=all`，port `2068` 提供 HTTP、port `10300` 同時提供 Wyoming

英文文件見 [README.md](README.md)。

## 功能

- **三個入口、一個 process：** port `2068` 嘅 `/asr` 同 `/v1/audio/transcriptions`，加埋 port `10300` 嘅 Wyoming，共用同一個 SenseVoice engine 同 lock。
- **OpenAI-compatible 轉錄：** 用 multipart `file=` 上傳 `wav`、`mp3` 或 `webm`；`model` 傳任何值都會被忽略；`language` 揀 OpenCC profile，`response_format` 支援 `json` 或 `text`。
- **粵語模型：** SenseVoice int8 模型聽得明粵語、國語、英文、日文同韓文。
- **繁體中文輸出：** 會剝走 SenseVoice 標籤再用 OpenCC 轉換。`language` 揀 profile（預設 `yue-HK`），`TRADITIONAL_CHINESE`／`SIMPLIFIED_CHINESE` 可強制字體。
- **可選情緒標籤：** `/asr?emotion=true` 會加 `HAPPY`、`SAD`、`ANGRY`、`NEUTRAL`、`FEARFUL`、`DISGUSTED`、`SURPRISED`，搵唔到就 `null`。OpenAI endpoint 永遠唔回 emotion。
- **清晰錯誤、唔會卡死引擎：** 壞音訊、單數位元組或過長音訊回 HTTP 400；等超過 `ASR_LOCK_TIMEOUT`（60 秒）回 503 `server busy`；推理期間 `/health` 照樣應答。

## 安裝

### Docker（推薦）

```bash
docker run -d \
  --name sherpa-sensevoice-api \
  -p 2068:2068 \
  -p 10300:10300 \
  -v sherpa-sensevoice-models:/app/model \
  --restart unless-stopped \
  wereling1992/sherpa-sensevoice-api:0.2.1
```

第一次啟動會下載模型（約 226 MiB：`model.int8.onnx` 同 `tokens.txt`）到 `/app/model` volume，之後啟動直接重用；用 `docker logs -f sherpa-sensevoice-api` 睇進度。`curl http://localhost:2068/health` 回 HTTP 200、`"model_loaded": true` 同 `"mode": "all"` 就代表 ready。

模型放喺 volume，唔係 bake 入 image，所以要繼續掛住 `/app/model`，否則重建 container 會再下載。Container 以 uid `1000`（`app`）運行；用 host folder 例如 `-v "$(pwd)/model:/app/model"` 就要確保 uid 有寫入權（`sudo chown -R 1000:1000 ./model`）。

Image 有 `linux/amd64` 同 `linux/arm64`，`latest` 同 `0.2.1` 指住同一個 image。內置 `HEALTHCHECK` 每 30 秒探測 `/health`（timeout 5 秒、重試 3 次、啟動寬限 120 秒），`SERVER_MODE=wyoming` 就改為開 TCP 連 `10300`。Image 基於 `python:3.11-slim-bookworm` 加 `ffmpeg`。

### Docker Compose

repo 內嘅 `docker-compose.yml` 會本機建 image、開兩個 port，模型放喺 `./model`：

```bash
docker compose up -d --build
```

想改 `NUM_THREADS`、`MODEL_REPO` 或其他設定，改嗰個檔嘅 `environment` 一節。

### Home Assistant（Wyoming）

Wyoming 喺預設 `all` mode 已經開，所以照上面公佈 port `10300`，然後：

1. 喺 Home Assistant 開 **設定 → 裝置與服務 → 新增整合**，搜尋 **Wyoming Protocol**。
2. 輸入 Docker 主機嘅區網 IP 同 port `10300`。
3. 喺 **設定 → 語音助理** 揀呢個伺服器做 Speech-to-Text 引擎。

想淨係開 Wyoming、唔要 HTTP API，加 `-e SERVER_MODE=wyoming` 並只公佈 port `10300`。佢保留上游 `Describe`／`Transcribe` 行為、按語言代碼自動 OpenCC，以及 `TRADITIONAL_CHINESE`／`SIMPLIFIED_CHINESE` 覆寫（即上游 `-tc`／`-sc` flag）。

### Open WebUI

將 Open WebUI 嘅 Speech-to-Text 設定指向呢個伺服器：

- **STT Engine：** OpenAI（視乎版本可能叫 "OpenAI API"）
- **STT Base URL：** `http://<host>:2068/v1`
- **API Key：** 任何非空 placeholder，例如 `not-needed`（唔會檢查）
- **STT Model：** 任何值，例如 `whisper-1`（會被忽略，永遠用 SenseVoice）
- **Language：** 可選；粵語用 `yue-HK`，或者 `zh-TW`、`zh-HK`、`yue`、`en`

瀏覽器錄音通常係 WebM，container 內嘅 `ffmpeg` 會解。由 Docker 主機測試接駁：

```bash
curl -s -X POST 'http://localhost:2068/v1/audio/transcriptions' \
  -F 'file=@sample.webm' \
  -F 'model=whisper-1'
```

```json
{"text":"呢幾個字都表達唔到我想講嘅意思"}
```

## 設定

所有設定都係環境變數，唔需要設定檔。

| 變數 | 預設 | 說明 |
|---|---|---|
| `SERVER_MODE` | `all` | `all` 同一 process 開 HTTP API + Wyoming（預設）；`api` 只開 port `2068` HTTP API；`wyoming` 只開 port `10300` Wyoming。其他值會喺下載模型之前令 container 停止。 |
| `MODEL_REPO` | `csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09` | 第一次啟動下載用嘅 Hugging Face repo |
| `MODEL_DIR` | `/app/model` | 放 `model.int8.onnx` 同 `tokens.txt` 嘅資料夾；請掛 volume |
| `NUM_THREADS` | `4` | 推理用嘅 CPU 執行緒數 |
| `ASR_MAX_CONCURRENCY` | `1` | 留畀日後調整。呢個版本 HTTP 同 Wyoming 共用單一 engine lock，逐個請求處理；設大過 `1` 只會寫 warning，實際仍然一次一個。 |
| `ASR_LOCK_TIMEOUT` | `60` | 請求等 engine 嘅秒數，等唔到就回 HTTP 503 `server busy`。無效或非正值會 fallback 去 `60` 並寫 warning。 |
| `USE_ITN` | `1` | `0`、`false` 或 `no` 關閉 ITN（數字同標點格式）。由 `api_server.py` 啟動時讀取；container entrypoint 一定傳 `--use-itn`，所以 Docker 運行時保持開啟。 |
| `API_HOST` | `0.0.0.0` | HTTP API 監聽地址（只限內網） |
| `API_PORT` | `2068` | HTTP API 監聽 port |
| `WYOMING_PORT` | `10300` | `all`／`wyoming` mode 嘅 Wyoming 監聽 port |
| `WYOMING_URI` | `tcp://0.0.0.0:10300` | 直接行 `api_server.py` 並用 `SERVER_MODE=all` 時嘅完整 Wyoming bind URI |
| `FFMPEG_BIN` | `ffmpeg` | MP3／WebM 解碼用嘅 ffmpeg 執行檔路徑或名稱 |
| `TRADITIONAL_CHINESE` | （未設） | `true` 或 `1` 強制 HTTP 同 Wyoming 輸出繁體中文 |
| `SIMPLIFIED_CHINESE` | （未設） | `true` 或 `1` 強制 HTTP 同 Wyoming 輸出簡體中文。兩個都設就繁體優先。 |

## API

互動文件喺 `http://<host>:2068/docs`，OpenAPI schema 喺 `/openapi.json`。冇認證。

### `GET /health`

```bash
curl -s http://localhost:2068/health
```

```json
{"status":"ok","model_loaded":true,"mode":"all","version":"0.2.1"}
```

模型載入途中或者載入失敗，會回 HTTP 503，`"status"` 係 `"loading"` 或 `"error"`。`mode` 會反映目前 mode。冇 `ffmpeg` 時會多個 `warning` 欄位，講明 MP3／WebM 上傳唔可以用，但 WAV 照常。

### `POST /v1/audio/transcriptions`（OpenAI-compatible）

用 multipart form 上傳一個音訊檔，回 JSON 包括辨識文字。呢個 endpoint 兼容 OpenAI STT client 同 Open WebUI。

| Form 欄位 | 必須 | 預設 | 說明 |
|---|---|---|---|
| `file` | 是 | — | 音訊上傳：`wav`、`mp3` 或 `webm`。WAV 用 Python 解；MP3／WebM 用 `ffmpeg` 解成 16 kHz mono PCM。 |
| `model` | 否 | — | 為咗兼容 client 而收，但完全忽略；伺服器永遠用單一 SenseVoice engine。傳任何值都接受。 |
| `language` | 否 | `yue-HK` | OpenCC 繁化 profile，對照表同 `/asr` 一樣；其他值例如 `en` 就唔轉換。呢個唔係強制模型語言。 |
| `response_format` | 否 | `json` | `json` 回 `{"text":"..."}`；`text` 回純文字 body。其他值回 HTTP 400。 |

呢個 endpoint 只回 `text`，永遠唔回 `language` 或 `emotion`（要就用 `/asr?emotion=true`）。

WAV 上傳：

```bash
curl -s -X POST 'http://localhost:2068/v1/audio/transcriptions' \
  -F 'file=@sample.wav' \
  -F 'model=whisper-1'
```

```json
{"text":"呢幾個字都表達唔到我想講嘅意思"}
```

OpenAI Python client：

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

錯誤同 `/asr` 一樣係 `{"error":"..."}` 格式：

| HTTP | 情況 | 回應 |
|---|---|---|
| 400 | 冇 `file`、唔係 multipart、`response_format` 不支援、WAV 壞、MP3／WebM 解唔到、音訊超過 120 秒 | `{"error":"..."}` |
| 503 | 模型仍然載入中或者載入失敗 | `{"error":"model not loaded"}` |
| 503 | 冇裝 `ffmpeg` 而上傳 MP3／WebM | `{"error":"ffmpeg is not installed: ..."}` |
| 503 | Engine 忙到超過 `ASR_LOCK_TIMEOUT` | `{"error":"server busy"}` |
| 500 | 推理時 engine 出錯；錯誤寫入 log，伺服器繼續運行 | `{"error":"inference failed"}` |

### `POST /asr`

送一個音頻 clip，回 JSON 包括文字、語言，可選情緒。Query 參數：

| 參數 | 預設 | 說明 |
|---|---|---|
| `format` | `wav` | `wav`（multipart `file=` 或 raw WAV body）或 `pcm`（raw body） |
| `sample_rate` | `16000` | 原始 PCM 嘅取樣率，8–48 kHz。WAV 用 header 入面嘅取樣率，範圍一樣。 |
| `language` | `yue-HK` | OpenCC 繁化 profile。見[音訊與辨識](#音訊與辨識)。其他值例如 `en` 就唔轉換。 |
| `emotion` | `false` | `true` 會喺回覆加 `emotion` 欄位 |

回應欄位：

| 欄位 | 說明 |
|---|---|
| `text` | 剝走 SenseVoice 標籤、經 OpenCC 轉換後嘅文字 |
| `language` | 模型聽到嘅語言：`yue`、`zh`、`en`、`ja` 或 `ko`，冇標籤就 `und`。同 query 嘅 `language` 係兩件事。 |
| `emotion` | 只在 `emotion=true` 時出現：`HAPPY`、`SAD`、`ANGRY`、`NEUTRAL`、`FEARFUL`、`DISGUSTED`、`SURPRISED` 或 `null` |

### 請求範例（`/asr`）

用 multipart `file=` 欄位送 WAV；要情緒就加 `?emotion=true`：

```bash
curl -s -X POST 'http://localhost:2068/asr' \
  -F 'file=@sample.wav'
```

```json
{"text":"呢幾個字都表達唔到我想講嘅意思","language":"yue"}
```

原始 16-bit PCM 用 `?format=pcm`：

```bash
curl -s -X POST 'http://localhost:2068/asr?format=pcm&sample_rate=16000' \
  -H 'Content-Type: application/octet-stream' \
  --data-binary @audio.pcm
```

Raw WAV body 一樣可以，只要唔係用 form 送，例如 `curl -H 'Content-Type: application/octet-stream' --data-binary @sample.wav`。curl 預設送 `application/x-www-form-urlencoded`，server 會當 form 解析，結果回 `400 missing WAV file`。原始 PCM 直接讀 body，任何 content type 都得。

### 錯誤回應（`/asr`）

錯誤以 `{"error":"..."}` JSON 回。

| HTTP | 情況 | 回應 |
|---|---|---|
| 400 | 音訊無效或缺少、WAV 壞、`format` 不認識、`sample_rate` 超出 8–48 kHz、音訊超過 120 秒、PCM 位元組數係單數 | `{"error":"..."}` |
| 503 | 模型仍然載入中或者載入失敗 | `{"error":"model not loaded"}` |
| 503 | Engine 忙到超過 `ASR_LOCK_TIMEOUT` | `{"error":"server busy"}` |
| 500 | 推理時 engine 出錯；錯誤寫入 log，伺服器繼續運行 | `{"error":"inference failed"}` |

## 音訊與辨識

- **格式：** WAV 係 8–48 kHz 嘅未壓縮 16-bit 單聲道 PCM，由 header 讀取，並以原本取樣率送去引擎。原始 PCM（`/asr?format=pcm`）係有號 16-bit little-endian 單聲道，位元組長度要係雙數，`sample_rate` 8–48 kHz。MP3／WebM 上傳（`/v1/audio/transcriptions`）由 `ffmpeg` 解成 16 kHz 單聲道；container 已包括，由原始碼安裝就要自己裝。
- **長度限制：** WAV、原始 PCM 同 ffmpeg 解碼音訊一律 120 秒；更長會回 HTTP 400 `audio too long: ...`。
- **只有完整 clip：** 一個請求轉錄一個 clip，冇 partial results，冇串流。
- **剝標籤同 OpenCC：** 所有 `<|...|>` 標籤會喺轉換前剝走。用咩轉換取決於 `/asr` 或 `/v1/audio/transcriptions` 收到嘅 `language` 設定，或者 Wyoming client 送出嘅語言：

  | `language` 設定 | OpenCC profile |
  |---|---|
  | `yue-HK`（預設）、`yue`、`zh-HK` | `s2hk`（香港繁體） |
  | `zh-TW` | `s2twp`（台灣繁體加詞彙轉換） |
  | `zh-Hant`、`yue-Hant` | `s2t`（通用繁體） |
  | 其他，例如 `en` | 冇，唔轉換 |

  注意 `zh` 唔係轉換 profile：佢會跳過轉換，而模型本身輸出簡體，所以 `zh` 會回簡體字。要繁體就用 `zh-HK`、`yue-HK` 或 `zh-TW`。

- **字體覆寫：** `TRADITIONAL_CHINESE=true`（或 `1`）強制繁體，有對應語言 profile 就用，否則用 `s2t`。`SIMPLIFIED_CHINESE=true`（或 `1`）用 `t2s` 轉簡體。兩個都設就繁體優先。
- **情緒：** 只有 `/asr?emotion=true` 會回；七個標籤見上面，搵唔到就 `null`。OpenAI-compatible endpoint 永遠唔回 emotion。
- **一次一個請求：** engine 由 HTTP 同 Wyoming 共用，並由一把 lock 保護，所以長 clip 會令之後嘅請求排隊；等超過 `ASR_LOCK_TIMEOUT` 就回 HTTP 503 `server busy`。

### 效能

喺 Apple M1（16 GB）Apple Silicon build 機、`linux/arm64` Docker container 內量度，唔係 Raspberry Pi。`NUM_THREADS=4`、開 ITN、每個 clip 兩次 warm-up 加十次計時，clip 嚟自模型 repo 嘅 `test_wavs/yue*.wav`。

| Clip | 長度（秒） | 平均延遲（ms） | p95 延遲（ms） | 平均 wall/音訊秒 | p95 wall/音訊秒 |
|---|---:|---:|---:|---:|---:|
| `yue.wav` | 5.15 | 125.9 | 127.1 | 0.0245 | 0.0247 |
| `yue-0.wav` | 3.07 | 80.8 | 82.0 | 0.0263 | 0.0267 |
| `yue-13.wav` | 10.62 | 267.4 | 274.7 | 0.0252 | 0.0259 |
| `yue-1.wav` | 15.10 | 419.7 | 428.1 | 0.0278 | 0.0283 |
| `yue-6.wav` | 30.59 | 1361.9 | 1502.9 | 0.0445 | 0.0491 |

- **模型載入：** 檔案下載好之後，container 內約 0.94 秒。
- **記憶體：** 閒置 API container 約 476 MiB（`docker stats`）。推理時 server process 峰值 595.8 MiB RSS（`VmHWM`，30.59 秒 clip、30 個 HTTP 請求）。Benchmark process 峰值約 580 MB。
- **Raspberry Pi（估算，非實機量度）：** 約需 0.6 GB 記憶體。Pi 4 4 GB 或 Pi 5 4 GB+ 可以；Pi 4 2 GB 同 Home Assistant OS 加其他 add-on 一齊行就可能太緊。CPU 速度估算約每音訊秒 0.2–0.4 wall second，仍然快過實時。自己部 Pi 記得實測。

## 故障排除

- **Container 以 `Unknown SERVER_MODE=...` 退出：** 用 `all`、`api` 或 `wyoming`。檢查喺任何下載之前執行，所以唔會 fetch 任何嘢。
- **`/health` 回 503 兼 `"status":"loading"`：** 模型仲喺背景載入，等一陣再檢查。
- **`/health` 回 503 兼 `"status":"error"`：** `MODEL_DIR` 冇 `model.int8.onnx` 或 `tokens.txt`，或者模型載入失敗。睇 `docker logs sherpa-sensevoice-api`，並確認 `/app/model` volume 有齊兩個檔。
- **`/health` 有 `warning` 講 ffmpeg：** `ffmpeg` 唔喺 `PATH`（或者 `FFMPEG_BIN` 錯）。裝返或者用官方 image；冇佢 WAV 上傳照樣得。
- **`503 {"error":"server busy"}`：** 另一個請求霸住 engine 超過 `ASR_LOCK_TIMEOUT`（預設 60 秒）。重試、送短啲音訊，或者調高 timeout。
- **`400` 兼 `empty PCM body`（上傳 M4A／MP4）：** 上傳資料係經 pipe 串流畀 `ffmpeg`，而 MP4／M4A 成日要 seek 先讀到 index。用 `-movflags +faststart` 重新匯出，或者轉做 WAV、MP3、WebM。
- **Container 寫唔到模型入 `./model`：** container 以 uid `1000` 運行。行 `sudo chown -R 1000:1000 ./model`，或者好似上面咁用 named volume。
- **改咗 `API_PORT` 之後健康檢查變 unhealthy：** 內置檢查會讀 container 嘅 `API_PORT` 環境變數，探測 `http://127.0.0.1:${API_PORT}/health`（預設 `2068`）。確保 `API_PORT` 同 uvicorn 監聽嘅 port 一致。
- **改咗 `WYOMING_PORT` 之後健康檢查變 unhealthy：** `SERVER_MODE=wyoming` 時，內置檢查寫死連 port `10300`（喺 Dockerfile 寫死）。將 `WYOMING_PORT` 保持 `10300`，或者自己覆寫 health check。
- **Home Assistant 連唔到伺服器：** 用 Docker 主機嘅區網 IP 同 port `10300`，確認有 `-p 10300:10300`。預設 `SERVER_MODE=all` 已經開咗 Wyoming。
- **舊 v0.1.1 client connection refused：** v0.2.0 起 HTTP port 由 `8000` 改為 `2068`；更新 base URL 同 port mapping。
- **重建 container 之後模型再下載：** 將 `/app/model` 掛喺 volume。
- **睇 log 同健康狀態：** `docker logs -f sherpa-sensevoice-api` 同 `docker inspect --format '{{.State.Health.Status}}' sherpa-sensevoice-api`。

## 由原始碼建置

用 Docker 最簡單：

```bash
docker build -t sherpa-sensevoice-api:0.2.1 .
```

唔用 Docker 就需要 Python 3.11、MP3／WebM 上傳用嘅 `ffmpeg`，同 `pyproject.toml` 嘅依賴：

```bash
python3.11 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/python download_model.py --out ./model
```

直接啟動三合一伺服器（HTTP `2068`、Wyoming `10300`；模型資料夾由 `MODEL_DIR` 讀）：

```bash
MODEL_DIR=./model .venv/bin/python api_server.py --host 0.0.0.0 --port 2068 --server-mode all
```

要 `SERVER_MODE=api` 或者獨立 Wyoming process，照 `run.sh` 傳同樣 flag。直接跑 `api_server.py` 時，`USE_ITN=0` 會關閉 ITN（數字同標點格式）；container entrypoint 一定傳 `--use-itn`。

## 開發

冇 CI workflow，喺本機跑檢查：

```bash
.venv/bin/pytest
.venv/bin/ruff check .
.venv/bin/mypy sensevoice_engine.py api_server.py wyoming_sherpa_sensevoice.py
```

總共有 198 個測試。178 個係唔使模型嘅單元測試；20 個係整合測試：13 個會起真 Docker container（本機冇 image `sherpa-sensevoice-api:0.2.1` 或者 `./model/model.int8.onnx` 就略過），7 個會以 `SERVER_MODE=all` 起真 `api_server.py` process（冇模型或 `ffmpeg` 就略過）。`download_model.py` 由上游原封保留，唔納入 lint 同型別檢查。

Benchmark 用 `bench/bench_latency.py`，喺 container 或 host virtual environment 內跑；`--help` 有選項。

整合測試用 `tests/fixtures/yue.wav`（嚟自模型 repo 嘅 `test_wavs/yue.wav`）；預期文字係「呢幾個字都表達唔到我想講嘅意思」。

## 授權

MIT。見 [LICENSE](LICENSE)。授權檔保留上游版權聲明：Copyright (c) 2026 Quintus Leung。

## 鳴謝

- 上游基礎：[quintusl/docker-wyoming-sherpa-sensevoice](https://github.com/quintusl/docker-wyoming-sherpa-sensevoice)（MIT）
- [Sherpa-ONNX](https://github.com/k2-fsa/sherpa-onnx)（k2-fsa）
- [SenseVoice](https://github.com/FunAudioLLM/SenseVoice)（FunAudioLLM / Alibaba Damo Academy）
- [Wyoming Protocol](https://github.com/rhasspy/wyoming)（Nabu Casa / Rhasspy）
- [OpenCC](https://github.com/BYVoid/OpenCC)（`opencc-python-reimplemented`）
