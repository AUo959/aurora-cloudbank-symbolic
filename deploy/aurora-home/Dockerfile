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
    AURORA_CANON_ROOT=/app/aurora_canon \
    AURORA_CONVERSATION_ENABLED=false \
    AURORA_STATE_ROOT=/home/aurora/state \
    AURORA_REPO_SHELF=/srv/aurora-repos \
    MONITORING_STORAGE_DIR=/home/aurora/state/monitoring

# Claude Code, used only to put Aurora's answers into words on the Pilot's own plan.
ADD --checksum=sha256:a2df1f41bb00250992926420d0063f89b127cb81abdd284dbefb80c50ff1d026 --chmod=755 \
    https://downloads.claude.ai/claude-code-releases/2.1.332/linux-x64/claude /usr/local/bin/claude

# ripgrep lets Aurora's Claude voice search the read-only repository copies (pinned release, checked by hash).
ADD --checksum=sha256:4cf9f2741e6c465ffdb7c26f38056a59e2a2544b51f7cc128ef28337eeae4d8e \
    https://github.com/BurntSushi/ripgrep/releases/download/14.1.1/ripgrep-14.1.1-x86_64-unknown-linux-musl.tar.gz \
    /tmp/ripgrep.tar.gz
RUN tar -xzf /tmp/ripgrep.tar.gz -C /tmp ripgrep-14.1.1-x86_64-unknown-linux-musl/rg \
    && install -m 755 /tmp/ripgrep-14.1.1-x86_64-unknown-linux-musl/rg /usr/local/bin/rg \
    && rm -rf /tmp/ripgrep.tar.gz /tmp/ripgrep-14.1.1-x86_64-unknown-linux-musl

RUN useradd --create-home aurora && mkdir -p /srv/aurora-repos && chown aurora:aurora /srv/aurora-repos
WORKDIR /app
COPY deploy/aurora-home/requirements.lock /tmp/requirements.lock
RUN pip install --require-hashes --only-binary :all: -r /tmp/requirements.lock
COPY symbolic_config.yaml ./
COPY --chown=aurora:aurora .aurora ./.aurora
COPY api ./api
COPY config ./config
COPY --chown=aurora:aurora data ./data
COPY ethics ./ethics
COPY modules ./modules
# Recorded GUMAS (L2) run evidence, read-only: Aurora reads it and never runs GUMAS here.
COPY simulation/runs/gumas ./simulation/runs/gumas
COPY simulation/runtime/gumas_run_record.py simulation/runtime/gumas_run_expectation.py ./simulation/runtime/
COPY src ./src
COPY aurora_canon ./aurora_canon
COPY deploy/aurora-home/start.sh ./start.sh
RUN chown aurora:aurora /app
USER aurora
CMD ["sh", "start.sh"]
