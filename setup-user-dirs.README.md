# setup-user-dirs

Moves `$HOME/.cache` and configured state, data, and disposable cache directories off NFS onto local storage for users under a configured remote home prefix, and exports `XDG_CACHE_HOME` and `XDG_STATE_HOME` during login.

## Repository & Deployment Layout

Shared binaries and configuration live under a configurable central base directory (`SCRIPTS_BASE`, default `/usr/share/scripts`) and do not need to be copied to individual clients:

* `${SCRIPTS_BASE}/bin/setup-user-dirs.py` — Main Python script resolving local cache/state paths, migrating existing directories on first run, and maintaining symlinks
* `${SCRIPTS_BASE}/etc/user-local-dirs.ini` — Central INI configuration defining paths to redirect to `ADMIN_LOCAL_BASE` or `ADMIN_CACHE_BASE`
* `profile.d/user-dirs.sh` — Login shell wrapper installed to `/etc/profile.d/user-dirs.sh`
* `setup/install-user-dirs.sh` — Client setup script (prepares local directories and installs the `/etc/profile.d` wrapper)
* `setup/uninstall-user-dirs.sh` — Client cleanup script (removes the `/etc/profile.d` wrapper and optionally purges local base directories)
* `setup-user-dirs.README.md` — Documentation for this tool

## Client Installation

Run the installer as `root` on each client workstation:

```bash
chmod +x ./setup/install-user-dirs.sh ./setup/uninstall-user-dirs.sh
sudo ./setup/install-user-dirs.sh
```

Optional environment variables during installation:

```bash
sudo \
  REMOTE_HOME_PREFIX="/nfs/home/" \
  ADMIN_CACHE_BASE="/var/cache/users" \
  ADMIN_LOCAL_BASE="/var/local/users" \
  SCRIPTS_BASE="/usr/share/scripts" \
  ./setup/install-user-dirs.sh
```

*(Optionally, `SETUP_SCRIPT` and `CONFIG_FILE` can also be overridden individually; by default they derive from `${SCRIPTS_BASE}/bin/setup-user-dirs.py` and `${SCRIPTS_BASE}/etc/user-local-dirs.ini`.)*

The installer:
1. Creates `ADMIN_CACHE_BASE` and `ADMIN_LOCAL_BASE` with mode `1777` (`root:root`) so users can create their own subdirectory while sticky-bit protection prevents deleting others' directories.
2. Installs `user-dirs.sh` to `/etc/profile.d/user-dirs.sh` (`0644`) and writes `SCRIPTS_BASE` and the configured paths into it.

## Configuration (`${SCRIPTS_BASE}/etc/user-local-dirs.ini`)

The INI file maps relative paths inside `$HOME` to local storage.

### Entry Syntax & Target Prefixes

* `<path>` (or `local:<path>`) — Redirects `$HOME/<path>` to `<admin-local-base>/<username>/<path>`. Intended for persistent local state and SQLite-heavy application directories that should be included in local workstation backups. Existing directories are migrated once on first run.
* `cache:<path>` — Redirects `$HOME/<path>` to `<admin-cache-base>/<username>/<path>`. Intended for disposable caches and rebuildable indexes (such as Baloo, shader caches, `.npm`, or `.m2`) that should be excluded from backups. Existing directories are not migrated.
* `!<path>` — Excludes an entry inherited from a lower-priority section.

### Section Priority & Matching

Sections are evaluated from lowest to highest priority:

1. `[default]` — Applies to all hosts.
2. Domain suffix (e.g. `[jaison.ch]`) — Matches any host whose FQDN ends with `.<domain>`.
3. Wildcard patterns (e.g. `[cad-*]`, `[*.jaison.ch]`) — Matches short hostname or FQDN via glob syntax.
4. Exact short hostname (e.g. `[ws01]`).
5. Exact FQDN (e.g. `[ws01.jaison.ch]`) — Highest priority.

```ini
[default]
# Persistent local state & SQLite-heavy directories (-> /var/local/users/<user>/...)
.local/state
.local/share/kactivitymanagerd
.local/share/akonadi
.local/share/gvfs-metadata
.config/session
.config/chromium
.mozilla
.thunderbird
.local/share/flatpak
.var
.ollama

# Disposable caches & rebuildable indexes (-> /var/cache/users/<user>/...)
cache:.local/share/baloo
cache:.local/share/Steam/steamapps/shadercache
cache:.local/share/Steam/logs
cache:.npm
cache:.m2
cache:.u2net
cache:.lemminx

[jaison.ch]
.local/share/DisplayCAL

[ws01.jaison.ch]
!.local/share/akonadi
```

## Usage

On login shells where `$HOME` starts with `REMOTE_HOME_PREFIX`, `/etc/profile.d/user-dirs.sh` executes `${SCRIPTS_BASE}/bin/setup-user-dirs.py` and exports `XDG_CACHE_HOME` (and `XDG_STATE_HOME` when `.local/state` is configured).

You can test the effective configuration on any host without modifying files using `--dry-run`:

```bash
/usr/share/scripts/bin/setup-user-dirs.py \
  --remote-home-prefix /home/remote/ \
  --admin-cache-base /var/cache/users \
  --admin-local-base /var/local/users \
  --config-file /usr/share/scripts/etc/user-local-dirs.ini \
  --dry-run
```

### CLI Arguments

* `--remote-home-prefix` (required): Only act when `$HOME` starts with this prefix.
* `--admin-cache-base` (required): Preferred local base directory for `$HOME/.cache` and `cache:` entries (`<admin-cache-base>/<username>`).
* `--admin-local-base` (optional): Preferred local base directory for persistent paths configured in the INI file (`<admin-local-base>/<username>`).
* `--config-file` (optional): Path to the INI configuration file (default: `/usr/share/scripts/etc/user-local-dirs.ini`).
* `--fallback-base` (optional, repeatable): Fallback base directories used if preferred directories cannot be created, are not owned by the current UID, or are not writable. Defaults to `/var/tmp` and `/tmp`.
* `--dry-run` (optional): Prints detected host identifiers, matched INI sections, and effective target paths (`[local]` vs. `[cache]`) without making changes.

## NFS & Symlink Handling

* **Cache (`$HOME/.cache` and `cache:<path>` entries):** Existing directories or files are renamed to `<name>.stale.<pid>.<timestamp>` and deleted so active `.nfs*` files do not block creating the symlink.
* **Persistent local directories (`ADMIN_LOCAL_BASE`):** On first migration, existing directories under `$HOME` are moved into `<admin-local-base>/<username>/<path>` if the local target directory is empty, then replaced by a symlink. If the local target already contains data, the NFS directory is safely preserved as `<name>.stale.<pid>.<timestamp>`.
* **Broken or mismatched symlinks:** Unlinked and recreated pointing to the resolved local directory (`0700` on fallback directories).

## Uninstallation

```bash
sudo ./setup/uninstall-user-dirs.sh
```

To also remove the local cache and/or persistent local base directories on the client:

```bash
sudo ./setup/uninstall-user-dirs.sh --purge-cache-dir --purge-local-dir
```
