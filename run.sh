#!/bin/bash
set -e

MODEL_REPO=${MODEL_REPO:-"csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09"}
MODEL_DIR="${MODEL_DIR:-/app/model}"
SERVER_MODE="${SERVER_MODE:-all}"
API_PORT="${API_PORT:-2068}"
WYOMING_PORT="${WYOMING_PORT:-10300}"

if [ "$SERVER_MODE" != "all" ] && [ "$SERVER_MODE" != "api" ] && [ "$SERVER_MODE" != "wyoming" ]; then
    echo "Unknown SERVER_MODE='$SERVER_MODE' (expected 'all', 'api' or 'wyoming')" >&2
    exit 1
fi

is_truthy() {
    case "$(printf '%s' "${1:-}" | tr '[:upper:]' '[:lower:]')" in
        true|1) return 0 ;;
        *) return 1 ;;
    esac
}

if [ ! -f "$MODEL_DIR/model.int8.onnx" ]; then
    echo "Model not found. Downloading from $MODEL_REPO..."
    python3 download_model.py --repo "$MODEL_REPO" --out "$MODEL_DIR"
fi

if [ "$SERVER_MODE" = "all" ] || [ "$SERVER_MODE" = "api" ]; then
    echo "Starting Sherpa-ONNX SenseVoice server (SERVER_MODE=$SERVER_MODE, API port $API_PORT)..."
    exec python3 api_server.py \
        --model "$MODEL_DIR/model.int8.onnx" \
        --tokens "$MODEL_DIR/tokens.txt" \
        --host "${API_HOST:-0.0.0.0}" \
        --port "$API_PORT" \
        --server-mode "$SERVER_MODE" \
        --wyoming-uri "tcp://0.0.0.0:${WYOMING_PORT}" \
        --num-threads "${NUM_THREADS:-4}" \
        --use-itn
else
    CHINESE_SCRIPT_FLAG=""
    if is_truthy "${TRADITIONAL_CHINESE:-}"; then
        CHINESE_SCRIPT_FLAG="--traditional-chinese"
    elif is_truthy "${SIMPLIFIED_CHINESE:-}"; then
        CHINESE_SCRIPT_FLAG="--simplified-chinese"
    fi

    echo "Starting Wyoming Sherpa-ONNX SenseVoice server..."
    exec python3 wyoming_sherpa_sensevoice.py \
        --model "$MODEL_DIR/model.int8.onnx" \
        --tokens "$MODEL_DIR/tokens.txt" \
        --uri "tcp://0.0.0.0:${WYOMING_PORT}" \
        --num-threads "${NUM_THREADS:-4}" \
        --use-itn \
        $CHINESE_SCRIPT_FLAG
fi
