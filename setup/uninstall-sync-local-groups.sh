#!/bin/sh
set -eu

SCRIPTS_BASE_DIR="${SCRIPTS_BASE_DIR:-/usr/share/scripts}"

BIN_NAME="sync-local-groups.py"
REMOTE_BIN="${SCRIPTS_BASE_DIR}/bin/${BIN_NAME}"

PAM_TARGET="${PAM_TARGET:-/etc/pam.d/common-session}"
PAM_MARKER="# sync-local-groups (pam_exec)"

if [ "$(id -u)" -ne 0 ]; then
  echo "Fehler: Dieses Skript muss als root ausgeführt werden." >&2
  exit 1
fi

if [ -f "$PAM_TARGET" ] && grep -Fq "$REMOTE_BIN" "$PAM_TARGET"; then
  BACKUP_PAM="${PAM_TARGET}.bak.$(date +%Y%m%d%H%M%S)"
  cp -p "$PAM_TARGET" "$BACKUP_PAM"
  TMP_PAM="${PAM_TARGET}.tmp.$$"
  grep -Fv "$PAM_MARKER" "$PAM_TARGET" | grep -Fv "$REMOTE_BIN" > "$TMP_PAM"
  cat "$TMP_PAM" > "$PAM_TARGET"
  rm -f "$TMP_PAM"
  echo "PAM-Eintrag aus '$PAM_TARGET' entfernt (Backup: $BACKUP_PAM)."
else
  echo "Kein PAM-Eintrag in '$PAM_TARGET' gefunden."
fi

echo "Deinstallation abgeschlossen (Remote-Dateien unter '$SCRIPTS_BASE_DIR' bleiben unberührt)."
