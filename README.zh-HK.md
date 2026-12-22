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

## 0.2.1 有咩新嘢

- **Image 瘦身：** apt 套件改用 `--no-install-recommends` 安裝，縮細 image 而功能不變。

## 0.2.0 有咩新嘢

- **三合一入口：** `SERVER_MODE=all` 成為預設。同一個 process 喺同一 event loop 開 FastAPI（port `2068`）同 Wyoming server（port `10300`），共用同一個 SenseVoice engine 同 lock。`SERVER_MODE=api` 同 `SERVER_MODE=wyoming` 保留做隔離測試／後備。
- **新 OpenAI-compatible endpoint：** `POST /v1/audio/transcriptions` 收 WAV、MP3、WebM，回 `{"text": "..."}`（`response_format=text` 就回純文字）。
- **新 port `2068`：** HTTP API 由 port `8000` 改為 `2068`。**對 v0.1.1 嘅 HTTP client 係 breaking change**，記得改 URL 同 port mapping。Wyoming port `10300` 不變，Home Assistant 唔使改。
- **ffmpeg 依賴：** container 而家裝埋 `ffmpeg`，用嚟將 MP3／WebM 解碼成 16 kHz mono PCM。冇 ffmpeg 都仍然可以用 WAV。
- **Wyoming crash 自動重啟：** `all` mode 下 Wyoming task 掛咗會寫 log 並自動重啟，唔會連累 HTTP API。
- **ffmpeg 缺失提示：** 冇 `ffmpeg` 時 `/health` 會加 `warning` 欄位，啟動 log 亦會提示；WAV 上傳照常運作。

## 功能

- **三個入口、一個 process：** port `2068` 嘅 `POST /asr` 同 `POST /v1/audio/transcriptions`，加埋 port `10300` 原本嘅 Wyoming protocol。
- **OpenAI-compatible 轉錄：** 用 multipart `file=` 上傳 `wav`、`mp3` 或 `webm`；`model` 傳任何值都會被忽略；`language` 揀 OpenCC profile；`response_format` 支援 `json` 或 `text`。
- **粵語模型：** SenseVoice int8 模型聽得明粵語、國語、英文、日文同韓文。
- **繁體中文輸出：** 會剝走 SenseVoice 標籤再用 OpenCC 轉換。用 `language` 揀 profile（預設 `yue-HK`），或者用 `TRADITIONAL_CHINESE=true`／`SIMPLIFIED_CHINESE=true` 強制字體。
- **可選情緒標籤：** 只限 `/asr?emotion=true`，回覆會多個 `emotion` 欄位：`HAPPY`、`SAD`、`ANGRY`、`NEUTRAL`、`FEARFUL`、`DISGUSTED`、`SURPRISED`（搵唔到就 `null`）。OpenAI endpoint 唔會回 emotion。
- **WAV、原始 PCM、MP3、WebM：** `/asr` 收 WAV 或原始 PCM；`/v1/audio/transcriptions` 收 WAV、MP3 或 WebM。取樣率接受 8 至 48 kHz，音訊最長 120 秒。
- **清晰錯誤、唔會卡死引擎：** 壞音訊、立體聲或壓縮 WAV、單數位元組 PCM、極端取樣率、超過 120 秒嘅音訊都會回 HTTP 400 加簡短訊息。等 engine 超過 `ASR_LOCK_TIMEOUT`（預設 60 秒）嘅請求會回 HTTP 503 `server busy`，唔會無限等。
- **一次處理一個：** 單一 engine 由 HTTP 同 Wyoming 共用一把 lock，請求會排隊。推理期間 `/health` 仍然應答；模型未載入就回 503。
- **內置健康檢查：** `/health` 報告 `ok`、`loading` 或 `error`。Docker 每 30 秒探測；Wyoming-only mode 就改為 TCP 連 port `10300`。
- **細、非 root image：** 基於 `python:3.11-slim-bookworm` 加 `ffmpeg`，以 uid `1000`（`app`）運行。
- **只限內網：** 冇帳號、冇 TLS、冇 rate limit。唔好裸露公網。

## 安裝

### Docker（推薦）

1. 確認 Docker 已安裝並運行。
2. 啟動 container：

   ```bash
   docker run -d \
     --name sherpa-sensevoice-api \
     -p 2068:2068 \
     -p 10300:10300 \
     -v sherpa-sensevoice-models:/app/model \
     --restart unless-stopped \
     wereling1992/sherpa-sensevoice-api:0.2.1
   ```

3. 第一次啟動會下載模型（約 226 MiB：`model.int8.onnx` 同 `tokens.txt`）到 `/app/model` volume；之後啟動直接重用。用 `docker logs -f sherpa-sensevoice-api` 睇進度。
4. 確認 ready：`curl http://localhost:2068/health`。回 HTTP 200、`"model_loaded": true` 同 `"mode": "all"` 就代表 ready。
5. 用下面嘅例子送音訊。
6. 停止或移除：`docker stop sherpa-sensevoice-api && docker rm sherpa-sensevoice-api`。

模型係下載到 volume，唔係 bake 入 image。記住掛住 `sherpa-sensevoice-models:/app/model`，否則重新建立 container 會再下載一次。

Container 以 uid `1000`（`app`）運行。如果你用 host folder，例如 `-v "$(pwd)/model:/app/model"`，要確保 uid `1000` 可以寫入，例如 `sudo chown -R 1000:1000 ./model`。

Image 有 `linux/amd64` 同 `linux/arm64`；tag `latest` 同 `0.2.1` 指住同一個 image。Container 內置 `HEALTHCHECK` 每 30 秒呼叫 `/health`，timeout 5 秒、重試 3 次，啟動寬限期 120 秒。`SERVER_MODE=wyoming` 就改為開 TCP 連線去 port `10300`。

### Docker Compose

Repo 入面嘅 `docker-compose.yml` 會由原始碼 build image 並直接起三合一伺服器：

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

運行：

```bash
docker compose up -d --build
```

呢個指令會由原始碼 build `sherpa-sensevoice-api:0.2.1`、公開兩個 port，模型放喺 `./model`。`--build` 會由 repo 重新 build 本機 image。

### Home Assistant（Wyoming）

預設 `all` mode 已經開埋 Wyoming，唔使額外設定。公開 port `10300`（上面 Docker 指令已經有），然後：

1. 開 Home Assistant，去 **設定 → 裝置與服務**。
2. 撳 **新增整合**，搜尋 **Wyoming Protocol**。
3. 輸入 Docker 主機嘅區網 IP 同 port `10300`。
4. 去 **設定 → 語音助理**，揀呢個伺服器做 Speech-to-Text engine。

如果想只跑 Wyoming（唔開 HTTP API，用嚟隔離測試或後備），用 `SERVER_MODE=wyoming` 啟動並公開 port `10300`：

```bash
docker run -d \
  --name wyoming-sherpa-sensevoice \
  -p 10300:10300 \
  -v sherpa-sensevoice-models:/app/model \
  -e SERVER_MODE=wyoming \
  --restart unless-stopped \
  wereling1992/sherpa-sensevoice-api:0.2.1
```

Wyoming mode 保持上游行為：`Describe`、`Transcribe`、按 language code 自動 OpenCC，以及 `TRADITIONAL_CHINESE`／`SIMPLIFIED_CHINESE` 覆寫（同上游 `-tc`／`-sc` flag 一樣）。

### Open WebUI

將 Open WebUI 嘅 Speech-to-Text（STT）設定指去呢個伺服器：

- **STT Engine：** OpenAI（視乎你嘅 Open WebUI 版本，可能叫 "OpenAI API"）
- **STT Base URL：** `http://<host>:2068/v1`
- **API Key：** 任何非空 placeholder，例如 `not-needed`（伺服器唔會檢查）
- **STT Model：** 任何值，例如 `whisper-1` 或 `sensevoice`（伺服器忽略 `model`，永遠用 SenseVoice）
- **Language：** 可選；預設留空即用粵語（`yue-HK`），亦可設 `zh-TW`、`zh-HK`、`yue`、`en` 等

Open WebUI 喺瀏覽器錄音通常係 WebM，所以 container 已經裝咗 `ffmpeg` 解碼。可以喺 Docker host 測試接線：

```bash
curl -s -X POST 'http://localhost:2068/v1/audio/transcriptions' \
  -F 'file=@sample.webm' \
  -F 'model=whisper-1'
```

```json
{"text":"呢幾個字都表達唔到我想講嘅意思"}
```

## 設定

全部設定都係環境變數，唔使 config file。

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

模型已載入（HTTP 200）：

```json
{"status":"ok","model_loaded":true,"mode":"all","version":"0.2.1"}
```

載入中或載入失敗（HTTP 503）：

```json
{"status":"loading","model_loaded":false,"mode":"all","version":"0.2.1"}
```

載入失敗時 `status` 係 `"error"`，HTTP code 仍然係 503。`SERVER_MODE=api` 時 `mode` 係 `"api"`，`all` 時係 `"all"`。

如果冇安裝 `ffmpeg`，`/health` 會多個 `warning` 欄位，講明 MP3／WebM 上傳唔可以用，但 WAV 照常，例如：

```json
{"status":"ok","model_loaded":true,"mode":"all","version":"0.2.1","warning":"ffmpeg not found: mp3/webm uploads are unavailable; WAV uploads still work"}
```

### `POST /v1/audio/transcriptions`（OpenAI-compatible）

用 multipart form 上傳一個音訊檔，回 JSON 包括辨識文字。呢個 endpoint 兼容 OpenAI STT client 同 Open WebUI。

| Form 欄位 | 必須 | 預設 | 說明 |
|---|---|---|---|
| `file` | 是 | — | 音訊上傳：`wav`、`mp3` 或 `webm`。WAV 用 Python 解；MP3／WebM 用 `ffmpeg` 解成 16 kHz mono PCM。 |
| `model` | 否 | — | 為咗兼容 client 而收，但完全忽略；伺服器永遠用單一 SenseVoice engine。傳任何值都接受。 |
| `language` | 否 | `yue-HK` | OpenCC 繁化 profile，對照表同 `/asr` 一樣；其他值例如 `en` 就唔轉換。呢個唔係強制模型語言。 |
| `response_format` | 否 | `json` | `json` 回 `{"text":"..."}`；`text` 回純文字 body。其他值回 HTTP 400。 |

呢個 endpoint 只回 `text`，唔會回 `language` 或 `emotion`（要就用 `/asr?emotion=true`）。`?emotion=true` query 參數喺呢度冇作用。

WAV 上傳：

```bash
curl -s -X POST 'http://localhost:2068/v1/audio/transcriptions' \
  -F 'file=@sample.wav' \
  -F 'model=whisper-1'
```

```json
{"text":"呢幾個字都表達唔到我想講嘅意思"}
```

WebM 上傳（例如 Open WebUI 瀏覽器錄音），JSON 回應：

```bash
curl -s -X POST 'http://localhost:2068/v1/audio/transcriptions' \
  -F 'file=@sample.webm' \
  -F 'model=whisper-1' \
  -F 'response_format=json'
```

MP3 上傳，純文字回應，加 language profile：

```bash
curl -s -X POST 'http://localhost:2068/v1/audio/transcriptions' \
  -F 'file=@sample.mp3' \
  -F 'language=yue' \
  -F 'response_format=text'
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

錯誤格式同 `/asr` 一樣，係 JSON `{"error":"..."}`：

| HTTP | 情況 | 回應 |
|---|---|---|
| 400 | 冇 `file`、唔係 multipart、唔支援嘅 `response_format`、壞 WAV、ffmpeg 解唔到嘅 MP3／WebM、音訊超過 120 秒 | `{"error":"..."}` |
| 503 | 模型載入中或載入失敗 | `{"error":"model not loaded"}` |
| 503 | 冇安裝 `ffmpeg` 而上傳 MP3／WebM | `{"error":"ffmpeg is not installed: ..."}` |
| 503 | 等 engine 超過 `ASR_LOCK_TIMEOUT` | `{"error":"server busy"}` |
| 500 | 推理時 engine 出錯；會寫 log，伺服器繼續運行 | `{"error":"inference failed"}` |

### `POST /asr`

送一個音訊 clip，回 JSON 包括文字、語言同可選情緒。Query 參數：

| 參數 | 預設 | 說明 |
|---|---|---|
| `format` | `wav` | `wav`（multipart `file=` 欄位或 raw WAV body）或 `pcm`（raw body） |
| `sample_rate` | `16000` | 原始 PCM 嘅取樣率，8–48 kHz。WAV 用 header 入面嘅取樣率，適用同一範圍。 |
| `language` | `yue-HK` | OpenCC 繁化 profile。見[音訊與辨識](#音訊與辨識)。其他值例如 `en` 就唔轉換。 |
| `emotion` | `false` | `true` 就喺回覆加 `emotion` 欄位 |

回覆欄位：

| 欄位 | 說明 |
|---|---|
| `text` | 辨識文字，已剝走 SenseVoice 標籤並套用 OpenCC 轉換 |
| `language` | 模型聽到嘅語言：`yue`、`zh`、`en`、`ja` 或 `ko`，冇 tag 就 `und`。同 `language` 參數係兩回事。 |
| `emotion` | 只喺 `emotion=true` 時出現：`HAPPY`、`SAD`、`ANGRY`、`NEUTRAL`、`FEARFUL`、`DISGUSTED`、`SURPRISED` 之一，或者 `null` |

### 請求範例（`/asr`）

WAV 檔用 multipart `file=` 欄位：

```bash
curl -s -X POST 'http://localhost:2068/asr' \
  -F 'file=@sample.wav'
```

```json
{"text":"呢幾個字都表達唔到我想講嘅意思","language":"yue"}
```

加情緒標籤：

```bash
curl -s -X POST 'http://localhost:2068/asr?emotion=true' \
  -F 'file=@sample.wav'
```

```json
{"text":"呢幾個字都表達唔到我想講嘅意思","language":"yue","emotion":"NEUTRAL"}
```

原始 16-bit PCM 用 `?format=pcm`：

```bash
curl -s -X POST 'http://localhost:2068/asr?format=pcm&sample_rate=16000&emotion=true' \
  -H 'Content-Type: application/octet-stream' \
  --data-binary @audio.pcm
```

Raw WAV body 一樣可以，只要唔係用 form 送，例如 `curl -H 'Content-Type: application/octet-stream' --data-binary @sample.wav`。curl 預設送 `application/x-www-form-urlencoded`，server 會當 form 解析，結果回 `400 missing WAV file`；記得加上面個 header。原始 PCM 直接讀 body，任何 content type 都得。

### 錯誤回應（`/asr`）

錯誤以 JSON `{"error":"..."}` 形式回覆。

| HTTP | 情況 | 回應 |
|---|---|---|
| 400 | 音訊無效或缺失、壞 WAV、未知 `format`、`sample_rate` 超出 8–48 kHz、音訊超過 120 秒、PCM 位元組數目係單數 | `{"error":"..."}` |
| 503 | 模型載入中或載入失敗 | `{"error":"model not loaded"}` |
| 503 | 等 engine 超過 `ASR_LOCK_TIMEOUT` | `{"error":"server busy"}` |
| 500 | 推理時 engine 出錯；會寫 log，伺服器繼續運行 | `{"error":"inference failed"}` |

## 音訊與辨識

- **WAV：** 未壓縮 16-bit PCM、單聲道。取樣率 8–48 kHz，由檔案 header 讀取。非 16 kHz 嘅 WAV 會以本身取樣率交由引擎處理，同上游 Wyoming 伺服器做法一樣。
- **原始 PCM（`/asr?format=pcm`）：** 有號 16-bit little-endian、單聲道。位元組長度必須係 2 嘅倍數。`sample_rate` 預設 `16000`，必須介乎 8 至 48 kHz。
- **MP3／WebM（`/v1/audio/transcriptions`）：** 用 `ffmpeg` 解成 16 kHz mono signed 16-bit PCM，再送去同一個引擎。Container image 已包括 `ffmpeg`；如果係本機由原始碼安裝，請自行用系統套件管理員安裝（例如 `apt-get install ffmpeg` 或 `brew install ffmpeg`）。
- **長度限制：** WAV、原始 PCM、ffmpeg 解碼音訊一律 120 秒。太長會回 HTTP 400 `audio too long: ...`。
- **只有完整 clip：** 一個請求轉錄一個 clip。冇 partial results，冇串流轉錄。
- **剝標籤同 OpenCC：** 所有 `<|...|>` 標籤會喺轉換前剝走。用咩轉換取決於 `/asr` 或 `/v1/audio/transcriptions` 收到嘅 `language` 設定，或者 Wyoming client 送出嘅語言：

  | `language` 設定 | OpenCC profile |
  |---|---|
  | `yue-HK`（預設）、`yue`、`zh-HK` | `s2hk`（香港繁體） |
  | `zh-TW` | `s2twp`（台灣繁體加詞彙轉換） |
  | `zh-Hant`、`yue-Hant` | `s2t`（通用繁體） |
  | 其他，例如 `en` | 冇，唔轉換 |

  注意 `zh` 唔係轉換 profile：佢會跳過轉換，而模型本身輸出簡體，所以 `zh` 會回簡體字。要繁體就用 `zh-HK`、`yue-HK` 或 `zh-TW`。

- **字體覆寫：** `TRADITIONAL_CHINESE=true`（或 `1`）強制繁體：有對應語言 profile 就用，否則用 `s2t`。`SIMPLIFIED_CHINESE=true`（或 `1`）用 `t2s` 轉簡體。兩個都設就繁體優先。
- **情緒：** 只有 `/asr?emotion=true` 會回。七個標籤係 `HAPPY`、`SAD`、`ANGRY`、`NEUTRAL`、`FEARFUL`、`DISGUSTED`、`SURPRISED`；搵唔到就 `null`。OpenAI-compatible endpoint 永遠唔回 emotion。
- **一次一個請求：** 同一個 process 嘅 HTTP 同 Wyoming 共用同一個 engine 同同一把 lock。長 clip 會令之後嘅請求排隊；等超過 `ASR_LOCK_TIMEOUT` 就回 HTTP 503 `server busy`。

### 效能

喺 Apple M1（16 GB）Apple Silicon build 機嘅 `linux/arm64` Docker container 量度，唔係 Raspberry Pi。`NUM_THREADS=4`、開 ITN、每個 clip 2 次 warm-up 加 10 次計時，clip 嚟自模型 repo 嘅 `test_wavs/yue*.wav`。

| Clip | 長度（秒） | 平均延遲（ms） | p95 延遲（ms） | 平均 wall／音訊秒 | p95 wall／音訊秒 |
|---|---:|---:|---:|---:|---:|
| `yue.wav` | 5.15 | 125.9 | 127.1 | 0.0245 | 0.0247 |
| `yue-0.wav` | 3.07 | 80.8 | 82.0 | 0.0263 | 0.0267 |
| `yue-13.wav` | 10.62 | 267.4 | 274.7 | 0.0252 | 0.0259 |
| `yue-1.wav` | 15.10 | 419.7 | 428.1 | 0.0278 | 0.0283 |
| `yue-6.wav` | 30.59 | 1361.9 | 1502.9 | 0.0445 | 0.0491 |

- **模型載入：** 檔案下載好之後，container 內約 0.94 秒。
- **記憶體：** 閒置 API container 約 476 MiB（`docker stats`）。伺服器 process 推理峰值 595.8 MiB RSS（`VmHWM`，30.59 秒 clip、30 個 HTTP 請求）。Benchmark process 峰值約 580 MB。
- **Raspberry Pi（估算，未喺 Pi 實測）：** 約需 0.6 GB 記憶體。Pi 4 4 GB 或 Pi 5 4 GB+ 可以；Pi 4 2 GB 夾埋 Home Assistant OS 同其他 add-on 大概太緊。CPU 速度估算約每音訊秒 0.2–0.4 wall 秒，仍然快過實時。用之前請喺自己部 Pi 實測。

## 故障排除

- **Container 以 `Unknown SERVER_MODE=...` 退出：** 用 `all`、`api` 或 `wyoming`。檢查喺下載之前做，所以乜都唔會下載。
- **`/health` 回 503 兼 `"status":"loading"`：** 模型仲喺背景載入，等一陣再試。
- **`/health` 回 503 兼 `"status":"error"`：** `MODEL_DIR` 入面冇 `model.int8.onnx` 或 `tokens.txt`，或者模型載入失敗。睇 `docker logs sherpa-sensevoice-api`，確認 `/app/model` volume 有齊兩個檔。
- **`/health` 有 `warning` 講 ffmpeg：** `ffmpeg` 唔喺 `PATH`（或者 `FFMPEG_BIN` 設錯）。安裝 `ffmpeg` 或用官方 image；冇 ffmpeg 都仍然可以用 WAV。
- **`/asr` 或 `/v1/audio/transcriptions` 回 `503 {"error":"model not loaded"}`：** 模型未載入完或載入失敗；見上面兩項。
- **`503 {"error":"ffmpeg is not installed: ..."}`：** MP3／WebM 需要 `ffmpeg`；安裝佢或者先轉做 WAV。官方 Docker image 已經有。
- **`503 {"error":"server busy"}`：** 另一個請求霸住 engine 超過 `ASR_LOCK_TIMEOUT`（預設 60 秒）。重試、送短啲嘅音訊，或者調高 timeout。
- **`400` 兼 `sample_rate must be between ...`：** 送現實啲嘅語音取樣率（8–48 kHz）。原始 PCM `sample_rate` 同 WAV header 入面嘅取樣率都適用。
- **`400` 兼 `audio too long`：** clip 超過 120 秒，斬開做短啲。
- **`400` 兼 `WAV must be ...` 或 `invalid WAV`：** WAV 必須係未壓縮、16-bit、單聲道 PCM。轉換例子：`ffmpeg -i input.mp3 -ar 16000 -ac 1 -c:a pcm_s16le sample.wav`。
- **`400` 兼 `PCM body length must be a multiple of 2 bytes`：** 原始 PCM 係 int16，每個 sample 2 bytes；修剪或者重新 encode。
- **`400` 兼 `missing WAV file`：** 用 multipart `file=` 欄位送 WAV、送 raw body，或者用 `?format=pcm` 送原始 PCM。
- **`/v1/audio/transcriptions` 回 `400` 兼 `missing file field`：** 用 multipart form，例如 `-F 'file=@sample.webm'`；OpenAI endpoint 唔收 raw body。
- **`400` 兼 `ffmpeg failed to decode audio`：** MP3／WebM 檔壞咗或者唔係音訊；重新 export 或者轉做 WAV。
- **`400` 兼 `empty PCM body`（上傳 M4A／MP4 時）：** 上傳資料係經 pipe 串流畀 `ffmpeg`，而 MP4／M4A 成日要 seek 先讀到 index。用 `-movflags +faststart` 重新匯出，或者轉做 WAV、MP3、WebM。
- **`400` 兼 `format must be 'wav' or 'pcm'`：** `/asr` 只有呢兩個 `format` 值。
- **`500 {"error":"inference failed"}`：** engine 出錯；詳情喺 log，伺服器繼續運行。睇 `docker logs sherpa-sensevoice-api`。
- **Container 寫唔到模型入 `./model`：** container 以 uid `1000` 運行。行 `sudo chown -R 1000:1000 ./model`，或者好似上面咁用 named volume。
- **改咗 `API_PORT` 之後健康檢查變 unhealthy：** 內置檢查會讀 container 嘅 `API_PORT` 環境變數，探測 `http://127.0.0.1:${API_PORT}/health`（預設 `2068`）。確保 `API_PORT` 同 uvicorn 監聽嘅 port 一致。
- **改咗 `WYOMING_PORT` 之後健康檢查變 unhealthy：** `SERVER_MODE=wyoming` 時，內置檢查寫死連 port `10300`（喺 Dockerfile 寫死）。將 `WYOMING_PORT` 保持 `10300`，或者自己覆寫 health check。
- **Home Assistant 連唔到伺服器：** 用 Docker 主機嘅區網 IP 同 port `10300`，確認有 `-p 10300:10300`。預設 `SERVER_MODE=all` 已經開咗 Wyoming。
- **舊 v0.1.1 client connection refused：** v0.2.0 起 HTTP port 由 `8000` 改為 `2068`；更新 base URL 同 port mapping。
- **重新建立 container 後模型再下載：** 確保 `/app/model` 有掛 volume。
- **睇 log：** `docker logs -f sherpa-sensevoice-api`。
- **睇 container 健康狀態：** `docker inspect --format '{{.State.Health.Status}}' sherpa-sensevoice-api`。

## 由原始碼建置

Docker 係最簡單。本機 build：

```bash
docker build -t sherpa-sensevoice-api:0.2.1 .
```

多架構 build：

```bash
docker buildx build --platform linux/amd64,linux/arm64 \
  -t wereling1992/sherpa-sensevoice-api:0.2.1 --push .
```

唔用 Docker 就需要 Python 3.11、`ffmpeg`（MP3／WebM 上傳用）同 `pyproject.toml` 嘅依賴：

```bash
python3.11 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/python download_model.py --out ./model
```

直接起三合一伺服器（HTTP 用 `2068`、Wyoming 用 `10300`；模型資料夾由 `MODEL_DIR` 讀取）：

```bash
MODEL_DIR=./model .venv/bin/python api_server.py --host 0.0.0.0 --port 2068 --server-mode all
```

只起 HTTP API：

```bash
MODEL_DIR=./model SERVER_MODE=api .venv/bin/python api_server.py --host 0.0.0.0 --port 2068
```

直接起 Wyoming 伺服器：

```bash
.venv/bin/python wyoming_sherpa_sensevoice.py \
  --model ./model/model.int8.onnx \
  --tokens ./model/tokens.txt \
  --uri tcp://0.0.0.0:10300 --use-itn
```

直接跑 `api_server.py` 嗰陣，`USE_ITN=0` 會關閉 ITN（智能數字同標點格式）。Container entrypoint 一定傳 `--use-itn`，所以 Docker 運行時 ITN 保持開啟。

## 開發

呢個 repo 冇 CI workflow；檢查喺本機運行：

```bash
python3.11 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
.venv/bin/ruff check sensevoice_engine.py api_server.py wyoming_sherpa_sensevoice.py bench/bench_latency.py tests
.venv/bin/mypy sensevoice_engine.py api_server.py wyoming_sherpa_sensevoice.py
```

總共有 198 個測試。178 個係唔使模型嘅單元測試；20 個係整合測試：13 個會起真 Docker container（本機冇 image `sherpa-sensevoice-api:0.2.1` 或者 `./model/model.int8.onnx` 就會自動略過），7 個會以 `SERVER_MODE=all` 起真 `api_server.py` process（冇模型或 `ffmpeg` 就略過）。`download_model.py` 由上游原封保留，唔納入 lint 同型別檢查。

Benchmark（`bench/bench_latency.py`，可以喺 container 內或者 host 虛擬環境跑）：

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

整合測試用 `tests/fixtures/yue.wav`（嚟自模型 repo 嘅 `test_wavs/yue.wav`）；預期文字係「呢幾個字都表達唔到我想講嘅意思」。

## 授權

MIT。見 [LICENSE](LICENSE)。授權檔保留咗上游版權聲明：Copyright (c) 2026 Quintus Leung。

## 鳴謝

- 上游基底：[quintusl/docker-wyoming-sherpa-sensevoice](https://github.com/quintusl/docker-wyoming-sherpa-sensevoice)（MIT）
- [Sherpa-ONNX](https://github.com/k2-fsa/sherpa-onnx)（k2-fsa）
- [SenseVoice](https://github.com/FunAudioLLM/SenseVoice)（FunAudioLLM／Alibaba Damo Academy）
- [Wyoming Protocol](https://github.com/rhasspy/wyoming)（Nabu Casa／Rhasspy）
- [OpenCC](https://github.com/BYVoid/OpenCC)（`opencc-python-reimplemented`）
