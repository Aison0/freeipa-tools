#!/bin/sh
# Description:
# Runs at login for users whose home directory matches a configured remote
# prefix. Invokes ${SCRIPTS_BASE}/bin/setup-user-dirs.py to point ~/.cache
# and configured local directories to local storage and exports XDG_CACHE_HOME
# and XDG_STATE_HOME.

REMOTE_HOME_PREFIX="/home/remote/"
ADMIN_CACHE_BASE="/var/cache/users"
ADMIN_LOCAL_BASE="/var/local/users"
SCRIPTS_BASE="/usr/share/scripts"
SETUP_SCRIPT="${SCRIPTS_BASE}/bin/setup-user-dirs.py"
CONFIG_FILE="${SCRIPTS_BASE}/etc/user-local-dirs.ini"

if [ "${HOME#"$REMOTE_HOME_PREFIX"}" != "$HOME" ] && [ -x "$SETUP_SCRIPT" ]; then
  if OUTPUT=$("$SETUP_SCRIPT" \
    --remote-home-prefix "$REMOTE_HOME_PREFIX" \
    --admin-cache-base "$ADMIN_CACHE_BASE" \
    --admin-local-base "$ADMIN_LOCAL_BASE" \
    --config-file "$CONFIG_FILE" \
    2>/dev/null) && [ -n "$OUTPUT" ]; then

    CACHE_DIR=$(printf '%s\n' "$OUTPUT" | sed -n 's/^CACHE_DIR=//p')
    LOCAL_DIR=$(printf '%s\n' "$OUTPUT" | sed -n 's/^LOCAL_DIR=//p')

    [ -n "$CACHE_DIR" ] && export XDG_CACHE_HOME="$CACHE_DIR"
    if [ -n "$LOCAL_DIR" ] && [ -d "$LOCAL_DIR/.local/state" ]; then
      export XDG_STATE_HOME="$LOCAL_DIR/.local/state"
    fi
  fi
fi
