#!/bin/sh
# Description:
# Runs at login for users whose home directory matches a configured remote
# prefix. Invokes ${SCRIPTS_BASE}/bin/setup-user-dirs.py to point ~/.cache
# to <admin-cache-base>/<user>/.cache and configured directories to local
# storage, exports XDG_CACHE_HOME and XDG_STATE_HOME, and defines the
# sync-template helper function with Bash tab-completion.

REMOTE_HOME_PREFIX="/home/remote/"
ADMIN_CACHE_BASE="/var/cache/users"
ADMIN_LOCAL_BASE="/var/local/users"
SCRIPTS_BASE="/usr/share/scripts"
SETUP_SCRIPT="${SCRIPTS_BASE}/bin/setup-user-dirs.py"
CONFIG_FILE="${SCRIPTS_BASE}/etc/user-local-dirs.ini"

if [ "${HOME#"$REMOTE_HOME_PREFIX"}" != "$HOME" ] && [ -x "$SETUP_SCRIPT" ]; then
  # Zeige Fortschrittsmeldungen nur bei interaktiven Terminals (z. B. SSH-Login),
  # nicht bei nicht-interaktiven Kommandos wie scp/rsync/sftp.
  _UD_PROGRESS_FLAG=""
  case "$-" in
    *i*)
      if [ -t 2 ]; then
        _UD_PROGRESS_FLAG="--progress"
      fi
      ;;
  esac

  if [ -n "$_UD_PROGRESS_FLAG" ]; then
    OUTPUT=$("$SETUP_SCRIPT" \
      --remote-home-prefix "$REMOTE_HOME_PREFIX" \
      --admin-cache-base "$ADMIN_CACHE_BASE" \
      --admin-local-base "$ADMIN_LOCAL_BASE" \
      --config-file "$CONFIG_FILE" \
      --progress)
  else
    OUTPUT=$("$SETUP_SCRIPT" \
      --remote-home-prefix "$REMOTE_HOME_PREFIX" \
      --admin-cache-base "$ADMIN_CACHE_BASE" \
      --admin-local-base "$ADMIN_LOCAL_BASE" \
      --config-file "$CONFIG_FILE" \
      2>/dev/null)
  fi

  if [ $? -eq 0 ] && [ -n "$OUTPUT" ]; then
    CACHE_DIR=$(printf '%s\n' "$OUTPUT" | sed -n 's/^CACHE_DIR=//p')
    LOCAL_DIR=$(printf '%s\n' "$OUTPUT" | sed -n 's/^LOCAL_DIR=//p')

    [ -n "$CACHE_DIR" ] && export XDG_CACHE_HOME="$CACHE_DIR"
    if [ -n "$LOCAL_DIR" ] && [ -d "$LOCAL_DIR/.local/state" ]; then
      export XDG_STATE_HOME="$LOCAL_DIR/.local/state"
    fi
  fi
  unset _UD_PROGRESS_FLAG

  sync-template() {
    _st_force=""
    _st_all=""
    _st_has_path=0

    for _st_arg in "$@"; do
      case "$_st_arg" in
        -h|--help)
          printf '%s\n' \
            "Usage: sync-template [--force] [--all | <relative-path> ...]" \
            "" \
            "Syncs local templated directories back to their NFS .template directory." \
            "" \
            "Options:" \
            "  --all     Sync all configured template: directories for this host" \
            "  --force   Sync even if runtime lock files (e.g. parent.lock) exist" \
            "  -h, --help Show this help message"
          return 0
          ;;
        --force|-f)
          _st_force="--force"
          ;;
        --all|-a)
          _st_all="--write-back-all"
          ;;
        -*)
          printf 'sync-template: unknown option: %s\n' "$_st_arg" >&2
          return 1
          ;;
        *)
          _st_has_path=1
          ;;
      esac
    done

    if [ -z "$_st_all" ] && [ "$_st_has_path" -eq 0 ]; then
      printf 'Usage: sync-template [--force] [--all | <relative-path> ...]\n' >&2
      return 1
    fi

    if [ -n "$_st_all" ]; then
      "$SETUP_SCRIPT" \
        --remote-home-prefix "$REMOTE_HOME_PREFIX" \
        --admin-cache-base "$ADMIN_CACHE_BASE" \
        --admin-local-base "$ADMIN_LOCAL_BASE" \
        --config-file "$CONFIG_FILE" \
        $_st_force \
        --write-back-all
      return $?
    fi

    for _st_arg in "$@"; do
      case "$_st_arg" in
        --force|-f)
          continue
          ;;
        *)
          _st_clean="${_st_arg#"$HOME/"}"
          _st_clean="${_st_clean#~/}"
          _st_clean="${_st_clean%/}"
          "$SETUP_SCRIPT" \
            --remote-home-prefix "$REMOTE_HOME_PREFIX" \
            --admin-cache-base "$ADMIN_CACHE_BASE" \
            --admin-local-base "$ADMIN_LOCAL_BASE" \
            --config-file "$CONFIG_FILE" \
            $_st_force \
            --write-back "$_st_clean" || return $?
          ;;
      esac
    done
  }

  # Bash tab-completion for sync-template
  if [ -n "${BASH_VERSION:-}" ]; then
    eval '
      _sync_template_complete() {
        local cur prev opts paths
        cur="${COMP_WORDS[COMP_CWORD]}"
        opts="--all --force --help"
        paths=""

        if [ -x "$SETUP_SCRIPT" ]; then
          paths=$("$SETUP_SCRIPT"             --remote-home-prefix "$REMOTE_HOME_PREFIX"             --admin-cache-base "$ADMIN_CACHE_BASE"             --admin-local-base "$ADMIN_LOCAL_BASE"             --config-file "$CONFIG_FILE"             --dry-run 2>/dev/null | sed -n "s/^  - \[template\] \([^ ]*\) ->.*//p")
        fi

        if [[ "$cur" == -* ]]; then
          COMPREPLY=( $(compgen -W "$opts" -- "$cur") )
        else
          COMPREPLY=( $(compgen -W "$paths $opts" -- "$cur") )
        fi
        return 0
      }
      complete -F _sync_template_complete sync-template
    '
  fi
fi
