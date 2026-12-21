# sherpa-sensevoice-api

> **警告：內網用，勿裸露公網。**
> 本服務預設 bind `0.0.0.0`、**冇認證、冇 TLS**，只適合區網／內網使用。唔好直接 port-forward 出公網；如真要對外，請自行放喺有認證嘅 reverse proxy 後面，並自行評估風險。

以 [Sherpa-ONNX](https://github.com/k2-fsa/sherpa-onnx) + [SenseVoice](https://github.com/FunAudioLLM/SenseVoice) 做粵語／多語語音辨識（STT）嘅輕量伺服器：
- **HTTP API**（預設）：`POST /asr` 收 WAV 或 raw PCM，回繁中 JSON；`GET /health` 查模型狀態；FastAPI 自動附 `/docs` OpenAPI 文件。
- **Wyoming 入口保留**：原上游 `quintusl/docker-wyoming-sherpa-sensevoice` 嘅行為零變，`SERVER_MODE=wyoming` 即用返做 Home Assistant STT。

版本：`0.1.1`

## 功能重點

- **一個 engine 核心，兩個入口**：Wyoming 同 HTTP 共用 `sensevoice_engine.py`，OpenCC 繁化、剝 `<|...|>` 標籤、int16→float32 音訊轉換邏輯照抄上游。
- **粵語優化模型**：`csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09`（首次啟動自動由 Hugging Face 下載到 `/app/model`，建議掛 volume 持久化）。
- **實測模型大小**：`model.int8.onnx` 237,115,547 bytes ≈ **226.1 MiB**；`tokens.txt` 315,894 bytes（上游 README 標示約 700MB，實際較細）。
- **OpenCC 繁體輸出**：支援 `zh-TW`（`s2twp`）、`zh-Hant`（`s2t`）、`zh-HK`／`yue`／`yue-HK`（`s2hk`）、`yue-Hant`（`s2t`）；API 預設用 `yue-HK` profile。
- **情緒標籤**：`?emotion=true` 額外回傳 SenseVoice 原生情緒 tag（`HAPPY/SAD/ANGRY/NEUTRAL/FEARFUL/DISGUSTED/SURPRISED`），預設 `false`。
- **非 root 容器**：以 uid 1000（`app`）運行，`/app/model` 由該用戶擁有（唔再使用 `chmod 777`）；內建 `HEALTHCHECK`。

## 快速開始

### Docker build

```bash
docker build -t sherpa-sensevoice-api:0.1.1 .
```

### 直接 Docker run（API mode，預設）

```bash
docker run -d \
  --name sherpa-sensevoice-api \
  -p 8000:8000 \
  -v "$(pwd)/model:/app/model" \
  -e SERVER_MODE=api \
  -e NUM_THREADS=4 \
  -e ASR_MAX_CONCURRENCY=1 \
  sherpa-sensevoice-api:0.1.1
```

- HTTP API：`http://<host>:8000`
- 第一次啟動會下載模型（測試機約 10 秒內完成，視網絡而定）；之後用同一個 `./model` volume 重啟唔會再下載。
- 容器內 `model` 目錄權限屬 uid 1000；如果 host 目錄已有 root/其他 owner 嘅舊模型檔，請確保容器用戶讀到（或先 `chown -R 1000:1000 ./model`）。

### docker-compose

```bash
docker compose up -d --build
```

預設對外映射 `8000:8000`（HTTP API）同 `10300:10300`（Wyoming，切換 `SERVER_MODE=wyoming` 時用）；volume `./model:/app/model`；詳見 `docker-compose.yml`。

### 切返 Wyoming mode（原有入口）

```bash
docker run -d \
  --name wyoming-sherpa-sensevoice \
  -p 10300:10300 \
  -v "$(pwd)/model:/app/model" \
  -e SERVER_MODE=wyoming \
  -e NUM_THREADS=4 \
  sherpa-sensevoice-api:0.1.1
```

Wyoming 入口保留上游全部行為：`Describe` 資訊不變、`Transcribe` -> `Transcript`、語言碼自動 OpenCC、`TRADITIONAL_CHINESE=true`／`SIMPLIFIED_CHINESE=true` 全域覆寫（對應上游 `-tc`／`-sc` flags）。注意預設 `SERVER_MODE` 已改為 `api`，要用 HA Wyoming 請明確設 `SERVER_MODE=wyoming`。

## HTTP API 用法

完整互動文件：`http://<host>:8000/docs`（OpenAPI schema 亦可於 `/openapi.json` 取得）。

### `GET /health`

```bash
curl -s http://localhost:8000/health
```

模型已載入（HTTP 200）：

```json
{"status":"ok","model_loaded":true,"mode":"api","version":"0.1.1"}
```

模型仍載入中或載入失敗（HTTP 503）：

```json
{"status":"loading","model_loaded":false,"mode":"api","version":"0.1.1"}
```

載入失敗時 `status` 為 `"error"`；兩者 HTTP code 均為 `503`。

### `POST /asr` — WAV（multipart `file=` 欄位）

```bash
curl -s -X POST 'http://localhost:8000/asr' \
  -F 'file=@sample.wav'
```

回應（預設無 `emotion` 欄位）：

```json
{"text":"呢幾個字都表達唔到我想講嘅意思","language":"yue"}
```

加 `?emotion=true`：

```bash
curl -s -X POST 'http://localhost:8000/asr?emotion=true' \
  -F 'file=@sample.wav'
```

```json
{"text":"呢幾個字都表達唔到我想講嘅意思","language":"yue","emotion":"NEUTRAL"}
```

- `language` 由 SenseVoice 結果嘅語言 tag 抽出（`yue/zh/en/ja/ko`），抽唔到回 `"und"`。
- 回應文字已剝走所有 `<|...|>` 標籤，並按請求語言做 OpenCC 繁化。
- WAV 要求：**uncompressed 16-bit PCM、mono**；取樣率須介乎 **8000–48000 Hz**（非 16kHz 嘅 WAV 會將原本取樣率傳入 engine 處理，同上游 Wyoming 做法，唔會強行 resample）；音訊長度上限 **120 秒**。
- 除咗 multipart `file=` 欄位，亦可直接將 WAV bytes 做 raw body 送出（例如 `curl --data-binary @sample.wav`，唔係表單 content-type 時當 raw WAV bytes 處理）。
- 非 PCM（壓縮、float32）、非 16-bit、多過一個 channel、空音訊、壞檔、取樣率出界（400 `sample_rate`）或音訊超過 120 秒（400 `audio too long`） → HTTP 400 `{"error":"..."}`。

### `POST /asr` — raw PCM（raw body + `?format=pcm`）

適合直接串流 16kHz／16-bit／mono little-endian signed PCM bytes：

```bash
curl -s -X POST 'http://localhost:8000/asr?format=pcm&sample_rate=16000&emotion=true' \
  -H 'Content-Type: application/octet-stream' \
  --data-binary @audio.pcm
```

- `sample_rate` 預設 `16000`，只接受 **8000–48000 Hz**（出界即 HTTP 400 `sample_rate`）。
- 音訊長度上限 **120 秒**（以取樣率計 frame 數，超過回 HTTP 400 `audio too long`）；WAV 同 PCM 共用同一上限。
- PCM 位元組長度必須為 2 嘅倍數（int16），否則 HTTP 400；`Content-Type` 用 `application/octet-stream` 或 curl 預設嘅 `application/x-www-form-urlencoded` 都得（唔加 header 唔會再 500）。
- 亦可以加 `?language=zh-TW` 等控制 OpenCC profile（預設 `yue-HK`）。

### `/asr` query 參數

| 參數 | 預設 | 說明 |
|---|---|---|
| `format` | `wav` | `wav`（multipart `file=`）或 `pcm`（raw body） |
| `sample_rate` | `16000` | 只適用於 `format=pcm` 嘅取樣率；須介乎 `8000`–`48000`（WAV 同樣受限） |
| `language` | `yue-HK` | OpenCC profile 語言提示：`zh-TW`、`zh-Hant`、`zh-HK`、`yue`、`yue-HK`、`yue-Hant`；其他值（如 `en`）唔做繁化 |
| `emotion` | `false` | `true` 時回應加 `emotion` 欄位（`HAPPY/SAD/ANGRY/NEUTRAL/FEARFUL/DISGUSTED/SURPRISED`，冇 tag 時 `null`） |

### 錯誤碼

| HTTP | 情況 | 回應 |
|---|---|---|
| 400 | 唔合法／缺失音訊、格式錯誤、未知 `format`、`sample_rate` 出界（8000–48000）、音訊超過 120 秒（`audio too long`） | `{"error":"..."}` |
| 503 | 模型未載入（載入中或失敗） | `{"error":"model not loaded"}` |
| 503 | Engine 被其他請求佔用超過 `ASR_LOCK_TIMEOUT`（預設 60 秒） | `{"error":"server busy"}` |
| 500 | Engine 推理例外（會寫 log，伺服器繼續存活） | `{"error":"inference failed"}` |

## 環境變數

| 變數 | 預設 | 說明 |
|---|---|---|
| `SERVER_MODE` | `api` | `api`（HTTP API）或 `wyoming`（原 Wyoming 入口）；其他值會拒絕啟動 |
| `MODEL_REPO` | `csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09` | Hugging Face repo ID，首次啟動下載用 |
| `MODEL_DIR` | `/app/model` | 模型目錄（`model.int8.onnx`、`tokens.txt`），建議 mount volume 持久化 |
| `NUM_THREADS` | `4` | ONNX Runtime 推理 thread 數 |
| `ASR_MAX_CONCURRENCY` | `1` | 預留調整位；**v0.1.1 單一 engine + `threading.Lock` 串行，實際 concurrency 固定為 1**（設大過 1 只會出 warning，唔會並行推論） |
| `ASR_LOCK_TIMEOUT` | `60` | 等 engine lock（推理排隊）最長秒數；逾時回 HTTP 503 `{"error":"server busy"}`，唔會無限等 |
| `API_HOST` | `0.0.0.0` | API 監聽位址（內網用；唔好裸露公網） |
| `API_PORT` | `8000` | API 監聽 port |
| `TRADITIONAL_CHINESE` | *(未設)* | `true`／`1` 強制繁體輸出（等於上游 `-tc`）；API 同 Wyoming 都適用 |
| `SIMPLIFIED_CHINESE` | *(未設)* | `true`／`1` 強制簡體輸出（等於上游 `-sc`）；與 `TRADITIONAL_CHINESE` 同時設定時以繁體優先（同上游 `run.sh` 行為） |

## Home Assistant Wyoming（原有用法）

1. 用 `SERVER_MODE=wyoming` 起容器，開放 port `10300`。
2. Home Assistant：**Settings > Devices & Services > Add Integration > Wyoming**。
3. 輸入 Docker host IP 同 port `10300`。
4. 到 **Settings > Voice Assistants** 揀呢個 server 做 Speech-to-Text engine。

詳情同上游一致：支援 `Describe`、`Transcribe`（語言碼自動 OpenCC）、`TRADITIONAL_CHINESE`／`SIMPLIFIED_CHINESE` 覆寫。

## 效能實測（Apple M1 Mac build 機，**非 Pi 數據**）

以下數據喺 Apple M1（16GB）Mac build 機、Docker `linux/arm64` 容器內量度，**唔係 Raspberry Pi 實機數據**；`NUM_THREADS=4`、`use_itn=true`、每條音訊 warmup 2 次 + 正式 10 次，音訊來自模型 repo `test_wavs/yue*.wav`。

| 音訊 | 長度 (s) | 平均延遲 (ms) | p95 延遲 (ms) | 平均 wall/音訊秒 | p95 wall/音訊秒 |
|---|---:|---:|---:|---:|---:|
| yue.wav | 5.15 | 125.9 | 127.1 | 0.0245 | 0.0247 |
| yue-0.wav | 3.07 | 80.8 | 82.0 | 0.0263 | 0.0267 |
| yue-13.wav | 10.62 | 267.4 | 274.7 | 0.0252 | 0.0259 |
| yue-1.wav | 15.10 | 419.7 | 428.1 | 0.0278 | 0.0283 |
| yue-6.wav | 30.59 | 1361.9 | 1502.9 | 0.0445 | 0.0491 |

- 模型載入時間：約 0.94 秒（已下載、容器內）。
- RAM：API container 閒置約 **476 MiB**（`docker stats`）；推理期間 server process 峰值 RSS **595.8 MiB**（`/proc/1/status` `VmHWM`，30.59s 音訊 × 30 次 HTTP 請求）；benchmark process 峰值約 **580 MB**。
- **Pi 可行性（估算，非實機量度）**：記憶體約 0.6GB，Pi 4 4GB／Pi 5 4GB+ 可以容納；CPU 推算比 Apple M1 慢約數倍，即時率（wall/音訊秒）估計約 0.2–0.4，未至於慢過實時，故 **Pi 4 4GB：勉強、Pi 5：得、Pi 4 2GB：大概率唔夠（要同 HA OS 及其他 add-on 爭記憶體）**。上線前請喺目標 Pi 實機覆測。

## 開發 / 測試 / Benchmark

```bash
python3.11 -m venv .venv
.venv/bin/pip install -e '.[dev]'

# 單元測試 + Docker 整合測試（若 Docker image／model 唔存在，整合測試會自動 skip）
.venv/bin/pytest

# Lint / 型別檢查（download_model.py 為上游原封保留，唔納入 lint）
.venv/bin/ruff check sensevoice_engine.py api_server.py wyoming_sherpa_sensevoice.py bench/bench_latency.py tests
.venv/bin/mypy sensevoice_engine.py api_server.py wyoming_sherpa_sensevoice.py
```

Benchmark（`bench/bench_latency.py`，可喺容器內或 host venv 跑）：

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

整合測試用 `tests/fixtures/yue.wav`（取自模型 repo `test_wavs/yue.wav`），預期辨識結果為「呢幾個字都表達唔到我想講嘅意思」。

## 限制

- 只做整句辨識（一次 request 一句音訊），冇串流／partial results。
- 單 engine + lock 串行：長音訊會阻塞後續 request；`ASR_MAX_CONCURRENCY` 只係預留位，v0.1.1 未支援真正並行（等候超過 `ASR_LOCK_TIMEOUT` 回 503 `server busy`）。
- 只支援 mono 16-bit uncompressed PCM WAV 或 raw int16 PCM；其他格式回 400。
- 冇 API 認證、冇 TLS、冇 rate limit：**僅限內網**。
- 唔支援 GPU、唔支援多模型切換。
- 專案唔會自動 push GitHub、開 tag／Release 或推 Docker Hub；發佈需另行批准。

## 授權與 Credit

- 上游基底：[`quintusl/docker-wyoming-sherpa-sensevoice`](https://github.com/quintusl/docker-wyoming-sherpa-sensevoice)（MIT License，Copyright (c) 2026 Quintus Leung）；原 LICENSE 原封保留。
- [Sherpa-ONNX](https://github.com/k2-fsa/sherpa-onnx)（k2-fsa）
- [SenseVoice](https://github.com/FunAudioLLM/SenseVoice)（FunAudioLLM / Alibaba Damo Academy）
- [Wyoming Protocol](https://github.com/rhasspy/wyoming)（Nabu Casa / Rhasspy）
- [OpenCC](https://github.com/BYVoid/OpenCC)（`opencc-python-reimplemented`）
