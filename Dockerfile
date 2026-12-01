# --- console
FROM node:20-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# --- API
FROM python:3.11-slim
COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app

# Dependencies first, so that code changes do not reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project --extra anthropic --extra openai

# The package is installed editable: settings find config/ and data/ relative to the project root.
COPY src/ src/
COPY config/ config/
COPY data/ data/
RUN uv sync --locked --extra anthropic --extra openai
COPY --from=web /web/dist web/dist

# Only the database folder is writable for the service user.
RUN useradd --system --no-create-home autoresolve && mkdir var && chown autoresolve var
USER autoresolve
VOLUME /app/var
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD ["/app/.venv/bin/python", "-c", "import urllib.request as r; r.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"]
CMD ["/app/.venv/bin/uvicorn", "--factory", "autoresolve.api.app:create_app", "--host", "0.0.0.0", "--port", "8000"]
