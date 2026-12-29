ARG PYTHON_IMAGE=docker.m.daocloud.io/library/python:3.12-slim

FROM ${PYTHON_IMAGE} AS runtime
WORKDIR /app
ARG PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple
ENV UV_DEFAULT_INDEX="${PIP_INDEX_URL}" \
    UV_INDEX_URL="${PIP_INDEX_URL}" \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    FORGE_HOST=0.0.0.0 \
    FORGE_PORT=8000 \
    FORGE_DATA_DIR=/data

RUN pip install --no-cache-dir -i "${PIP_INDEX_URL}" uv

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src/ ./src/
RUN uv sync --frozen --no-dev

COPY agents/ ./agents/
COPY skills/ ./skills/
COPY mcp.yaml ./mcp.yaml
COPY examples/sample_mcp.py ./examples/sample_mcp.py
# 前端静态产物由宿主机 `npm --prefix console run build` 生成
COPY console/dist ./console/dist

RUN mkdir -p /data
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD ["/app/.venv/bin/python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/docs', timeout=3)"]

CMD ["/app/.venv/bin/python", "-m", "forge_app"]
