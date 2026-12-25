FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
COPY factory_stamped ./factory_stamped
RUN pip install --no-cache-dir -c factory_stamped/constraints.txt -r requirements.txt

COPY app ./app
COPY vendor ./vendor
COPY scripts ./scripts
COPY deploy ./deploy
COPY README.md .env.example ./

RUN chmod +x scripts/entrypoint.sh scripts/deploy.sh

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DATA_DIR=/app/data

RUN mkdir -p /app/data

EXPOSE 8000
VOLUME ["/app/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8000/health || exit 1

ENTRYPOINT ["/bin/sh", "scripts/entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
