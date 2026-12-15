FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.10.4 /uv /bin/uv
ENV UV_PYTHON_DOWNLOADS=0 UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH"
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY app ./app
COPY simulators ./simulators
COPY migrations ./migrations
COPY alembic.ini ./
COPY demo ./demo
RUN useradd --system --uid 10001 appuser && mkdir -p /app/demo-state /app/simulator-data && chown -R appuser /app/demo-state /app/simulator-data
USER appuser
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
