# PLAN：sherpa-sensevoice-api — Sherpa SenseVoice 粵語 STT → HTTP API server

> **狀態：待 Eric 拍板（未批准唔開工）**
> 撰寫：Planner 策劃師（2026-12-18）｜規格卡：`/Users/ericpoondsi/OpenBot/Shared/spec-sherpa-sensevoice-api.md`
> 版本起點：`0.1.0`（用戶持久規則：任何改動同步 bump version + tag，Docker image tag 跟版本）

---

## 一、目標一句話

將上游 `quintusl/docker-wyoming-sherpa-sensevoice`（MIT）複製成新專案，**加一個** OpenAPI 風格 HTTP 入口（`POST /asr`：音訊入 → 繁中 JSON 出），原 Wyoming 入口原封保留做後備；俾任何 client（唔限 Home Assistant）都能夠 call 廣東話語音辨識。

## 二、上游核實摘要（Planner 已讀上游 main branch 實際代碼，2026-12-18）

| 事實 | 來源檔 | 對 PLAN 嘅意義 |
|---|---|---|
| Engine 核心 = `sherpa_onnx.OfflineRecognizer.from_sense_voice(model, tokens, num_threads, use_itn, debug)`；音訊 `int16 bytes → np.frombuffer → /32768.0 float32 → stream.accept_waveform(sample_rate, waveform) → decode_stream → stream.result.text` | `wyoming_sherpa_sensevoice.py` L60–75、L150–160 | 抽成一個共用 module，兩個入口（Wyoming／HTTP）同一條 engine path |
| 剝標籤 = `re.sub(r'<\|.*?\|>', '', text).strip()`；OpenCC 對照表：`zh-tw→s2twp`、`zh-hant→s2t`、`zh-hk→s2hk`、`yue→s2hk`、`yue-hk→s2hk`、`yue-hant→s2t`；另有 `-tc`／`-sc` 全域覆寫 | 同上 L28–38、L78–80 | **照抄唔重寫**，搬入共用 module；emotion 模式要喺剝標籤「之前」先抽 tag |
| 模型 = HF `csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09`，下載 `model.int8.onnx` + `tokens.txt` 兩個檔到 `/app/model`（規格卡標約 700MB；**2026-12-18 實測：`model.int8.onnx` 237,115,547 bytes ≈ 226.1 MiB、`tokens.txt` 315,894 bytes**） | `download_model.py`、`Dockerfile` | 下載機制原封保留，volume 持久化 |
| 上游 image：`python:3.11-slim-bookworm` + `libgomp1` + pip `numpy sherpa-onnx wyoming huggingface_hub opencc-python-reimplemented`；`/app/model` `chmod 777`；port 10300 | `Dockerfile` | 跟用但修正 777（改非 root owner）；API 加 FastAPI/uvicorn |
| ⚠️ 上游 `.github/workflows/docker-publish.yml` 會喺 push main／tag `v*` 時**自動 build + push Docker image** | `.github/workflows/` | **新 repo 必須刪除或停用此 workflow**，否則違反「零自動 push／推 Docker Hub」禁區 |
| MIT License，Copyright (c) 2026 Quintus Leung | `LICENSE` | 保留 LICENSE + README 註明上游出處；SenseVoice/sherpa-onnx attribution 照上游保留 |

## 三、目錄結構（新專案 `/Users/ericpoondsi/Projects/sherpa-sensevoice-api`）

```
sherpa-sensevoice-api/
├── LICENSE                    # MIT（上游原封保留）
├── README.md                  # 改寫：API 用法 + 內網警告 + 上游 credit
├── docker-compose.yml         # 新增範例
├── Dockerfile                 # 修改：SERVER_MODE 切換、port 8000、非 root
├── .dockerignore              # 上游保留
├── pyproject.toml             # 新增：版本 0.1.0 + 依賴清單
├── sensevoice_engine.py       # 新增：engine 共用核心（由 wyoming 檔抽出）
├── wyoming_sherpa_sensevoice.py  # 上游保留，改行共用 engine（行為零變）
├── api_server.py              # 新增：FastAPI 入口
├── download_model.py          # 上游原封保留
├── run.sh                     # 修改：按 SERVER_MODE 揀入口
├── bench/                     # 新增：latency / RAM 量測 script
└── tests/                     # 新增：unit + integration
```

## 四、已定／default 決定（規格卡已拍板或 Planner 按 default 行，唔再問）

| # | 決定 | 理由 |
|---|---|---|
| D1 | 新獨立專案，fork／複製上游代碼起底，唔動上游 repo | 規格卡拍板 |
| D2 | Wyoming 入口**零刪改行為**，只改為呼叫共用 engine module；API 係加法 | 規格卡禁區 |
| D3 | OpenCC 繁化 + 剝 `<|...|>` 標籤邏輯照抄上游，唔重寫 | 規格卡明文 |
| D4 | 模型下載機制照上游（HF hub 兩個檔 → `/app/model`），volume mount 持久化，重啟唔再下載 | 規格卡拍板 |
| D5 | API port 8000；Wyoming port 照上游 10300 | 規格卡拍板 |
| D6 | bind `0.0.0.0`、不加認證；README 頭版紅字警告「內網用，唔好裸露公網」 | 規格卡拍板 |
| D7 | FastAPI + uvicorn（輕量、自帶 OpenAPI docs `/docs`） | 規格卡授權「FastAPI 或同等」 |
| D8 | 版本 `0.1.0` 起；git／Docker 出街屬後期 phase，**未獲 Eric 批准零執行** | 規格卡 + 持久規則 |
| D9 | 新 repo 刪除上游 docker-publish workflow | 防自動 push（見二） |
| D10 | 容器非 root（model dir owner 改 uid 1000，取代上游 chmod 777） | 安全慣例，對齊小隊其他專案 |
| D11 | `?emotion=true` 實作：喺剝標籤**前**先抽 SenseVoice 情緒 tag（`HAPPY/SAD/ANGRY/NEUTRAL/FEARFUL/DISGUSTED/SURPRISED`），language 欄位由結果入面語言 tag（`yue/zh/en/ja/ko`）抽，抽唔到就回 `und`；預設 `false` | 規格卡範圍 1 |
| D12 | `/health` 回 `{"status","model_loaded","mode","version"}`；模型未載入回 HTTP 503 | 規格卡範圍 1 |

## 五、待 Eric 拍板選項（開工前答，唔答就跟「建議」行）

| # | 問題 | 選項 | 建議 |
|---|---|---|---|
| Q1 | `/asr` 收音訊格式範圍？ | (a) 淨收 WAV（multipart `file=` 欄位）；(b) WAV + raw PCM 16k/16-bit/mono（raw body + `?format=pcm`） | **(b)**：規格卡兩種都提咗，WAV 用 stdlib `wave` 解析（零新依賴）；WAV 取樣率非 16k 時照上游做法將原 rate 餵 `accept_waveform` 由 engine 內部處理 |
| Q2 | 並發策略？ | (a) 單 engine + `threading.Lock` 串行排隊；(b) 多 recognizer instance 並行 | **(a)**：sherpa recognizer 非設計做 multi-instance 共享 weights；串行延遲可預測，RAM 慳；env `ASR_MAX_CONCURRENCY=1` 留調整位 |
| Q3 | latency／RAM 量測基準機？ | Eric 目標機係邊部（Pi 幾多 GB？x86？） | 數據喺目標機量先有意義；量唔到就喺 build 機量並標明「非 Pi 數據」 |
| Q4 | 出街 GitHub repo 名？ | （後期 phase 先用）建議 `Wereling1992/sherpa-sensevoice-api` | 純確認，唔影響開工 |

## 六、Phase 分解（逐步 + 驗收條件）

### Phase 0：專案建立（半天內）
| Step | 動作 | 驗收 |
|---|---|---|
| 0.1 | 建目錄，複製上游 main 全部檔案（唔 fork 留 remote，避免誤 push 回上游） | `git log` 乾淨；上游檔案齊 |
| 0.2 | 刪 `.github/workflows/docker-publish.yml`；加 `.gitignore`（model/、__pycache__） | 目錄無 auto-push workflow |
| 0.3 | `pyproject.toml` 版本 `0.1.0`；README 保留上游 credit 段落 | 檔案存在、版本號正確 |

### Phase 1：Engine 共用模組重構（行為零變）
| Step | 動作 | 驗收 |
|---|---|---|
| 1.1 | 由 `wyoming_sherpa_sensevoice.py` 抽出 `sensevoice_engine.py`：載入 recognizer（`from_sense_voice`）、`transcribe(pcm_int16_bytes, sample_rate) -> (text, tags)`、OpenCC 對照表、剝標籤、tag 抽取（情緒／語言） | Wyoming 檔改為 import 共用 module，功能完全一樣 |
| 1.2 | Regression 驗證：同一個 WAV 餵舊邏輯（副本）同新 module，輸出文字逐字相同 | diff = 空；手動跑一次 Wyoming server `describe` + 合成測試通過 |
| 1.3 | 實際量度 `model.int8.onnx` 檔案大細，更新 README/PLAN 數字（規格卡 700MB 係約數） | 數字有實測來源 |

### Phase 2：`api_server.py`（FastAPI）
| Step | 動作 | 驗收 |
|---|---|---|
| 2.1 | `POST /asr`：收 WAV（multipart `file=`）或 raw PCM（raw body + `?format=pcm&sample_rate=16000`，Q1 拍板為準）；int16 PCM → float32 照上游做法 → engine；回 `{"text","language"}`；`?emotion=true` 加 `"emotion"` 欄位 | curl WAV 回正確繁中、無 `<|yue|>` 類標籤；`emotion=true` 回到 tag |
| 2.2 | 錯誤處理：唔合法音訊 → 400 + `{"error"}`；模型未載入 → 503；engine 例外 → 500 + log，server 唔死 | 三種錯誤 case 測試通過 |
| 2.3 | `GET /health`：`{"status":"ok","model_loaded":true,"mode":"api","version":"0.1.0"}`，未載入 503 | curl 驗證 |
| 2.4 | 並發：Lock 串行（Q2）；啟動時非同步載入模型，`/health` 反映載入中 | 兩個同時 request 排隊完成、順序正確 |
| 2.5 | 靜態型別 + lint（同小隊慣例） | 無 error |

### Phase 3：Docker + 入口切換
| Step | 動作 | 驗收 |
|---|---|---|
| 3.1 | `run.sh`：讀 `SERVER_MODE`（`api` 預設／`wyoming`），分別 exec `api_server.py` 或原 Wyoming 指令（旗數照舊：`--use-itn`、`-tc`/`-sc` 等 env 傳遞） | 兩種 mode 都起得 |
| 3.2 | `Dockerfile`：上游基底 + `fastapi uvicorn`；model dir 非 root（uid 1000）；`EXPOSE 8000 10300`；`HEALTHCHECK` 打 `/health`（api mode）或 TCP ping 10300（wyoming mode） | `docker build` 成功 |
| 3.3 | 模型持久化驗證：第一次起容器下載模型 → `docker restart` → log 無再下載、即刻 serve | 重啟後 `/health` < 10 秒回 ok |
| 3.4 | `docker-compose.yml` 範例（volume `./model:/app/model`、`SERVER_MODE=api`、ports） | compose up 一次過起得 |

### Phase 4：測試 + 實測數據（Eric 關心嘅部分）
| Step | 動作 | 驗收 |
|---|---|---|
| 4.1 | Unit tests（pytest）：剝標籤 regex、OpenCC 對照表 mapping、int16→float32 轉換、tag 抽取（情緒／語言）、`/asr` 錯誤路徑（engine mock，唔使真模型） | 全綠；測試數對齊小隊慣例量級（≥20 條） |
| 4.2 | Integration tests：真模型起 container → Wyoming mode regression（`describe` + 送音訊收 transcript）→ API mode curl 廣東話 WAV | 兩個 mode 都 PASS |
| 4.3 | Latency benchmark：`bench/bench_latency.py`，N 條真實長度音訊 × M 次重複，量「每秒音訊辨識耗時」（wall time / 音訊秒數），`NUM_THREADS` 4 跟上游 | 報告有 table：平均／p95 |
| 4.4 | RAM 量測：container RSS（`docker stats` / psutil）載入後 + 推理峰值 | 報告有 MB 數字 |
| 4.5 | Pi 可行性結論：據 4.3/4.4 數據寫一段判斷（目標機係 Pi 就實機量，唔係就標明估算） | 有明確「得／唔得／勉強」結論 |

### Phase 5：文件 + 交貨（發佈零執行）
| Step | 動作 | 驗收 |
|---|---|---|
| 5.1 | README 改寫：API curl 例子、env 表（`SERVER_MODE`/`MODEL_REPO`/`NUM_THREADS`/`ASR_MAX_CONCURRENCY`）、HA Wyoming 用法照舊、**「內網用，勿裸露公網」紅字警告**、上游 + SenseVoice + sherpa-onnx credit | 齊全 |
| 5.2 | 全套驗收對照規格卡三樣：Reviewer PASS → Eric 批 push（另行批准）→ commit／測試證據報告 | 三樣齊先算交貨 |

### Phase 6（後期，**未獲批准零執行**）
- git init 後所有 commit 留本地；push GitHub、開 tag `v0.1.0`、推 Docker Hub、multi-arch build：全部等 Eric 明確批准，屆時 git 交 GitHub 發佈員、image 交 Docker 發佈員（小隊分工）。

## 七、非目標（今次唔做）

- 唔刪改 Wyoming 入口行為；唔做 API 認證／TLS；唔做串流／partial results（整句入整句出）
- 唔換模型、唔做 GPU、唔做多模型選擇；唔動 `wyoming-voca`／`wyoming-canto-tts`／其他 repo
- 唔自動 push／tag／Release／Docker Hub；唔開公網 port forwarding；唔硬編碼任何 secret

## 八、風險與留意位

1. **上游 workflow 自動 push**：複製後必須即刻刪（Phase 0.2），否則一 push 就出街。
2. **模型大細與 RAM**：規格卡 700MB 係約數；int8 推理峰值 RAM 估算約 1–1.5GB（未實測），Pi 4 4GB 版勉強、2GB 版大概率唔夠——以 Phase 4 實測為準，唔落結論喺拍板前。
3. **`/asr` 並發**：單 lock 串行下，長音訊會阻塞後續 request；內網單用戶場景可接受，`ASR_MAX_CONCURRENCY` 留升級位。
4. **WAV 解析範圍**：stdlib `wave` 只食 PCM WAV；非 PCM（float32/24-bit/壓縮）v1 回 400 並寫明，唔靜靜雞炸。
