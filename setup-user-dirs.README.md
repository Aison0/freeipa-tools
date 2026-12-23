# setup-user-dirs

Moves `$HOME/.cache` and configured state/data directories off NFS onto local storage for users under a configured remote home prefix, and exports `XDG_CACHE_HOME` and `XDG_STATE_HOME` during login.

## Repository Layout

* `bin/setup-user-dirs.py` — Main Python script resolving local cache/state paths, migrating existing directories on first run, and maintaining symlinks
* `profile.d/user-dirs.sh` — Login shell wrapper for `/etc/profile.d` exporting `XDG_CACHE_HOME` and `XDG_STATE_HOME`
* `etc/user-local-dirs.ini` — Default INI configuration defining paths to redirect to `ADMIN_LOCAL_BASE`
* `setup/install-user-dirs.sh` — Installer script
* `setup/uninstall-user-dirs.sh` — Uninstaller script
* `setup-user-dirs.README.md` — Documentation for this tool

## Installation

Run the installer as `root`:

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
  CONFIG_FILE="/etc/user-local-dirs.ini" \
  ./setup/install-user-dirs.sh
```

The installer:
1. Creates `ADMIN_CACHE_BASE` and `ADMIN_LOCAL_BASE` with mode `1777` (`root:root`) so users can create their own subdirectory while sticky-bit protection prevents deleting others' directories.
2. Installs `setup-user-dirs.py` to `/usr/local/bin/setup-user-dirs.py` (`0755`).
3. Installs `etc/user-local-dirs.ini` to `CONFIG_FILE` (default `/etc/user-local-dirs.ini`, `0644`) if it does not already exist, preserving local modifications on upgrades.
4. Installs `user-dirs.sh` to `/etc/profile.d/user-dirs.sh` (`0644`) and writes the configured paths into it.

## Configuration (`user-local-dirs.ini`)

The INI file maps relative paths inside `$HOME` to `<admin-local-base>/<username>/<path>`. Sections are evaluated from lowest to highest priority:

1. `[default]` — Applies to all hosts.
2. Domain suffix (e.g. `[jaison.ch]`) — Matches any host whose FQDN ends with `.<domain>`.
3. Wildcard patterns (e.g. `[cad-*]`, `[*.jaison.ch]`) — Matches short hostname or FQDN via glob syntax.
4. Exact short hostname (e.g. `[ws01]`).
5. Exact FQDN (e.g. `[ws01.jaison.ch]`) — Highest priority.

Prefix a path with `!` in a more specific section to exclude an inherited entry.

```ini
[default]
.local/state
.local/share/kactivitymanagerd
.local/share/akonadi

[jaison.ch]
.config/google-chrome

[ws01.jaison.ch]
!.local/share/akonadi
```

## Usage

On login shells where `$HOME` starts with `REMOTE_HOME_PREFIX`, `/etc/profile.d/user-dirs.sh` executes `setup-user-dirs.py` and exports `XDG_CACHE_HOME` (and `XDG_STATE_HOME` when `.local/state` is configured).

You can test the effective configuration on any host without modifying files using `--dry-run`:

```bash
/usr/local/bin/setup-user-dirs.py \
  --remote-home-prefix /home/remote/ \
  --admin-cache-base /var/cache/users \
  --admin-local-base /var/local/users \
  --config-file /etc/user-local-dirs.ini \
  --dry-run
```

### CLI Arguments

* `--remote-home-prefix` (required): Only act when `$HOME` starts with this prefix.
* `--admin-cache-base` (required): Preferred local base directory for `$HOME/.cache` (`<admin-cache-base>/<username>`).
* `--admin-local-base` (optional): Preferred local base directory for persistent paths configured in the INI file (`<admin-local-base>/<username>`).
* `--config-file` (optional): Path to the INI configuration file (default: `/etc/user-local-dirs.ini`).
* `--fallback-base` (optional, repeatable): Fallback base directories used if preferred directories cannot be created, are not owned by the current UID, or are not writable. Defaults to `/var/tmp` and `/tmp`.
* `--dry-run` (optional): Prints detected host identifiers, matched INI sections, and effective target paths without making changes.

## NFS & Symlink Handling

* **Cache (`$HOME/.cache`):** Existing directories or files are renamed to `.cache.stale.<pid>.<timestamp>` and deleted so active `.nfs*` files do not block creating the symlink.
* **Persistent local directories (`ADMIN_LOCAL_BASE`):** On first migration, existing directories under `$HOME` are moved into `<admin-local-base>/<username>/<path>` if the local target directory is empty, then replaced by a symlink. If the local target already contains data, the NFS directory is safely preserved as `<name>.stale.<pid>.<timestamp>`.
* **Broken or mismatched symlinks:** Unlinked and recreated pointing to the resolved local directory (`0700` on fallback directories).

## Uninstallation

```bash
sudo ./setup/uninstall-user-dirs.sh
```

To also remove the cache and/or local base directories:

```bash
sudo ./setup/uninstall-user-dirs.sh --purge-cache-dir --purge-local-dir
```
