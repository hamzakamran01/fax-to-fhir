# syntax=docker/dockerfile:1.7
# Dataset generator: faxfhir-eval with the render extra (WeasyPrint needs Pango).
# Build and run through the justfile: `just data-render` (mounts ./data).

FROM python:3.12.16-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv
# Pango/HarfBuzz for WeasyPrint; DejaVu and Liberation are the fonts the layouts name.
# libgl1 and libglib2.0-0 are runtime libraries of opencv-python (used by Augraphy).
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
        libgl1 libglib2.0-0 \
        fonts-dejavu-core fonts-liberation \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app

FROM base AS build
COPY pyproject.toml uv.lock ./
COPY packages ./packages
COPY apps/api ./apps/api
COPY apps/worker ./apps/worker
COPY apps/mcp ./apps/mcp
COPY evals ./evals
# Own cache id: never contends with the app images' uv cache lock.
RUN --mount=type=cache,id=uv-generator,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --package faxfhir-evals --extra render

FROM base AS runtime
ENV PATH="/app/.venv/bin:${PATH}"
RUN groupadd --system app && useradd --system --gid app --create-home app
COPY --from=build --chown=app:app /app/.venv /app/.venv
USER app
WORKDIR /work
ENTRYPOINT ["faxfhir-eval"]
