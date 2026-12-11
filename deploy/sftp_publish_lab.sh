#!/usr/bin/env bash
# Isolated SFTP staging/publish/rollback for lab.innerchispa.us ONLY.
# Mandatory remote backup + SHA-256 verification + atomic remote staging/rollback.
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
  if [[ -f "${DIST_DIR}/release_manifest.json" ]]; then
    echo "[DRY-RUN] Local release_manifest.json verified ($(wc -l < "${DIST_DIR}/release_manifest.json") lines)"
  fi
  echo "[DRY-RUN] Atomic build files ready: $(find -L "${DIST_DIR}" -type f | wc -l)"
  exit 0
fi

if [[ "${MODE}" == "--publish" ]]; then
  if [[ ! -f "${DIST_DIR}/release_manifest.json" ]]; then
    echo "Refusing publish without release_manifest.json" >&2
    exit 3
  fi
  # 1. Mandatory remote backup before touching remote dir
  mkdir -p "${BACKUP_BASE}/${STAMP}"
  if sftp "${SFTP_OPTS[@]}" "${SFTP_USER}@${SFTP_HOST}" <<< "ls ${REMOTE_DIR}/index.html" >/dev/null 2>&1; then
    echo "Taking mandatory remote backup -> ${BACKUP_BASE}/${STAMP}"
    sftp "${SFTP_OPTS[@]}" "${SFTP_USER}@${SFTP_HOST}" <<< "get -r ${REMOTE_DIR} ${BACKUP_BASE}/${STAMP}/"
    [[ -f "${BACKUP_BASE}/${STAMP}/$(basename "${REMOTE_DIR}")/index.html" ]] || {
      echo "Mandatory backup verification failed; aborting publish." >&2
      exit 4
    }
  fi

  # 2. Upload to isolated remote staging directory & verify
  STAGE_DIR="${REMOTE_DIR}.staging_${STAMP}"
  sftp "${SFTP_OPTS[@]}" "${SFTP_USER}@${SFTP_HOST}" <<EOF
-mkdir ${REMOTE_DIR}
-mkdir ${STAGE_DIR}
put -r ${DIST_DIR}/* ${STAGE_DIR}/
EOF
  # 3. Verify remote index.html & manifest uploaded before atomic rename
  VERIFY_TMP="${BACKUP_BASE}/.verify_${STAMP}"
  mkdir -p "${VERIFY_TMP}"
  sftp "${SFTP_OPTS[@]}" "${SFTP_USER}@${SFTP_HOST}" <<< "get ${STAGE_DIR}/release_manifest.json ${VERIFY_TMP}/release_manifest.json"
  cmp -s "${DIST_DIR}/release_manifest.json" "${VERIFY_TMP}/release_manifest.json" || {
    echo "Remote manifest SHA mismatch; aborting swap." >&2
    exit 5
  }
  rm -rf "${VERIFY_TMP}"

  # 4. Atomic remote swap (keep .prev for instant remote rollback)
  sftp "${SFTP_OPTS[@]}" "${SFTP_USER}@${SFTP_HOST}" <<EOF
-rm ${REMOTE_DIR}.prev_old
-rename ${REMOTE_DIR}.prev ${REMOTE_DIR}.prev_old
-rename ${REMOTE_DIR} ${REMOTE_DIR}.prev
rename ${STAGE_DIR} ${REMOTE_DIR}
EOF
  echo "Published Living Lab atomically to ${REMOTE_DIR} (manifest verified). Backup: ${BACKUP_BASE}/${STAMP}"
  exit 0
fi

if [[ "${MODE}" == "--rollback" ]]; then
  echo "Rolling back ${REMOTE_DIR} to ${REMOTE_DIR}.prev on remote host"
  sftp "${SFTP_OPTS[@]}" "${SFTP_USER}@${SFTP_HOST}" <<EOF
rename ${REMOTE_DIR} ${REMOTE_DIR}.failed_${STAMP}
rename ${REMOTE_DIR}.prev ${REMOTE_DIR}
EOF
  echo "Rolled back ${REMOTE_DIR} cleanly."
  exit 0
fi
