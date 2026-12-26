FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/data
WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
COPY factory_stamped/ ./factory_stamped/
RUN pip install --no-cache-dir -c factory_stamped/constraints.txt -r requirements.txt

COPY app/ ./app/
COPY vendor/ ./vendor/
COPY scripts/ ./scripts/
COPY README.md .env.example ./

RUN chmod +x scripts/*.sh && mkdir -p /data

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import json,sys,urllib.request; r=urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4); d=json.loads(r.read()); sys.exit(0 if d.get('status')=='healthy' else 1)"

ENTRYPOINT ["uvicorn"]
CMD ["app.main:app", "--host", "0.0.0.0", "--port", "8000"]
