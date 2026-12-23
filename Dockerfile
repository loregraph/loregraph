FROM node:24-bookworm-slim AS explorer
WORKDIR /build
COPY web/explorer/package*.json ./
RUN npm ci
COPY web/explorer/ ./
RUN npm run build:assets

FROM python:3.13-slim-bookworm AS python-build
COPY --from=ghcr.io/astral-sh/uv:0.9.21 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE hatch_build.py compose.yaml ./
RUN uv sync --locked --no-dev --extra web --no-install-project
COPY src/ src/
COPY skills/ skills/
COPY --from=explorer /build/dist /build/dist
RUN LOREGRAPH_BUILD_EXPLORER_DIST=/build/dist uv sync --locked --no-dev --extra web --no-editable

FROM python:3.13-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 loregraph \
    && install -d -o loregraph -g loregraph /var/cache/loregraph
WORKDIR /app
COPY --from=python-build /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:${PATH}" LOREGRAPH_EMBEDDING_CACHE=/var/cache/loregraph
USER loregraph
CMD ["loregraph", "auth", "serve", "--host", "0.0.0.0"]
