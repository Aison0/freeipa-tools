#!/usr/bin/env bash
# Description:
# Installs setup-user-dirs.py, its /etc/profile.d wrapper script, and default
# INI configuration, sets permissions, and prepares local base directories.

set -euo pipefail

REMOTE_HOME_PREFIX="${REMOTE_HOME_PREFIX:-/home/remote/}"
ADMIN_CACHE_BASE="${ADMIN_CACHE_BASE:-/var/cache/users}"
ADMIN_LOCAL_BASE="${ADMIN_LOCAL_BASE:-/var/local/users}"
CONFIG_FILE="${CONFIG_FILE:-/usr/share/scripts/etc/user-local-dirs.ini}"
INSTALL_BIN_DIR="${INSTALL_BIN_DIR:-/usr/local/bin}"
PROFILE_D_DIR="${PROFILE_D_DIR:-/etc/profile.d}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

SRC_PYTHON_SCRIPT="${REPO_ROOT}/bin/setup-user-dirs.py"
SRC_PROFILE_SCRIPT="${REPO_ROOT}/profile.d/user-dirs.sh"
SRC_CONFIG_FILE="${REPO_ROOT}/etc/user-local-dirs.ini"

DEST_PYTHON_SCRIPT="${INSTALL_BIN_DIR}/setup-user-dirs.py"
DEST_PROFILE_SCRIPT="${PROFILE_D_DIR}/user-dirs.sh"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Error: This installation script must be run as root (e.g. via sudo)." >&2
  exit 1
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 is required but not installed." >&2
  exit 1
fi

if [[ ! -f "${SRC_PYTHON_SCRIPT}" ]] || [[ ! -f "${SRC_PROFILE_SCRIPT}" ]]; then
  echo "Error: Required source files not found." >&2
  echo "Expected: ${SRC_PYTHON_SCRIPT} and ${SRC_PROFILE_SCRIPT}" >&2
  exit 1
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

if [[ -f "${SRC_CONFIG_FILE}" ]]; then
  if [[ ! -e "${CONFIG_FILE}" ]]; then
    echo "Installing default configuration to ${CONFIG_FILE}..."
    mkdir -p "$(dirname "${CONFIG_FILE}")"
    install -o root -g root -m 0644 "${SRC_CONFIG_FILE}" "${CONFIG_FILE}"
  else
    echo "Configuration file ${CONFIG_FILE} already exists; keeping existing file."
  fi
fi

echo "Installing ${DEST_PYTHON_SCRIPT}..."
install -o root -g root -m 0755 "${SRC_PYTHON_SCRIPT}" "${DEST_PYTHON_SCRIPT}"

echo "Installing ${DEST_PROFILE_SCRIPT}..."
install -o root -g root -m 0644 "${SRC_PROFILE_SCRIPT}" "${DEST_PROFILE_SCRIPT}"

sed -i \
  -e "s|^REMOTE_HOME_PREFIX=.*|REMOTE_HOME_PREFIX=\"${REMOTE_HOME_PREFIX}\"|" \
  -e "s|^ADMIN_CACHE_BASE=.*|ADMIN_CACHE_BASE=\"${ADMIN_CACHE_BASE}\"|" \
  -e "s|^ADMIN_LOCAL_BASE=.*|ADMIN_LOCAL_BASE=\"${ADMIN_LOCAL_BASE}\"|" \
  -e "s|^CONFIG_FILE=.*|CONFIG_FILE=\"${CONFIG_FILE}\"|" \
  -e "s|^SETUP_SCRIPT=.*|SETUP_SCRIPT=\"${DEST_PYTHON_SCRIPT}\"|" \
  "${DEST_PROFILE_SCRIPT}"

echo "Installation completed successfully."
echo "Changes will take effect for new login shells."
