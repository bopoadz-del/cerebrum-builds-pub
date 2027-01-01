FROM python:3.11-slim

WORKDIR /srv/hiredesk

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data

COPY requirements.txt ./requirements.txt
COPY factory_stamped ./factory_stamped
COPY vendor/store ./vendor/store

RUN pip install --no-cache-dir -c factory_stamped/constraints.txt -r requirements.txt

COPY app ./app

RUN mkdir -p /data

EXPOSE 8000

ENTRYPOINT ["python", "-m", "uvicorn"]
CMD ["app.main:app", "--host", "0.0.0.0", "--port", "8000"]
