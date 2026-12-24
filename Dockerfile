FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.11.28 /uv /usr/local/bin/uv
WORKDIR /srv
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache

FROM python:3.12-slim
WORKDIR /srv
ENV PATH="/srv/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
COPY --from=build /srv/.venv .venv
COPY alembic.ini ./
COPY migrations/ migrations/
COPY app/ app/
COPY docker/start.sh docker/start.sh
USER 10001:10001
EXPOSE 8000
CMD ["sh", "docker/start.sh"]
