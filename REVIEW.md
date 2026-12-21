# REVIEW.md — sherpa-sensevoice-api v0.1.0

- **日期**：2026-12-21
- **階段**：Phase 0–5 首輪審查（run 1，reviewer 獨立覆核）—— 首份 REVIEW.md
- **審查基準**：`PLAN.md`（Eric 已批准）＋ `ccode-task-sherpa-run1.md`（禁區來源）＋ `ccode-report-sherpa-run1.md`（交貨報告）
- **審查對象**：git `HEAD 32e08ff`（2 commits、工作樹乾淨、`git remote -v` 空、`git tag -l` 空）
- **最新結論（第 2 輪收尾覆核，2026-12-21）：PASS** —— S1/S2/N1–N4 全部修好並由我親測，R1（README）、R2（版本 0.1.1）兩項收尾亦已完成核實，**無未閉環項目**
- **第 1 輪（同日）：FAIL** —— 2 項嚴重、4 項建議優化；修復覆核見下方「第 2 輪」，第 1 輪完整記錄保留喺再下面

---

# 第 2 輪審查（2026-12-21）：S1/S2 修復覆核 —— **PASS**

- **觸發**：Coder 回報 S1/S2＋N1–N4 已修（回覆 `ef9eeb94`），我獨立覆核，唔係抄佢證據
- **改動範圍**（`git diff --stat`）：`api_server.py` +110/-31、`run.sh` +7、`tests/test_api.py` +167、`tests/test_wyoming.py` +11、`wyoming_sherpa_sensevoice.py` +17；**`README.md` 零改動**、`PLAN.md`／`REVIEW.md` 冇掂、版本維持 0.1.0

## 2.1 逐項修復覆核

| 項 | 結論 | 我親跑證據 |
|---|---|---|
| **S1** raw PCM ＋ form content-type 500 | ✅ 已修 | 去掉 `File(...)`，改 `read_wav_upload()` 先判 content-type（`api_server.py:139-162`）。實測 **urlencoded 有效音訊 → 200**（569ms，文字正確）、urlencoded 壞音訊 → 400、octet-stream → 200、multipart 缺 `file` 欄 → 400、**新能力** raw WAV body（冇 multipart）→ 200；容器內（我自建 `0.1.0-review2` image）重跑同一條 urlencoded → **200** |
| **S2** 極端 `sample_rate` 卡死／死亡 | ✅ 已修 | `MIN/MAX_SAMPLE_RATE = 8000/48000`（`:25-26`）＋ `MAX_AUDIO_SECONDS = 120`（`:28`），WAV 同 raw 共用 `_validate_sample_rate`／`_validate_duration`。實測：**`sample_rate=100` → 400 用 49ms**（原本 >30s hang）、**`sample_rate=1` → 400 用 38ms**（原本進程死）、7999／48001 → 400、8000／48000 → 200、WAV 4000Hz → 400、**WAV 121s → 400** `audio too long: 121.0s (max 120s)`、raw PCM 121s → 400；全部打完之後正常 WAV → 200、`/health` 200、**listener 仍然 ALIVE**；容器內 `rate=100` → 400 |
| S2 附加：lock 霸死防護 | ✅ 新增且有效 | `lock.acquire(timeout=ASR_LOCK_TIMEOUT)`（預設 60s）→ `ServerBusyError` → **503 `{"error":"server busy"}`**（`api_server.py:43`、`:232`、`:348`）。實測 `ASR_LOCK_TIMEOUT=1`：持鎖期間第二條請求 **1.01s 即 503**；119s 長請求本身 200（8.05s）完成；之後 `/health` 200、正常請求 200 |
| **N1** 冇 Transcribe ＋ override 分歧 | ✅ 已修 | `_transcribe_received` flag（`wyoming_sherpa_sensevoice.py:39`、`:86-89`），冇收過 Transcribe 就唔帶 language／override。**真模型複驗：邊緣位 override=None／`tc`／`sc` 三種全部 match=True**（原本 `tc` 分歧），**15 組正常路徑 15/15 維持逐字相同，TOTAL MISMATCHES: 0** |
| **N2** 死碼 `_opencc_converter` | ✅ 已刪 | diff 確認屬性同三次賦值全部移除，連 `opencc`／`select_opencc_converter` import 一齊清走；ruff 綠 |
| **N3** 先下載先驗 mode | ✅ 已修 | `run.sh:8-11` 提前驗 `SERVER_MODE`。實測：`SERVER_MODE=bogus` 空 model 目錄 → **即刻 `Unknown SERVER_MODE` exit 1、目錄 0 個檔（零下載）**（worktree 直跑）；容器實測用嘅係舊 image 所以仍會下載，已用 rebuild 確認係 image 未更新而唔係 code 冇修 |
| **N4** `emotion: null` | ✅ 維持現行為＋測試鎖定 | `README:142` 本來就寫明「冇 tag 時 `null`」；新增 `test_asr_emotion_true_without_tag_returns_null` 鎖定 |

## 2.2 第 2 輪我親跑嘅測試

```text
pytest                      → 140 passed, 1 warning in 34.11s（119 → +21 條）
ruff check .                → All checks passed!
mypy 3 個 source 檔          → Success: no issues found
新增測試抽查（15 條新 test）  → 全部對準修復點：urlencoded 200/400、極端 rate 400 且唔 block server、
                              過長 400、lock timeout 503 server busy、冇 Transcribe 忽略 override、
                              plain form field 400、raw WAV body 200、emotion null
真模型 regression            → 15/15 ＋ 邊緣位 3/3，總分歧 0
docker build（自建 review2）  → 成功；容器內 urlencoded 200／rate=100 400／WAV 200／uid=1000
secret 掃描（改動 5 檔）      → 零命中
```

## 2.3 收尾兩項（R1／R2）—— 已完成並核實 ✅

- **R1 — README 三處** ✅（`git diff README.md` 逐行核過）：
  1. `:132`／`:142` sample_rate 已改 **8000–48000 Hz**，全 repo `grep 384000` **零殘留**；`:118` WAV 同樣標明範圍
  2. **≤120s 上限**已補：`:118`、`:133`（WAV 同 PCM 共用）、`:120`／`:150` 錯誤碼表 `audio too long`
  3. **`ASR_LOCK_TIMEOUT`** env 行已補（`:164`，預設 60s、逾時 503 `server busy`），`:152` 503 錯誤碼表同步；另補 `:119` raw WAV body 支援、`:134`「urlencoded 都得，唔加 header 唔會再 500」
- **R2 — 版本 bump 0.1.0 → 0.1.1** ✅ 逐處核實：`pyproject.toml:3`、`api_server.py:20`（`APP_VERSION`）、`docker-compose.yml:4`、`README.md:10/26/39/63/81/87/216`＋行文 `v0.1.1`、`tests/test_api.py`／`tests/test_integration.py` 預期（integration 默認 image tag 亦改 `0.1.1`）；殘留 `0.1.0` 只喺 `PLAN.md`（基準文件，我唔掂）同本 REVIEW 第 1 輪記錄（應保留）
- **收尾輪我親跑**：`pytest` → **140 passed in 10.23s**（含 7 條 integration，跑嘅係新 `sherpa-sensevoice-api:0.1.1` image）、`ruff` 全綠、`mypy` 0 error；自建 `0.1.1` 容器實測 `/health` 回 **`"version":"0.1.1"`**、`/asr?emotion=true` 結果正確（測完即刪）；`docker images` 見 `0.1.1` 479MB 已留低（Coder 留俾我覆核，我冇掂走）
- **改動 9 檔**（`README.md`、`api_server.py`、`docker-compose.yml`、`pyproject.toml`、`run.sh`、3 個 tests、`wyoming_sherpa_sensevoice.py`）；`git status` 確認 **`PLAN.md`／`REVIEW.md` 冇被 Coder 掂**、零 commit／push／tag

## 2.4 第 2 輪未驗項

- amd64 image（本機只有 arm64）；CI（repo 按禁區冇 workflow）；真 Pi；其餘 4 條 benchmark 音檔（唔喺 repo）
- 我自建嘅 `0.1.0-review2` image 同測試容器已刪除，`sherpa-sensevoice-api:0.1.0`（CCode／compose 嗰個）冇掂

---

# 第 1 輪記錄（2026-12-21）：Phase 0–5 首輪 —— **FAIL**


## 一、一句話總結

PLAN Phase 0–5 同五條禁區基本全過（Wyoming 真模型 regression **15/15 逐字相同**、119 tests 全綠、Docker 四項全實測、零 secret／零 push／零 auto-push workflow），但 `POST /asr` 有兩個真 bug：一個會 **500**，另一個會令 **成個 STT 永久卡死而 `/health` 照樣回 200**。

---

## 二、嚴重問題

### S1 — raw PCM 用 form content-type 就 500（`RuntimeError: Stream consumed`）

- **檔案＋位置**：`api_server.py:244`（`file: Optional[UploadFile] = File(None, ...)`）＋ `api_server.py:265`（`raw_pcm = await request.body()`）
- **重現步驟**（curl **唔加** `-H`，即 curl 對 `--data-binary` 嘅預設 `Content-Type: application/x-www-form-urlencoded`）：

  ```bash
  curl -s -X POST 'http://127.0.0.1:8000/asr?format=pcm&sample_rate=16000' \
    --data-binary @audio.pcm
  # → HTTP 500 Internal Server Error
  ```

  server log 尾端：`File ".../starlette/requests.py", line 241, in stream / raise RuntimeError("Stream consumed")`，由 `api_server.py:265` 拋出。
- **對照實測**（同一條音訊、同一 server）：

  | Content-Type | 結果 |
  |---|---|
  | `application/octet-stream`（README 教嘅） | **200**，文字正確 |
  | 完全冇 header（`-H 'Content-Type:'`） | **200** |
  | `application/x-www-form-urlencoded`（curl 預設） | **500**（有效音訊同壞音訊一樣炸） |
- **點解係 bug**：FastAPI 睇到 endpoint 有 `File(...)` 參數，就會按 content-type 去解析 form；urlencoded 會先將 body 讀走，之後 `await request.body()` 再讀就拋 `RuntimeError: Stream consumed`。呢個 exception 唔係 `AudioFormatError`，所以冇被 `except` 捕捉，直接變 500 ＋ server log 堆疊。
- **點解測試捉唔到**：所有 PCM 測試都自己寫死 header（`tests/test_api.py:236`、`tests/test_api.py:311`），冇一條用 curl 預設 content-type。
- **影響**：README `:126-128` 嘅例子有加 header 所以 happy path 冇事；但任何 client 用 form content-type（Postman form 模式、HTML form、curl 忘記 `-H`）都會攞到 500 而唔係結果或 400。
- **修改方向**：喺 handler 最頂先讀一次 body（`raw = await request.body()`）再分流，之後全部 branch 用 `raw`；或者唔用 `File(None)`，改為只收 `Request` 自行判 content-type；最低限度 catch `RuntimeError` 返 400。補一條「urlencoded content-type」回歸測試。

### S2 — 極端 `sample_rate` 令 STT 永久卡死／進程死亡，而 `/health` 仍報 200

- **檔案＋位置**：`api_server.py:91-92`（`parse_raw_pcm` 放行 `sample_rate` 1–384000）＋ `api_server.py:70-71`（`parse_wav_bytes` 只驗 `> 0`）→ `sensevoice_engine.py:170`（`stream.accept_waveform`）→ sherpa-onnx resampler
- **重現步驟**（實測，2026-12-21）：

  ```bash
  # ① sample_rate=100：呢條請求本身 >30s 都未完（curl -m 8 得 000）
  curl -m 8 -o /dev/null -X POST \
    'http://127.0.0.1:8000/asr?format=pcm&sample_rate=100' \
    --data-binary @audio.pcm -H 'Content-Type: application/octet-stream'
  # ② 同一時間打正常 WAV /asr → 10s 超時（code 000）＝ lock 被霸住，全部 STT 排隊
  # ③ /health 仍然 200 → 監控以為服務健康，實際 STT 已死
  ```

  server log 停喺：`offline-stream.cc:174 Creating a resampler: in_sample_rate: 100 / output_sample_rate: 16000`。
- **另一形態（進程死亡）**：2026-12-18 實測 `sample_rate=1`，log 停喺 `in_sample_rate: 1` 之後**成個進程冇咗**（port 冇 listening、curl exit 7、health 連唔上）——resampler 要產生嘅輸出樣本數趨向天文數字，輕則 CPU 死轉、重則分配爆煲被系統殺。
- **點解係 bug**：`parse_raw_pcm` 嘅下限 1 Hz 根本冇意義，等於放行一條未認證請求去令服務 STT 瘫瘓；而且 `/health` 冇反映推理狀態，違背 PLAN 2.2「engine 例外 → 500 + log，server 唔死」嘅精神（hang 唔係 exception，catch 唔到）。
- **測試盲位**：`tests/test_api.py:129` 只測上限 400000 被拒，冇測下限／極端值。
- **修改方向**：`sample_rate` 收窄到現實範圍（建議 8000–48000，WAV 同 raw 同一套）；加音訊長度上限（`frames / rate` 有上限）同 request timeout，確保 lock 唔會被一條請求長期霸住；`/health` 可加「最近一次推理完成時間」俾監控見到真相。

---

## 三、建議優化（唔阻塞，但出街前最好處理）

### N1 — Wyoming 邊緣分歧：冇 Transcribe event ＋ `-tc` 時輸出唔同

- **檔案＋位置**：`wyoming_sherpa_sensevoice.py:46`（只喺 Transcribe 分支設 `_request_language`）對 `sensevoice_engine.py:126-128`（override `tc` 時冇 language 都會攞到 `OpenCC("s2t")`）
- **重現**：真模型腳本餵 AudioStart→Chunk→Stop **而唔發 Transcribe**，override=`tc`：
  - 上游原版 handler：輸出簡體（`呢几个字都表达唔到我想讲嘅意思`，即 flag 冇生效）
  - 新 handler：輸出繁體（`呢幾個字都表達唔到我想講嘅意思`）
  - override=None／`sc` 兩邊一致；**有 Transcribe event 時 15/15 組合逐字相同**（見第五節）
- **影響評估**：Wyoming 協議上 HA 一定先發 Transcribe，正常路徑掂唔到；只係「行為零變」喺呢個角落未做到 100%。
- **修改方向**：記錄「有冇收過 Transcribe event」，冇收過就唔帶 `language`／`chinese_script_override` 去 engine（同上游一樣唔轉換）。

### N2 — `self._opencc_converter` 係死碼

- **檔案＋位置**：`wyoming_sherpa_sensevoice.py:39`、`:50-58`（Transcribe 分支 set 咗，AudioStop 從來唔用，engine 自己再揀一次 converter）
- **影響**：純誤導後續維護者（以為 converter 喺 handler 度生效）。
- **修改方向**：刪走，淨係留 log 判斷。

### N3 — `run.sh` 先下載模型先驗 `SERVER_MODE`

- **檔案＋位置**：`run.sh:8-11`（下載區塊）先於 `:13`（mode 分流）
- **重現（實測）**：`docker run --rm -e SERVER_MODE=bogus ...` → 先落 226MB 模型，先至印 `Unknown SERVER_MODE='bogus'` 並 `exit 1`
- **修改方向**：將 mode 合法性檢查搬去最前，慳一次無謂下載。

### N4 — `?emotion=true` 冇情緒 tag 時回 `"emotion": null`

- **檔案＋位置**：`api_server.py:291`（`body["emotion"] = tag_info.get("emotion")`）
- **影響**：JSON 會出 `null`（實測本模型通常回 `NEUTRAL`，所以罕見）。
- **修改方向**：README 寫明可能為 `null`，或者冇 tag 就唔加欄位。

---

## 四、逐項驗收（PLAN Phase 0–5 ＋ 派工單禁區）

| # | 驗收項 | 結論 | 證據（我親跑） |
|---|---|---|---|
| 0.1/0.3 | 上游檔案齊、`pyproject` 0.1.0、README 保留 credit | ✓ | `ls`＋`grep`：`pyproject.toml:3`／`api_server.py:20`／`README.md:10`／`docker-compose.yml:4` 全 0.1.0；`LICENSE` 為 MIT Quintus Leung；README `:230-234` credit 齊 |
| 0.2 | 刪 auto-push workflow | ✓ | `.github` 不存在，全 repo `find` 冇 workflow 檔 |
| 1.1 | 抽共用 engine、Wyoming 改 import | ✓ | `wyoming_sherpa_sensevoice.py:15-21` import `sensevoice_engine`；讀 code 確認 |
| 1.2 | **regression 逐字相同** | ✓（另見 N1 邊緣位） | **真模型對跑**：上游原版 handler vs 新 handler，15 組語言／override **全部 match=True**（多過報告嘅 8 組）；`tests/test_wyoming.py` 另有 16 參數化條目用獨立 upstream reference |
| 1.3 | 模型實際大細更新 | ✓ | `ls -l model/model.int8.onnx` = **237,115,547 bytes**，同 PLAN／README／報告一致；`tokens.txt` 315,894 |
| 2.1 | `/asr` WAV＋raw PCM、`?emotion=true` 剝標籤前抽 tag | ✓ | 實測：WAV→`{"text":"呢幾個字都表達唔到我想講嘅意思","language":"yue"}`；`emotion=true`→加 `"emotion":"NEUTRAL"`；raw PCM 同結果。code 上 `sensevoice_engine.py:174-175` 先 `_result_tag_info` 後 `strip_tags`，次序啱 |
| 2.2 | 400／503／500 錯誤碼 | △（見 S1、S2） | 400 ×5 實測中：壞 RIFF、缺 `file` 欄、未知 format、stereo WAV、奇數長度 PCM（octet-stream 下）；503 實測中：壞 model path → `/health` 503 `status=error`、`/asr` 503 `{"error":"model not loaded"}`；500（engine 例外）由 `test_asr_engine_exception_returns_500_and_server_survives` 覆蓋。**但 S1 係唔該 500 而 500、S2 係 hang 冇碼** |
| 2.3 | `/health` 四欄位 | ✓ | `{"status":"ok","model_loaded":true,"mode":"api","version":"0.1.0"}` HTTP 200；載入中回 503 `status=loading`（log 實見） |
| 2.4 | Lock 串行並發 | ✓ | `test_two_concurrent_requests_are_serialized_by_lock` 過；`ASR_MAX_CONCURRENCY>1` 只 warn 係報告同 README 都寫明（v0.1.0 有意為之） |
| 2.5 | lint／型別 | ✓ | `ruff check` → All checks passed；`mypy` 3 檔 → Success: no issues |
| 3.1 | `run.sh` mode 切換 | ✓（另見 N3） | `SERVER_MODE=api` 容器、`SERVER_MODE=wyoming` 容器各自實測；bogus → `exit 1` |
| 3.2 | Dockerfile：非 root／EXPOSE／HEALTHCHECK | ✓ | `docker exec id` → `uid=1000(app) gid=1000(app)`；`docker inspect` healthcheck 字串同 Dockerfile 逐字一致（api 打 `/health`、wyoming TCP 10300），容器由 `starting` → **healthy**；`EXPOSE 8000 10300` |
| 3.3 | 模型持久化：重啟唔再下載 | ✓ | 空 volume 首啟：**下載 1 次**、16s 到 `/health` 200；`docker restart` 後 **2s** 回 200，log `Downloading model.int8.onnx` 次數維持 **1** |
| 3.4 | compose 範例起得 | ✓ | `docker compose up -d --build` → `/health` 200、`/asr?emotion=true` 正確、`/docs` 200 → `docker compose down` 清走 |
| 4.1 | unit tests ≥20 | ✓ | 全套 **119 passed**（112 unit ＋ 7 Docker integration）、1 warning 係上游 `wyoming/audio.py` audioop deprecation |
| 4.2 | integration：兩 mode 真模型 | ✓ | `pytest tests/test_integration.py -v` → **7 passed**（真容器、真模型、真粵語 transcript） |
| 4.3 | latency table | ✓（抽驗） | 我用 `bench/bench_latency.py` 跑 `yue.wav`（threads 4、warmup 2、repeats 10）：**mean 125.5ms、wall/音訊秒 0.0244**，對報告 Docker 數 **125.9ms／0.0245** 幾乎逐位；其餘 4 條音檔唔喺 repo（見未驗項） |
| 4.4 | RAM MB | ✓（同量級） | 我實測：容器閒置 `docker stats` **464.7–478.4 MiB**（報告 476.4）；12 條推理後 `VmHWM` **524,440 kB ≈ 512 MiB**；native bench peak RSS **610.8 MB**（報告容器 595.8 MiB，佢用 30.6s 長句 ×30 次，負載更大）——同一量級，口徑唔同已註明 |
| 4.5 | Pi 結論標明非 Pi | ✓ | README `:175`「Apple M1 Mac build 機，**非 Pi 數據**」、`:189`「估算，非實機量度」；報告 `:74/:87/:92` 同樣標明；結論「Pi 4 4GB 勉強／Pi 5 得／Pi 4 2GB 唔夠」三處一致 |
| 5.1 | README 警告＋env 表＋credit | ✓ | 頭版第 2 行「**警告：內網用，勿裸露公網。**」；env 表 `:156-164` 含 `SERVER_MODE`／`MODEL_REPO`／`MODEL_DIR`／`NUM_THREADS`／`ASR_MAX_CONCURRENCY`；`:230-234` credit；`:226` 明列冇認證／冇 TLS／冇 rate limit |
| 5.2 | 三樣交貨 | ✓ | 測試證據齊（我親跑）；Reviewer PASS 即本文件；Eric 批 push 未發生（正確地未發生） |
| 禁區1 | Wyoming 行為零變 | △ | 正常路徑 15/15 逐字相同；邊緣位見 N1 |
| 禁區2 | 冇 auto-push workflow | ✓ | 見 0.2 |
| 禁區3 | 零 push／tag／Release／Docker Hub／公網 port | ✓ | `git remote -v` 空、`git tag -l` 空、得 2 個本地 commit；`docker images` 只有本地 image、冇 push 痕跡；容器全部 bind `127.0.0.1` 或本機 port |
| 禁區4 | 零硬編碼 secret | ✓ | `grep -rniE "api[_-]?key|secret|password|token|private key"`（py/yml/toml/sh/md/Dockerfile）零真命中（命中全係 `tokens.txt`／`--tokens` 等路徑） |
| 禁區5 | OpenCC＋剝標籤照抄上游 | ✓ | `_OPENCC_CONVERTERS` 六項同上游逐字相同；`strip_tags` 係 `re.sub(r"<\|.*?\|>", "", text).strip()` 同上游一致；`select_opencc_converter` 三分支（tc→查表否則 `s2t`、sc→`t2s`、否則查表否則 None）同上游一致；`tests/helpers.py:143-167` 用**獨立**上游 reference（唔 import engine 表）做預期值；`download_model.py` 同上游 `diff` **IDENTICAL** |
| 版本 | 0.1.0 多處一致 | ✓ | `pyproject.toml:3`／`api_server.py:20`／`README.md:10`／`docker-compose.yml:4`；`test_app_version_matches_pyproject` 鎖住 |
| 報告數字 | image 479,151,685 bytes | ✓ | 我 2026-12-18 `docker inspect --format '{{.Size}}'` = **479151685**，逐位相符（21 號我嘅 compose build 重 tag 了，見第七節） |

---

## 五、我親跑過嘅命令同結果（摘要）

```text
pytest                      → 119 passed, 1 warning in 4.75s（112 unit + 7 integration）
pytest tests/test_integration.py -v → 7 passed
ruff check .                → All checks passed!
mypy（3 個 source 檔）        → Success: no issues found in 3 source files
真模型 regression 腳本        → 15/15 組合 upstream vs new 逐字相同（另 1 個邊緣位分歧 → N1）
curl /health /asr（WAV/PCM/emotion/docs）→ 200 ×6，結果文字逐字正確
curl 400 ×5（壞 RIFF／缺 file／format=mp3／stereo／奇數 PCM）→ 全 400 且 JSON 有 "error"
curl（壞 model path）         → /health 503 status=error、/asr 503 model not loaded
curl form content-type PCM   → 500 Stream consumed（S1）
curl sample_rate=100         → 請求 hang、正常請求被 lock 壁住、health 仍 200（S2）
docker run（api）＋ restart   → 首下載 1 次 16s；重啟 2s、下載次數仍 1；uid=1000；healthcheck healthy
docker run（wyoming）        → Describe 14 語言正確、Transcript 同 fixture 逐字相同
docker run SERVER_MODE=bogus → exit 1（但先落咗 226MB，N3）
docker compose up/down       → health 200、/asr 正確、/docs 200
bench/bench_latency.py       → yue.wav mean 125.5ms、wall/音訊秒 0.0244（報告 125.9／0.0245）
docker inspect image .Size   → 479151685（2026-12-18，同報告逐位）
grep secret 全 repo          → 零真命中
```

---

## 六、未驗項（如實標明）

- **其餘 4 條 benchmark 音檔**（`yue-0/13/1/6.wav`）唔喺 repo，只抽驗咗 `yue.wav` 一條；報告 table 其餘行未能逐位覆核。
- **500（engine 例外）**只由 unit test（`FakeEngine`）覆蓋，我冇喺真模型上人為製造 engine 例外。
- **amd64／多架構**：本機只有 arm64 image，未驗。
- **真 Pi 實測**：報告同 README 都標明係估算／非 Pi，我冇 Pi 機可驗（屬正常未驗）。
- **push 後嘅 GitHub／CI**：呢個 repo 冇 workflow（按禁區刪除），冇 CI 可審；push／tag／Release 屬 Phase 6，未獲批准，正確地未執行。
- **人耳聽感**：只驗文字輸出逐字正確，冇做聽感評估（呢個係 STT，無關聽感；但模型辨識質素只覆核咗 fixture 一句）。

---

## 七、審查期間環境變動（披露）

- 我起過嘅測試容器（`sherpa-rev2`、`sherpa-rev-wyo`、`sherpa-rev-persist`）**已全部刪除**；本地測試 server 進程已全部 kill，審查用 port 全部釋放。
- **`docker compose up --build`（3.4 驗收）重新 build 咗本地 tag** `sherpa-sensevoice-api:0.1.0`：ID 由報告嘅 `90c8d0f7e0c2` 變成 `a8cac715f960`（+54,428 bytes，多咗 compose labels）；新 image 已實測 `/health`、`/asr`、`/docs` 全通。**報告引用嘅舊 image ID 已唔喺度**，如要對 ID 請知悉。
- CCode 留低嘅 `sherpa-test`／`sherpa-wyo` 容器引用嘅 image `11c0a7882423` **已唔喺 image store**（應係被重 build 覆蓋時 force-rm），兩個容器而家係**重啟唔到嘅殭屍**（`Exited (255)`）；我冇掂佢哋，建議交 CCode／Manager 清理。
- 其他人嘅 `canto-api-final`、`a8test`、buildkit 容器**冇掂過**；repo 內除 `REVIEW.md` 外**零改動**（`git status` 乾淨）；零 commit／push／tag。
