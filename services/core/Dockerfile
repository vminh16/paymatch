FROM python:3.12-slim

WORKDIR /app

COPY --from=ghcr.io/astral-sh/uv:0.6 /uv /usr/local/bin/uv

COPY packages/contracts-py /app/packages/contracts-py
COPY packages/paymatch-hashing /app/packages/paymatch-hashing
COPY services/core/pyproject.toml /app/services/core/pyproject.toml
COPY services/core/migrations /app/services/core/migrations
COPY services/core/src /app/services/core/src
COPY plugins/bots /app/plugins/bots
COPY services/agent-runtime/prompts /app/services/agent-runtime/prompts
COPY services/sim-world/data/demo /app/services/sim-world/data/demo

# Editable install: migrations/ are found relative to the source tree.
RUN uv pip install --system --no-cache --no-sources /app/packages/contracts-py /app/packages/paymatch-hashing -e /app/services/core

ENV CORE_SEED_DIR=/app/services/sim-world/data/demo/core_seed

EXPOSE 8001 8002 8003

CMD ["python", "-m", "core.entrypoints.merchant_api"]
