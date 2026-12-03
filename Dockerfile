FROM python:3.11.11-slim-bookworm
WORKDIR /app
COPY src/ ./src/
COPY data/ ./data/
ENV PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["python", "-m", "portfolio_os.cli", "--output", "/app/artifacts"]

