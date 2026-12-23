#!/usr/bin/env bash
# Description:
# Removes the /etc/profile.d wrapper from the client. Optionally removes the
# local cache and/or persistent local base directories when purge flags are passed.
# Shared files under /usr/share/scripts are never touched.

set -euo pipefail

ADMIN_CACHE_BASE="${ADMIN_CACHE_BASE:-/var/cache/users}"
ADMIN_LOCAL_BASE="${ADMIN_LOCAL_BASE:-/var/local/users}"
PROFILE_D_DIR="${PROFILE_D_DIR:-/etc/profile.d}"
PURGE_CACHE_DIR=false
PURGE_LOCAL_DIR=false

for arg in "$@"; do
  case "$arg" in
    --purge-cache-dir)
      PURGE_CACHE_DIR=true
      ;;
    --purge-local-dir)
      PURGE_LOCAL_DIR=true
      ;;
    --purge-all)
      PURGE_CACHE_DIR=true
      PURGE_LOCAL_DIR=true
      ;;
    *)
      echo "Error: Unknown option '$arg'" >&2
      echo "Usage: $0 [--purge-cache-dir] [--purge-local-dir] [--purge-all]" >&2
      exit 1
      ;;
  esac
done

if [[ "${EUID}" -ne 0 ]]; then
  echo "Error: This uninstallation script must be run as root (e.g. via sudo)." >&2
  exit 1
fi

DEST_PROFILE_SCRIPT="${PROFILE_D_DIR}/user-dirs.sh"

echo "Removing ${DEST_PROFILE_SCRIPT}..."
rm -f "${DEST_PROFILE_SCRIPT}"

if [[ "${PURGE_CACHE_DIR}" == true ]]; then
  echo "Removing cache base directory ${ADMIN_CACHE_BASE}..."
  rm -rf "${ADMIN_CACHE_BASE}"
fi

if [[ "${PURGE_LOCAL_DIR}" == true ]] && [[ -n "${ADMIN_LOCAL_BASE}" ]]; then
  echo "Removing local base directory ${ADMIN_LOCAL_BASE}..."
  rm -rf "${ADMIN_LOCAL_BASE}"
fi

echo "Client uninstallation completed successfully."
