FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

COPY quiz/requirements.txt /app/quiz/requirements.txt
RUN pip install --no-cache-dir -r /app/quiz/requirements.txt

COPY shared/ /app/shared/
COPY quiz/ /app/quiz/

RUN useradd -m -u 10001 appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8303

CMD ["uvicorn", "quiz.main:app", "--host", "0.0.0.0", "--port", "8303"]
