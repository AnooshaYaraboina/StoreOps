# One image for the gateway, the 6 agents and the 6 MCP servers; the command differs per service.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.9.5 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --extra postgres --no-install-project
COPY storeops ./storeops
COPY evals ./evals
ENV PATH="/app/.venv/bin:$PATH" STOREOPS_BIND_HOST=0.0.0.0 STOREOPS_DATA_DIR=/data
RUN useradd -m storeops && mkdir -p /data && chown storeops /data
USER storeops
