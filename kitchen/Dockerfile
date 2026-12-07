FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    CREWAI_TRACING_ENABLED=false \
    OTEL_SDK_DISABLED=true \
    CREWAI_TESTING=true

WORKDIR /app

COPY kitchen/requirements.txt /app/kitchen/requirements.txt
RUN pip install --no-cache-dir -r /app/kitchen/requirements.txt

COPY shared/ /app/shared/
COPY kitchen/ /app/kitchen/

RUN useradd -m -u 10001 appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8302

CMD ["uvicorn", "kitchen.main:app", "--host", "0.0.0.0", "--port", "8302"]
