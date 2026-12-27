# syntax=docker/dockerfile:1.7

FROM python:3.12-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /build

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY pyproject.toml README.md ./
COPY src ./src

RUN pip install --upgrade pip && pip install .


FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    PYCALC_ENV=production \
    PYCALC_HOST=0.0.0.0 \
    PYCALC_PORT=8000 \
    PYCALC_LOG_JSON=true \
    PYCALC_WORKERS=2

RUN groupadd --gid 10001 pycalc \
    && useradd --uid 10001 --gid pycalc --shell /usr/sbin/nologin --no-create-home pycalc

COPY --from=builder /opt/venv /opt/venv

WORKDIR /app
USER pycalc

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; port = os.environ.get('PYCALC_PORT', '8000'); urllib.request.urlopen(f'http://127.0.0.1:{port}/health/live', timeout=3).read()"]

CMD ["sh", "-c", "exec uvicorn --factory pycalc.api:create_app --host ${PYCALC_HOST} --port ${PYCALC_PORT} --workers ${PYCALC_WORKERS} --no-access-log"]
