#!/usr/bin/env bash
set -euo pipefail

: "${MINIO_ACCESS_KEY:?MINIO_ACCESS_KEY is required}"
: "${MINIO_SECRET_KEY:?MINIO_SECRET_KEY is required}"

PIDFILE_PATH="${SIMULATION_PIDFILE:-/run/simulation.pid}"

cat > /etc/default/aether-watchdog <<EOF
PIDFILE=${PIDFILE_PATH}
MINIO_ENDPOINT_URL=${MINIO_ENDPOINT_URL:-http://savannah-minio:9000}
MINIO_ACCESS_KEY=${MINIO_ACCESS_KEY}
MINIO_SECRET_KEY=${MINIO_SECRET_KEY}
AETHER_BUCKET=${AETHER_BUCKET:-savannah-checkpoints}
EOF

exec /sbin/init