# Aurora's always-on home: the CloudBank API and Aurora's observe-only loop in
# one process. It listens on loopback only, so nothing outside can reach it.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    WEB_CONCURRENCY=1 \
    AURORA_AWARENESS_ENABLED=true \
    AURORA_AWARENESS_INTERVAL_SECONDS=60 \
    AURORA_AWARENESS_BLOB=aurora/awareness/journal.json \
    AURORA_STATE_ROOT=/home/aurora/state \
    MONITORING_STORAGE_DIR=/home/aurora/state/monitoring

RUN useradd --create-home aurora
WORKDIR /app
COPY requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt "vercel-blob==0.6.4"
COPY --chown=aurora:aurora . .
USER aurora
CMD ["sh", "deploy/aurora-home/start.sh"]
