FROM ghcr.io/astral-sh/uv:0.10.0 AS uv
FROM python:3.12-slim
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_NO_CACHE=1 PYTHONDONTWRITEBYTECODE=1 PATH="/app/.venv/bin:$PATH"
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --extra mcp --no-dev --no-install-project && mkdir /data && chown 10001 /data
COPY --chown=10001:10001 casework casework
ENV DB=/data/parcel.sqlite
USER 10001
CMD ["uvicorn","casework.app:app","--host","0.0.0.0","--port","8000","--no-access-log","--no-proxy-headers"]
