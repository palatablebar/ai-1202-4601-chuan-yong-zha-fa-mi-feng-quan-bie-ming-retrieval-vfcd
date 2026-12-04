FROM python:3.11-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    VALVEALIAS_DB_PATH=/app/data/valvealias_ledger.sqlite3 \
    VALVEALIAS_PORT=18240

COPY pyproject.toml README.md requirements.txt ./
COPY configs ./configs
COPY sample_data ./sample_data
COPY docs ./docs
COPY src ./src
COPY tests ./tests

RUN mkdir -p /app/data

EXPOSE 18240

HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=5 \
    CMD python3 -c "import urllib.request; r = urllib.request.urlopen('http://127.0.0.1:18240/healthz', timeout=2); assert r.status == 200"

CMD ["python3", "-m", "valvealias", "serve", "--host", "0.0.0.0", "--port", "18240"]
