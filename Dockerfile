FROM python:3.11-slim-bookworm

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Create non-root user (uid 1000) so /app/model is writable without chmod 777
RUN groupadd --gid 1000 app \
    && useradd --uid 1000 --gid 1000 --create-home --shell /usr/sbin/nologin app

# Install Python dependencies
# Use --no-cache-dir to keep image small
RUN pip install --no-cache-dir \
    numpy \
    sherpa-onnx \
    wyoming \
    huggingface_hub \
    opencc-python-reimplemented \
    fastapi \
    uvicorn \
    python-multipart

# Copy application files
COPY sensevoice_engine.py .
COPY wyoming_sherpa_sensevoice.py .
COPY api_server.py .
COPY download_model.py .
COPY run.sh .

# Ensure run.sh is executable and model directory is owned by the non-root user
RUN chmod +x run.sh \
    && mkdir -p /app/model \
    && chown -R app:app /app

USER app

# Expose HTTP API (OpenAI-compatible + /asr) and Wyoming ports
EXPOSE 2068 10300

# Default environment variables
ENV MODEL_REPO="csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09"
ENV MODEL_DIR="/app/model"
ENV NUM_THREADS=4
ENV SERVER_MODE="all"
ENV API_PORT=2068
ENV ASR_MAX_CONCURRENCY=1

HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD if [ "${SERVER_MODE:-all}" = "wyoming" ]; then \
            python3 -c "import socket; s=socket.create_connection(('127.0.0.1', 10300), 3); s.close()"; \
        else \
            python3 -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('API_PORT', '2068'), timeout=3)"; \
        fi

# Run the server
CMD ["./run.sh"]
