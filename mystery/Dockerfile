FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    MYSTERY_DATA_DIR=/app/data

WORKDIR /app

COPY mystery/requirements.txt /app/mystery/requirements.txt
RUN pip install --no-cache-dir -r /app/mystery/requirements.txt

COPY shared/ /app/shared/
COPY mystery/ /app/mystery/

RUN mkdir -p /app/data && useradd -m -u 10001 appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8301

CMD ["uvicorn", "mystery.main:app", "--host", "0.0.0.0", "--port", "8301"]
