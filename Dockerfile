FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends poppler-utils \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md ./
COPY ledgerbridge ./ledgerbridge

ENV LEDGERBRIDGE_DB=/data/ledgerbridge.sqlite3
ENV LEDGERBRIDGE_HOST=0.0.0.0
ENV LEDGERBRIDGE_PORT=8080

RUN mkdir -p /data
EXPOSE 8080

CMD ["python3", "-m", "ledgerbridge", "serve", "--host", "0.0.0.0", "--port", "8080"]
