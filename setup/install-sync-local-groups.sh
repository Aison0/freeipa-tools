#!/bin/sh
set -eu

SCRIPTS_BASE_DIR="${SCRIPTS_BASE_DIR:-/usr/share/scripts}"

BIN_NAME="sync-local-groups.py"
CONF_NAME="ipa-local-groups.conf"

REMOTE_BIN_DIR="${SCRIPTS_BASE_DIR}/bin"
REMOTE_CONF_DIR="${SCRIPTS_BASE_DIR}/etc"

REMOTE_BIN="${REMOTE_BIN_DIR}/${BIN_NAME}"
REMOTE_CONF="${REMOTE_CONF_DIR}/${CONF_NAME}"

PAM_TARGET="${PAM_TARGET:-/etc/pam.d/common-session}"
PAM_MARKER="# sync-local-groups (pam_exec)"
PAM_LINE="session optional pam_exec.so ${REMOTE_BIN}"

if [ "$(id -u)" -ne 0 ]; then
  echo "Fehler: Dieses Skript muss als root ausgeführt werden." >&2
  exit 1
fi

for req in usermod gpasswd python3; do
  if ! command -v "$req" >/dev/null 2>&1; then
    echo "Warnung: Benötigtes Kommando '$req' wurde im PATH nicht gefunden." >&2
  fi
done

if [ ! -f "$REMOTE_BIN" ]; then
  echo "Warnung: '$REMOTE_BIN' wurde nicht gefunden (Remote-Pfad prüfen)." >&2
fi

if [ ! -f "$REMOTE_CONF" ]; then
  echo "Warnung: '$REMOTE_CONF' wurde nicht gefunden (Remote-Pfad prüfen)." >&2
fi

if [ -f "$PAM_TARGET" ]; then
  if grep -Fq "$REMOTE_BIN" "$PAM_TARGET"; then
    echo "PAM-Eintrag in '$PAM_TARGET' ist bereits vorhanden."
  else
    BACKUP_PAM="${PAM_TARGET}.bak.$(date +%Y%m%d%H%M%S)"
    cp -p "$PAM_TARGET" "$BACKUP_PAM"
    printf '\n%s\n%s\n' "$PAM_MARKER" "$PAM_LINE" >> "$PAM_TARGET"
    echo "PAM-Eintrag zu '$PAM_TARGET' hinzugefügt (Backup: $BACKUP_PAM)."
  fi
else
  echo "Hinweis: PAM-Datei '$PAM_TARGET' nicht gefunden."
  echo "Bitte manuell ergänzen (z. B. mit PAM_TARGET=/etc/pam.d/system-auth aufrufen):"
  echo "  $PAM_LINE"
fi

echo "Einrichtung abgeschlossen (Basisverzeichnis: $SCRIPTS_BASE_DIR)."
echo "Testlauf mit: ${REMOTE_BIN} -n -u <benutzername>"
