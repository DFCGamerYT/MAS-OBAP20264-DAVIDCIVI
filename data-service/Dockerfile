FROM python:3.12-slim

RUN apt-get update && apt-get install -y \
    libpq-dev gcc \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py .

ENV OTEL_SERVICE_NAME=data-service
ENV OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4317
ENV OTEL_METRICS_EXPORTER=prometheus,otlp
ENV PROMETHEUS_PORT=9092
ENV DB_HOST=postgres
ENV DB_PORT=5432
ENV DB_NAME=appdb
ENV DB_USER=app
ENV DB_PASSWORD=secret
ENV DATA_SERVICE_ERROR_RATE=0

EXPOSE 8002
EXPOSE 9092

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8002", "--workers", "1"]