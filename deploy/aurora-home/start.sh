#!/bin/sh
# Start the API and Aurora's loop on loopback. Nothing outside this container
# can call it, so its request-signing keys are made fresh on every start.
set -eu
key() { python -c 'import secrets; print(secrets.token_hex(32))'; }
export AURORA_SECRET_KEY="$(key)" CSRF_SECRET_KEY="$(key)" WS_AUTH_SECRET="$(key)"
export MONITORING_SIGNING_KEY="$(key)" SECURE_STORAGE_KEY="$(key)" JWT_SECRET_KEY="$(key)"
export AURORA_ENV=development
# One drift sample a minute instead of four a second: the loop observes once a minute.
export AURORA_HALO_PAS_INTERVAL="${AURORA_HALO_PAS_INTERVAL:-60}"
# Backup voice when Claude can't be reached, on Token Pass credit only (the Pilot's request, 2026-12-24).
# zai/glm-5.3 is one of the pass's featured models; set the variable to empty to turn the backup off.
export AURORA_CONVERSATION_BACKUP_MODEL="${AURORA_CONVERSATION_BACKUP_MODEL-zai/glm-5.3}"
exec python -m uvicorn api.aurora_api:app --host 127.0.0.1 --port 8000 --no-access-log
