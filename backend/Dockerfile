FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.txt
RUN useradd --system --uid 10001 qualiguard

# Operator step: the only image that contains migrations.
FROM base AS migrate
COPY alembic.ini .
COPY migrations migrations
COPY src src
USER qualiguard
CMD ["python", "-m", "qualiguard.ops.bootstrap"]

FROM base AS test
COPY requirements-dev.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements-dev.txt
COPY . .
USER qualiguard
CMD ["sh", "-c", "ruff check --no-cache . && pytest"]

# The private tool service. Deployed separately from the API.
FROM base AS mcp
COPY src src
USER qualiguard
CMD ["sh", "-c", "exec uvicorn qualiguard.mcp_service.app:create_app --factory --host 0.0.0.0 --port ${PORT:-8001}"]

# Last, so a plain `docker build` produces the runtime image.
FROM base AS api
COPY src src
USER qualiguard
CMD ["sh", "-c", "exec uvicorn qualiguard.api.app:create_app --factory --host 0.0.0.0 --port ${PORT:-8000}"]
