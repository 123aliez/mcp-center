# GrokSearch：carroxaitech/grok-search-mcp（stdio）+ wrapper.py 转 streamable HTTP，钉 commit SHA
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

# GitHub 不可达环境：docker build --build-arg HTTPS_PROXY=...
ARG HTTPS_PROXY=""
ENV HTTPS_PROXY=${HTTPS_PROXY}

RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# 升级时改此 SHA 并打新 tag；wrapper 依赖上游 server.load_config 等内部名，升级须复测
RUN uv pip install --system --no-cache \
    "mcp==1.30.0" \
    "git+https://github.com/carroxaitech/grok-search-mcp@ae2b1ab683af899646462a76fb3be21ff9d372bd"

ENV GROK_CONFIG_FILE=/app/data/config.json \
    HOME=/home/appuser

RUN useradd -m -u 1000 appuser \
    && mkdir -p /app/data \
    && chown -R 1000:1000 /app/data
COPY wrapper.py /app/wrapper.py
USER appuser

EXPOSE 8321
HEALTHCHECK --interval=60s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8321/healthz',timeout=3)" || exit 1

CMD ["python", "/app/wrapper.py"]
