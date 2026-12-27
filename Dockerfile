FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data

WORKDIR /app

COPY requirements.txt ./
COPY factory_stamped/ ./factory_stamped/
RUN python -m pip install --no-cache-dir --only-binary=:all: -c factory_stamped/constraints.txt -r requirements.txt

COPY app/ ./app/
COPY tests/ ./tests/
COPY vendor/store/ ./vendor/store/
COPY vendor/blocks/ ./vendor/blocks/
COPY scripts/ ./scripts/
COPY pytest.ini README.md Dockerfile ./

RUN mkdir -p /data && chmod +x scripts/deploy.sh scripts/check_env.py

EXPOSE 8000

ENTRYPOINT ["uvicorn"]
CMD ["app.main:app", "--host", "0.0.0.0", "--port", "8000"]
