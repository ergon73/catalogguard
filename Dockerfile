FROM python:3.14-slim-bookworm@sha256:b295aff0442bf828c71e01c8e6f4eab2076635fd84acc31099132efda6baffb7

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    CATALOGGUARD_AI=0 \
    CATALOGGUARD_DB=/app/data/catalogguard.sqlite3

WORKDIR /app

RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app \
    && mkdir -p /app/data \
    && chown app:app /app/data \
    && chmod 0770 /app/data

COPY requirements.lock ./
RUN python -m pip install --disable-pip-version-check --require-hashes --only-binary=:all: -r requirements.lock \
    && python -m pip check

COPY catalogguard ./catalogguard
COPY demo/supplier.csv demo/cards.csv ./demo/

USER app

EXPOSE 8765

HEALTHCHECK --interval=10s --timeout=3s --start-period=8s --start-interval=1s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/api/runs', timeout=2)"]

CMD ["python", "-m", "uvicorn", "catalogguard.web:app", "--host", "0.0.0.0", "--port", "8765"]
