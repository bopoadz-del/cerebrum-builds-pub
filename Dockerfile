FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HANDY_DATA_DIR=/data \
    HANDY_TIMEZONE=Asia/Dubai

WORKDIR /app

COPY factory_stamped ./factory_stamped
COPY requirements.txt ./
RUN pip install --no-cache-dir -c factory_stamped/constraints.txt -r requirements.txt

COPY app ./app
COPY scripts ./scripts
COPY README.md ./

RUN chmod +x scripts/entrypoint.sh scripts/deploy.sh && mkdir -p /data

EXPOSE 8000

ENTRYPOINT ["sh", "scripts/entrypoint.sh"]
