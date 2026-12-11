#!/usr/bin/env bash
# Isolated SFTP staging/publish/rollback for lab.innerchispa.us ONLY.
# NEVER touches innerchispa.us commercial site, Commerce, Stripe, or DNS.
set -euo pipefail

MODE="${1:---dry-run}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DIST_DIR="${LIVING_LAB_DIST:-${ROOT}/var/staging/current}"
SFTP_HOST="${SFTP_HOST:-23.111.160.154}"
SFTP_USER="${SFTP_USER:-pcdoctor}"
SFTP_IDENTITY="${SFTP_IDENTITY:-${HOME}/.ssh/id_ed25519}"
REMOTE_DIR="${SFTP_REMOTE_DIR:-public_html/lab.innerchispa.us}"
BACKUP_BASE="${ROOT}/var/sftp_backups"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

if [[ ! -d "${DIST_DIR}" && "${MODE}" != "--rollback" ]]; then
  echo "Missing ${DIST_DIR}. Run automation/publish_atomic.py first." >&2
  exit 2
fi

SFTP_OPTS=(-P "${SFTP_PORT:-22}" -o BatchMode=yes -o StrictHostKeyChecking=accept-new -i "${SFTP_IDENTITY}")

if [[ "${MODE}" == "--dry-run" ]]; then
  echo "[DRY-RUN] Checking isolated remote ${REMOTE_DIR} (non-destructive):"
  sftp "${SFTP_OPTS[@]}" "${SFTP_USER}@${SFTP_HOST}" <<< "ls -la ${REMOTE_DIR}" || true
  echo "[DRY-RUN] Atomic build files ready: $(find -L "${DIST_DIR}" -type f | wc -l)"
  exit 0
fi

if [[ "${MODE}" == "--publish" ]]; then
  mkdir -p "${BACKUP_BASE}/${STAMP}"
  sftp "${SFTP_OPTS[@]}" "${SFTP_USER}@${SFTP_HOST}" <<< "get -r ${REMOTE_DIR} ${BACKUP_BASE}/${STAMP}/" || true
  sftp "${SFTP_OPTS[@]}" "${SFTP_USER}@${SFTP_HOST}" <<EOF
-mkdir ${REMOTE_DIR}
put -r ${DIST_DIR}/* ${REMOTE_DIR}/
EOF
  echo "Published Living Lab to ${REMOTE_DIR}. Backup: ${BACKUP_BASE}/${STAMP}"
  exit 0
fi

if [[ "${MODE}" == "--rollback" ]]; then
  SRC="${2:-}"
  if [[ -z "${SRC}" || ! -d "${SRC}" ]]; then
    echo "Usage: $0 --rollback <backup_dir>" >&2
    exit 2
  fi
  sftp "${SFTP_OPTS[@]}" "${SFTP_USER}@${SFTP_HOST}" <<< "put -r ${SRC}/* ${REMOTE_DIR}/"
  echo "Rolled back ${REMOTE_DIR} from ${SRC}"
  exit 0
fi
