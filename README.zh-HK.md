# sherpa-sensevoice-api

將錄音轉成文字嘅語音辨識（STT）伺服器，完全喺你自己部機、只用 CPU 運行。聽得明粵語、國語、英文、日文同韓文。建基於 [Sherpa-ONNX](https://github.com/k2-fsa/sherpa-onnx) 同 [SenseVoice](https://github.com/FunAudioLLM/SenseVoice)，有兩個入口：port `8000` 嘅簡單 HTTP API 畀任何 app 用，同 port `10300` 嘅 Wyoming protocol 畀 Home Assistant 用。

> **只限內網使用。** 伺服器監聽 `0.0.0.0`，冇登入、冇 TLS、冇 rate limit。請留喺你嘅區網。真係要放上互聯網，就自己放喺有認證嘅 reverse proxy 後面。

[![Docker Pulls](https://img.shields.io/docker/pulls/wereling1992/sherpa-sensevoice-api)](https://hub.docker.com/r/wereling1992/sherpa-sensevoice-api)
[![License](https://img.shields.io/github/license/Wereling1992/sherpa-sensevoice-api.svg)](LICENSE)

- **資料來源：** 模型權重嚟自 Hugging Face 上嘅 [csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09)（約 226 MiB），首次啟動時下載到 `/app/model` 資料夾
- **運行方式：** 獨立 Docker container，只用 CPU，以非 root 用戶 `app` 運行；預設喺 port `8000` 提供 HTTP API，設 `SERVER_MODE=wyoming` 就喺 port `10300` 提供 Wyoming protocol

English documentation: [README.md](README.md).

## 功能

- **兩個入口：** 同一個語音引擎，喺 port `8000` 經 HTTP 提供 `POST /asr`，同時保留原本嘅 Wyoming protocol（port `10300`，設 `SERVER_MODE=wyoming`）。
- **支援粵語嘅模型：** SenseVoice int8 模型認得粵語、國語、英文、日文同韓文。
- **繁體中文輸出：** 會剝走 SenseVoice 標籤，再用 OpenCC 轉換文字。用 `?language=` 揀 profile（預設 `yue-HK`），或者用 `TRADITIONAL_CHINESE=true`／`SIMPLIFIED_CHINESE=true` 強制字形。
- **可選情緒標籤：** 加 `?emotion=true`，回應會多一個情緒欄位，係 `HAPPY`、`SAD`、`ANGRY`、`NEUTRAL`、`FEARFUL`、`DISGUSTED`、`SURPRISED` 之一（模型搵唔到就係 `null`）。
- **WAV 或原始 PCM：** 可以送 16-bit 單聲道 WAV 檔（multipart `file=` 欄位或 raw body），或者用 `?format=pcm&sample_rate=16000` 送原始 16-bit PCM。取樣率接受 `8000` 至 `48000` Hz，音訊最長 120 秒。
- **錯誤清晰，引擎唔會卡死：** 壞音訊、立體聲或壓縮 WAV、位元組數目唔啱嘅 PCM、極端取樣率同超過 120 秒嘅音訊，都會回 HTTP 400 加一句短訊息。等引擎等超過 `ASR_LOCK_TIMEOUT`（預設 60 秒）嘅請求會收到 HTTP 503 `server busy`，唔會一直掛住。
- **一次處理一個請求：** 單一引擎加一把鎖，請求會排隊。`/health` 喺有請求運行緊嗰陣照樣回應，模型未載入完就回 503。
- **內置健康檢查：** `/health` 會報 `ok`、`loading` 或 `error`。Docker 每 30 秒探測一次，Wyoming mode 就改為開 TCP 連線去 port `10300`。
- **細 image、非 root：** 壓縮後約 107 MB（linux/amd64）／108 MB（linux/arm64）。container 以 uid `1000`（`app`）運行。
- **設計上只限內網：** 冇帳戶、冇 TLS、冇 rate limit。唔好打開畀公網。

## 安裝

### Docker（推薦）

1. 確保已經裝好 Docker 並正在運行。
2. 啟動 container：

   ```bash
   docker run -d \
     --name sherpa-sensevoice-api \
     -p 8000:8000 \
     -v sherpa-sensevoice-models:/app/model \
     --restart unless-stopped \
     wereling1992/sherpa-sensevoice-api:0.1.1
   ```

3. 首次啟動會下載模型（約 226 MiB：`model.int8.onnx` 同 `tokens.txt`）到 `/app/model` volume；之後啟動會重用。用 `docker logs -f sherpa-sensevoice-api` 睇進度。
4. 確認服務 ready：`curl http://localhost:8000/health`。回 HTTP 200 而且 `"model_loaded": true` 就代表 ready。
5. 用下面嘅範例送音訊。
6. 停止或移除：`docker stop sherpa-sensevoice-api && docker rm sherpa-sensevoice-api`。

模型係下載到 volume，唔係打包入 image。要保留 `sherpa-sensevoice-models:/app/model` 掛載，否則重新建立 container 會再下載一次。

Container 以 uid `1000`（`app`）運行。如果你用 host 資料夾例如 `-v "$(pwd)/model:/app/model"`，要確保嗰個資料夾 uid `1000` 寫得入，例如 `sudo chown -R 1000:1000 ./model`。

Image 有 `linux/amd64` 同 `linux/arm64`；tag `latest` 同 `0.1.1` 指住同一個 image。container 內置 `HEALTHCHECK` 每 30 秒呼叫 `/health`，timeout 5 秒、重試 3 次，啟動寬限期 120 秒。Wyoming mode 就改為開 TCP 連線去 port `10300`。

### Docker Compose

repo 入面嘅 `docker-compose.yml` 會本機 build image 再運行：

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

運行：

```bash
docker compose up -d --build
```

呢個指令會由原始碼 build `sherpa-sensevoice-api:0.1.1`，公開兩個 port，模型放喺 `./model`。`--build` 會由 repo 重新 build 本機 image。

### Home Assistant（Wyoming Mode）

HTTP API 係預設模式。想用返原本嘅 Wyoming 入口，就用 `SERVER_MODE=wyoming` 啟動 container，並公開 port `10300`：

```bash
docker run -d \
  --name wyoming-sherpa-sensevoice \
  -p 10300:10300 \
  -v sherpa-sensevoice-models:/app/model \
  -e SERVER_MODE=wyoming \
  --restart unless-stopped \
  wereling1992/sherpa-sensevoice-api:0.1.1
```

跟住：

1. 開 Home Assistant，去 **Settings → Devices & Services**。
2. 撳 **Add Integration**，搜尋 **Wyoming Protocol**。
3. 輸入 Docker 主機嘅區網 IP 同 port `10300`。
4. 去 **Settings → Voice Assistants**，揀呢個伺服器做 Speech-to-Text 引擎。

Wyoming mode 保留上游行為：`Describe`、`Transcribe`、按語言碼自動 OpenCC，以及 `TRADITIONAL_CHINESE`／`SIMPLIFIED_CHINESE` 覆寫（同上游 `-tc`／`-sc` flag 一樣）。

## 設定

所有設定都係環境變數，唔使配置文件。

| 變數 | 預設 | 說明 |
|---|---|---|
| `SERVER_MODE` | `api` | `api` 用 HTTP API，`wyoming` 用 Wyoming 伺服器。其他值會喺下載模型之前就令 container 停止。 |
| `MODEL_REPO` | `csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09` | 首次啟動下載用嘅 Hugging Face repo |
| `MODEL_DIR` | `/app/model` | 放 `model.int8.onnx` 同 `tokens.txt` 嘅資料夾；喺呢度掛 volume |
| `NUM_THREADS` | `4` | 推理用嘅 CPU threads |
| `ASR_MAX_CONCURRENCY` | `1` | 留畀日後調整。v0.1.1 用單一引擎鎖逐個請求處理；設大過 `1` 只會寫 warning，實際仍然一次一個。 |
| `ASR_LOCK_TIMEOUT` | `60` | 請求等引擎最多幾多秒，過咗就回 HTTP 503 `server busy`。無效或非正數會寫 warning 並用返 `60`。 |
| `API_HOST` | `0.0.0.0` | HTTP API 監聽位址（只限內網） |
| `API_PORT` | `8000` | HTTP API 監聽 port |
| `TRADITIONAL_CHINESE` | （未設） | `true` 或 `1` 喺 API 同 Wyoming mode 都強制輸出繁體中文 |
| `SIMPLIFIED_CHINESE` | （未設） | `true` 或 `1` 喺 API 同 Wyoming mode 都強制輸出簡體中文。兩個同時設就以繁體優先。 |

## API

互動文件喺 `http://<host>:8000/docs`，OpenAPI schema 喺 `/openapi.json`。冇認證。

### `GET /health`

```bash
curl -s http://localhost:8000/health
```

模型已載入（HTTP 200）：

```json
{"status":"ok","model_loaded":true,"mode":"api","version":"0.1.1"}
```

仍然載入中，或者載入失敗（HTTP 503）：

```json
{"status":"loading","model_loaded":false,"mode":"api","version":"0.1.1"}
```

載入失敗嗰陣 `status` 係 `"error"`，HTTP code 一樣係 503。

### `POST /asr`

送一段音訊，攞返一個含文字嘅 JSON。Query 參數：

| 參數 | 預設 | 說明 |
|---|---|---|
| `format` | `wav` | `wav`（multipart `file=` 欄位或 raw WAV body）或 `pcm`（raw body） |
| `sample_rate` | `16000` | 原始 PCM 嘅取樣率，`8000`–`48000` Hz。WAV 用檔案 header 入面嘅取樣率，適用同一個範圍。 |
| `language` | `yue-HK` | 繁體中文轉換用嘅 OpenCC profile。見[音訊與辨識](#音訊與辨識)。其他值例如 `en` 就唔做轉換。 |
| `emotion` | `false` | `true` 會喺回應加 `emotion` 欄位 |

回應欄位：

| 欄位 | 說明 |
|---|---|
| `text` | 辨識到嘅文字，已剝走 SenseVoice 標籤並做咗 OpenCC 轉換 |
| `language` | 模型聽到嘅語言：`yue`、`zh`、`en`、`ja` 或 `ko`，搵唔到標籤就係 `und`。呢個同 query 嘅 `language` 設定係分開嘅。 |
| `emotion` | 只喺 `emotion=true` 時出現：`HAPPY`、`SAD`、`ANGRY`、`NEUTRAL`、`FEARFUL`、`DISGUSTED`、`SURPRISED` 之一，或者 `null` |

### 請求範例

用 multipart `file=` 欄位送 WAV 檔：

```bash
curl -s -X POST 'http://localhost:8000/asr' \
  -F 'file=@sample.wav'
```

```json
{"text":"呢幾個字都表達唔到我想講嘅意思","language":"yue"}
```

加情緒標籤：

```bash
curl -s -X POST 'http://localhost:8000/asr?emotion=true' \
  -F 'file=@sample.wav'
```

```json
{"text":"呢幾個字都表達唔到我想講嘅意思","language":"yue","emotion":"NEUTRAL"}
```

用 `?format=pcm` 送原始 16-bit PCM：

```bash
curl -s -X POST 'http://localhost:8000/asr?format=pcm&sample_rate=16000&emotion=true' \
  -H 'Content-Type: application/octet-stream' \
  --data-binary @audio.pcm
```

唔用表單、直接送 raw WAV body 都得，例如唔加 form content type 嘅 `curl --data-binary @sample.wav`。原始 PCM 方面，`application/octet-stream` 同 curl 預設嘅 `application/x-www-form-urlencoded` content type 都接受。

### 錯誤回應

錯誤一律回 JSON，格式係 `{"error":"..."}`。

| HTTP | 幾時 | 回應 |
|---|---|---|
| 400 | 音訊無效或缺失、壞 WAV、未知 `format`、`sample_rate` 超出 `8000`–`48000`、音訊超過 120 秒、PCM 位元組數目係單數 | `{"error":"..."}` |
| 503 | 模型仍然載入中或者載入失敗 | `{"error":"model not loaded"}` |
| 503 | 引擎被佔用超過 `ASR_LOCK_TIMEOUT` | `{"error":"server busy"}` |
| 500 | 推理期間引擎出錯；錯誤會寫入 log，伺服器繼續運行 | `{"error":"inference failed"}` |

## 音訊與辨識

- **WAV：** 未壓縮 16-bit PCM、單聲道。取樣率 `8000`–`48000` Hz，由檔案 header 讀取。非 16 kHz 嘅 WAV 會以本身取樣率交由引擎處理，同上游 Wyoming 伺服器做法一樣。
- **原始 PCM：** 有號 16-bit little-endian、單聲道。位元組長度必須係 2 嘅倍數。`sample_rate` 預設 `16000`，必須介乎 `8000`–`48000` Hz。
- **長度上限：** WAV 同原始 PCM 都係 120 秒（按取樣率計）。更長嘅音訊會回 HTTP 400 `audio too long: ...`。
- **只做整段音訊：** 一個請求辨識一段音訊。冇局部結果，亦冇串流辨識。
- **剝標籤同 OpenCC：** 轉換之前會先剝走所有 `<|...|>` 標籤。轉換方式取決於 `language` query 設定（API）或者客戶端送嚟嘅語言（Wyoming）：

  | `language` 設定 | OpenCC profile |
  |---|---|
  | `yue-HK`（預設）、`yue`、`zh-HK` | `s2hk`（香港繁體） |
  | `zh-TW` | `s2twp`（台灣繁體，連詞組轉換） |
  | `zh-Hant`、`yue-Hant` | `s2t`（通用繁體） |
  | 其他值，例如 `en` | 冇，唔做轉換 |

- **字形覆寫：** `TRADITIONAL_CHINESE=true`（或 `1`）強制繁體中文：語言有對應 profile 就用嗰個，冇就用 `s2t`。`SIMPLIFIED_CHINESE=true`（或 `1`）用 `t2s` 轉做簡體。兩個同時設就以繁體優先。
- **情緒：** 只喺 `emotion=true` 時回傳。七個標籤係 `HAPPY`、`SAD`、`ANGRY`、`NEUTRAL`、`FEARFUL`、`DISGUSTED`、`SURPRISED`；搵唔到就係 `null`。
- **一次一個請求：** 引擎係共用嘅，由一把鎖保護。長音訊會令後面嘅請求等；等超過 `ASR_LOCK_TIMEOUT`，嗰個請求就會收到 HTTP 503 `server busy`。

### 效能

喺 Apple M1（16 GB）Apple Silicon build 機、`linux/arm64` Docker container 內量度，唔係 Raspberry Pi 實機數據。`NUM_THREADS=4`、開啟 ITN、每段音訊 warm-up 兩次再計時十次，音訊嚟自模型 repo 嘅 `test_wavs/yue*.wav`。

| 音訊 | 長度（秒） | 平均延遲（ms） | p95 延遲（ms） | 平均 wall／音訊秒 | p95 wall／音訊秒 |
|---|---:|---:|---:|---:|---:|
| `yue.wav` | 5.15 | 125.9 | 127.1 | 0.0245 | 0.0247 |
| `yue-0.wav` | 3.07 | 80.8 | 82.0 | 0.0263 | 0.0267 |
| `yue-13.wav` | 10.62 | 267.4 | 274.7 | 0.0252 | 0.0259 |
| `yue-1.wav` | 15.10 | 419.7 | 428.1 | 0.0278 | 0.0283 |
| `yue-6.wav` | 30.59 | 1361.9 | 1502.9 | 0.0445 | 0.0491 |

- **模型載入：** 檔案下載好之後，喺 container 內約 0.94 秒。
- **記憶體：** 閒置 API container 約用 476 MiB（`docker stats`）。伺服器進程推理期間峰值 RSS 係 595.8 MiB（`VmHWM`，30.59 秒音訊 × 30 個 HTTP 請求）。Benchmark 進程峰值約 580 MB。
- **Raspberry Pi（估算，非 Pi 實機量度）：** 需要約 0.6 GB 記憶體。Pi 4 4 GB 或 Pi 5 4 GB+ 裝得落；Pi 4 2 GB 連同 Home Assistant OS 同其他 add-on 大概唔夠位。CPU 速度估計約每音訊秒 0.2–0.4 秒 wall time，仍然快過實時。上線前請喺你自己部 Pi 實測。

## 故障排除

- **Container 以 `Unknown SERVER_MODE=...` 退出：** 用 `api` 或 `wyoming`。檢查喺下載之前做，所以乜都唔會下載。
- **`/health` 回 503 兼 `"status":"loading"`：** 模型仲喺背景載入緊，等一陣再試。
- **`/health` 回 503 兼 `"status":"error"`：** `MODEL_DIR` 入面缺咗 `model.int8.onnx` 或 `tokens.txt`，或者模型載入失敗。睇 `docker logs sherpa-sensevoice-api`，並確認 `/app/model` volume 入面兩個檔都齊。
- **`/asr` 回 `503 {"error":"model not loaded"}`：** 模型未載入完或者載入失敗；睇上面兩項。
- **`503 {"error":"server busy"}`：** 另一個請求佔住引擎超過 `ASR_LOCK_TIMEOUT`（預設 60 秒）。重試、送短啲嘅音訊，或者加大 timeout。
- **`400` 兼 `sample_rate must be between 8000 and 48000`：** 送現實啲嘅語音取樣率。原始 PCM 嘅 `sample_rate` 同 WAV header 入面嘅取樣率都適用。
- **`400` 兼 `audio too long`：** 音訊長過 120 秒；切成幾段短啲嘅。
- **`400` 兼 `WAV must be ...` 或 `invalid WAV`：** WAV 必須係未壓縮、16-bit、單聲道 PCM。轉換例子：`ffmpeg -i input.mp3 -ar 16000 -ac 1 -c:a pcm_s16le sample.wav`。
- **`400` 兼 `PCM body length must be a multiple of 2 bytes`：** 原始 PCM 係 int16，每個 sample 兩個 byte；修剪或者重新編碼段音訊。
- **`400` 兼 `missing WAV file`：** 用 multipart `file=` 欄位或 raw body 送 WAV，或者用 `?format=pcm` 送原始 PCM。
- **`400` 兼 `format must be 'wav' or 'pcm'`：** `format` 只有呢兩個值。
- **`500 {"error":"inference failed"}`：** 引擎出錯；詳情喺 log，伺服器繼續運行。睇 `docker logs sherpa-sensevoice-api`。
- **Container 寫唔入 `./model`：** container 以 uid `1000` 運行。行 `sudo chown -R 1000:1000 ./model`，或者用 Docker 指令入面嘅 named volume。
- **改咗 `API_PORT` 之後健康檢查變 unhealthy：** 內置檢查喺 API mode 一定探測 `127.0.0.1:8000`；container 內保持 port `8000`，或者自己覆寫 healthcheck。
- **Home Assistant 連唔到伺服器：** 用 Docker 主機嘅區網 IP 同 port `10300`，並確認 container 用咗 `SERVER_MODE=wyoming` 同 `-p 10300:10300` 啟動。
- **重新建立 container 之後模型再下載：** 保持 `/app/model` 掛載喺 volume。
- **睇 log：** `docker logs -f sherpa-sensevoice-api`。
- **睇 container 健康狀態：** `docker inspect --format '{{.State.Health.Status}}' sherpa-sensevoice-api`。

## 由原始碼建置

用 Docker 最簡單。本機 build：

```bash
docker build -t sherpa-sensevoice-api:0.1.1 .
```

多架構 build：

```bash
docker buildx build --platform linux/amd64,linux/arm64 \
  -t wereling1992/sherpa-sensevoice-api:0.1.1 --push .
```

唔用 Docker 就需要 Python 3.11 同 `pyproject.toml` 入面嘅依賴：

```bash
python3.11 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/python download_model.py --out ./model
```

直接啟動 HTTP API（模型資料夾由 `MODEL_DIR` 讀取）：

```bash
MODEL_DIR=./model .venv/bin/python api_server.py --host 0.0.0.0 --port 8000
```

直接啟動 Wyoming 伺服器：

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

總共有 140 個測試。133 個係唔使模型嘅單元測試；7 個係會起真 container 嘅 Docker 整合測試，本機冇 image `sherpa-sensevoice-api:0.1.1` 或者 `./model/model.int8.onnx` 就會自動略過。`download_model.py` 由上游原封保留，唔納入 lint 同型別檢查。

Benchmark（`bench/bench_latency.py`，可以喺 container 內或者 host 虛擬環境跑）：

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

整合測試用 `tests/fixtures/yue.wav`（嚟自模型 repo 嘅 `test_wavs/yue.wav`）；預期文字係「呢幾個字都表達唔到我想講嘅意思」。

## 授權

MIT。見 [LICENSE](LICENSE)。授權檔保留咗上游版權聲明：Copyright (c) 2026 Quintus Leung。

## 鳴謝

- 上游基底：[quintusl/docker-wyoming-sherpa-sensevoice](https://github.com/quintusl/docker-wyoming-sherpa-sensevoice)（MIT）
- [Sherpa-ONNX](https://github.com/k2-fsa/sherpa-onnx)（k2-fsa）
- [SenseVoice](https://github.com/FunAudioLLM/SenseVoice)（FunAudioLLM／Alibaba Damo Academy）
- [Wyoming Protocol](https://github.com/rhasspy/wyoming)（Nabu Casa／Rhasspy）
- [OpenCC](https://github.com/BYVoid/OpenCC)（`opencc-python-reimplemented`）
