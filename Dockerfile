FROM python:3.11.11-slim-bookworm@sha256:081075da77b2b55c23c088251026fb69a7b2bf92471e491ff5fd75c192fd38e5 AS dependencies
COPY requirements.lock /tmp/requirements.lock
RUN python -m pip install --disable-pip-version-check --no-cache-dir --only-binary=:all: \
    --require-hashes --no-deps --target /opt/dependencies -r /tmp/requirements.lock

FROM python:3.11.11-slim-bookworm@sha256:081075da77b2b55c23c088251026fb69a7b2bf92471e491ff5fd75c192fd38e5
WORKDIR /app
COPY src/ ./src/
COPY data/ ./data/
COPY --from=dependencies /opt/dependencies /opt/dependencies
ENV PYTHONPATH=/app/src:/opt/dependencies PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1
ENTRYPOINT ["python", "-m", "portfolio_os.cli", "--output", "/app/artifacts"]
