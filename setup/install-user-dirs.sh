#!/usr/bin/env bash
# Description:
# Prepares local user cache and state base directories on the client and
# installs the /etc/profile.d wrapper pointing to SCRIPTS_BASE.

set -euo pipefail

REMOTE_HOME_PREFIX="${REMOTE_HOME_PREFIX:-/home/remote/}"
ADMIN_CACHE_BASE="${ADMIN_CACHE_BASE:-/var/cache/users}"
ADMIN_LOCAL_BASE="${ADMIN_LOCAL_BASE:-/var/local/users}"
SCRIPTS_BASE="${SCRIPTS_BASE:-/usr/share/scripts}"
SETUP_SCRIPT="${SETUP_SCRIPT:-${SCRIPTS_BASE}/bin/setup-user-dirs.py}"
CONFIG_FILE="${CONFIG_FILE:-${SCRIPTS_BASE}/etc/user-local-dirs.ini}"
PROFILE_D_DIR="${PROFILE_D_DIR:-/etc/profile.d}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

SRC_PROFILE_SCRIPT="${REPO_ROOT}/profile.d/user-dirs.sh"
DEST_PROFILE_SCRIPT="${PROFILE_D_DIR}/user-dirs.sh"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Error: This installation script must be run as root (e.g. via sudo)." >&2
  exit 1
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 is required but not installed." >&2
  exit 1
fi

if [[ ! -f "${SRC_PROFILE_SCRIPT}" ]]; then
  echo "Error: Profile wrapper template not found at ${SRC_PROFILE_SCRIPT}." >&2
  exit 1
fi

if [[ ! -x "${SETUP_SCRIPT}" ]]; then
  echo "Warning: ${SETUP_SCRIPT} not found or not executable yet (ensure ${SCRIPTS_BASE} is mounted)." >&2
fi

echo "Creating cache base directory at ${ADMIN_CACHE_BASE}..."
mkdir -p "${ADMIN_CACHE_BASE}"
chown root:root "${ADMIN_CACHE_BASE}"
chmod 1777 "${ADMIN_CACHE_BASE}"

if [[ -n "${ADMIN_LOCAL_BASE}" ]]; then
  echo "Creating persistent local base directory at ${ADMIN_LOCAL_BASE}..."
  mkdir -p "${ADMIN_LOCAL_BASE}"
  chown root:root "${ADMIN_LOCAL_BASE}"
  chmod 1777 "${ADMIN_LOCAL_BASE}"
fi

echo "Installing ${DEST_PROFILE_SCRIPT}..."
install -o root -g root -m 0644 "${SRC_PROFILE_SCRIPT}" "${DEST_PROFILE_SCRIPT}"

sed -i \
  -e "s|^REMOTE_HOME_PREFIX=.*|REMOTE_HOME_PREFIX=\"${REMOTE_HOME_PREFIX}\"|" \
  -e "s|^ADMIN_CACHE_BASE=.*|ADMIN_CACHE_BASE=\"${ADMIN_CACHE_BASE}\"|" \
  -e "s|^ADMIN_LOCAL_BASE=.*|ADMIN_LOCAL_BASE=\"${ADMIN_LOCAL_BASE}\"|" \
  -e "s|^SCRIPTS_BASE=.*|SCRIPTS_BASE=\"${SCRIPTS_BASE}\"|" \
  "${DEST_PROFILE_SCRIPT}"

if [[ "${SETUP_SCRIPT}" != "${SCRIPTS_BASE}/bin/setup-user-dirs.py" ]]; then
  sed -i -e "s|^SETUP_SCRIPT=.*|SETUP_SCRIPT=\"${SETUP_SCRIPT}\"|" "${DEST_PROFILE_SCRIPT}"
fi

if [[ "${CONFIG_FILE}" != "${SCRIPTS_BASE}/etc/user-local-dirs.ini" ]]; then
  sed -i -e "s|^CONFIG_FILE=.*|CONFIG_FILE=\"${CONFIG_FILE}\"|" "${DEST_PROFILE_SCRIPT}"
fi

echo "Client setup completed successfully."
echo "Changes will take effect for new login shells."
