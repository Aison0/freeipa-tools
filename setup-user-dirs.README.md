# setup-user-dirs

Moves `$HOME/.cache` and configured state, data, templated profile, and disposable cache directories off NFS onto local storage for users under a configured home prefix, and exports `XDG_CACHE_HOME` and `XDG_STATE_HOME` during login.

Both `<admin-cache-base>/<username>/` and `<admin-local-base>/<username>/` mirror the relative structure of `$HOME` 1:1 (for example, `$HOME/.cache` points to `<admin-cache-base>/<username>/.cache`, and `cache:.m2` points to `<admin-cache-base>/<username>/.m2`), preventing any path collisions inside `.cache`.

## Repository & Deployment Layout

Shared binaries, configuration, and optional admin skeleton templates live under a configurable central base directory (`SCRIPTS_BASE`, default `/usr/share/scripts`) and do not need to be copied to individual clients:

* `${SCRIPTS_BASE}/bin/setup-user-dirs.py` — Main Python script resolving local paths, migrating existing directories, handling templated profiles (`--write-back`), mapping cache subdirectories, and maintaining symlinks
* `${SCRIPTS_BASE}/etc/user-local-dirs.ini` — Central INI configuration defining paths to redirect to `ADMIN_LOCAL_BASE` or `ADMIN_CACHE_BASE`
* `${SCRIPTS_BASE}/skel/` — Optional central skeleton directory used as fallback for `template:<path>` when a user does not yet have `$HOME/<path>.template`
* `profile.d/user-dirs.sh` — Login shell wrapper installed to `/etc/profile.d/user-dirs.sh` (also defines the `sync-template` shell helper)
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
  HOME_PREFIX="/nfs/home/" \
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
* `cache:<path>` — Redirects `$HOME/<path>` to `<admin-cache-base>/<username>/<path>`. Intended for disposable caches and rebuildable indexes (such as Baloo, shader caches, `.npm`, or `.m2`) that should be excluded from backups. Existing directories are dropped without migration.
* `template:<path>` — Redirects `$HOME/<path>` to `<admin-local-base>/<username>/<path>` and seeds it from `$HOME/<path>.template` (or fallback `${SCRIPTS_BASE}/skel/<path>`).
  * **First-run conversion:** If `$HOME/<path>` is a real directory on NFS and `$HOME/<path>.template` does not exist yet, `$HOME/<path>` is renamed directly to `$HOME/<path>.template` before seeding the local directory and creating the symlink.
  * **Automatic timestamp re-sync:** Both the template and local directories maintain a `.template-stamp` file. Whenever `$HOME/<path>.template` has a newer timestamp (for instance after running `sync-template` on another workstation), the next login automatically syncs the updated template to local storage via `rsync --delete`, excluding `.template-stamp` and configured cache subdirectories.
* **Cache subdirectories in parentheses (`<path>(sub1; sub2)` / `template:<path>(sub1; sub2)`):**
  * Works for both `local:`/`<path>` and `template:` entries.
  * Supports glob patterns (e.g. `firefox/*.default*/cache2` or `app/*/cache`).
  * Matching subdirectories inside `<admin-local-base>/<username>/<path>` are redirected via symlinks to `<admin-cache-base>/<username>/<path>/<subpath>`.
  * Existing cache subdirectories are **dropped without migration** (`migrate_existing=False`) and automatically excluded from template syncs and `--write-back`.
  * Note: Avoid putting non-disposable data (such as Thunderbird `ImapMail` or Firefox `places.sqlite`) into the parentheses. Use caution with `storage/default` in Firefox as it contains IndexedDB/LocalStorage for web apps.
* `!<path>` — Excludes an entry (and its cache subdirectory rules) inherited from a lower-priority section.
* `lock-patterns = <pat1>; <pat2>` — Optional per-section list of additional runtime lock filenames or globs checked during `--write-back` (merged with built-in defaults).

*(Note: `$HOME/.cache` is always mapped to `<admin-cache-base>/<username>/.cache` automatically.)*

### Section Priority & Matching

Sections are evaluated from lowest to highest priority:

1. `[default]` — Applies to all hosts.
2. Domain suffix (e.g. `[jaison.ch]`) — Matches any host whose FQDN ends with `.<domain>`.
3. Wildcard patterns (e.g. `[cad-*]`, `[*.jaison.ch]`) — Matches short hostname or FQDN via glob syntax.
4. Exact short hostname (e.g. `[ws01]`).
5. Exact FQDN (e.g. `[ws01.jaison.ch]`) — Highest priority.

```ini
[default]
lock-patterns = *.lock; .custom-lock

# Persistent local state & SQLite-heavy directories (-> /var/local/users/<user>/...)
.local/state
.local/share/kactivitymanagerd
.local/share/akonadi
.local/share/gvfs-metadata
.config/session
.local/share/flatpak
.var(app/*/cache; app/*/.cache)
.ollama

# Templated profiles (-> /var/local/users/<user>/..., seeded from $HOME/<path>.template)
template:.config/chromium(Default/Cache; Default/Code Cache; Default/GPUCache; Default/ShaderCache)
template:.mozilla(firefox/*.default*/cache2; firefox/*.default*/startupCache; firefox/Crash Reports)
template:.thunderbird(*.default*/cache2; *.default*/startupCache)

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

### Login Session

On login shells where `$HOME` is under `HOME_PREFIX`, `/etc/profile.d/user-dirs.sh` executes `${SCRIPTS_BASE}/bin/setup-user-dirs.py`, exports `XDG_CACHE_HOME=<admin-cache-base>/<username>/.cache` (and `XDG_STATE_HOME=<admin-local-base>/<username>/.local/state` when `.local/state` is configured), and defines the `sync-template` shell function.

### Dry-Run Testing

Test the effective configuration on any host without modifying files:

```bash
/usr/share/scripts/bin/setup-user-dirs.py \
  --home-prefix /home/remote/ \
  --rsync-bin /usr/bin/rsync \
  --rsync-timeout 60 \
  --admin-cache-base /var/cache/users \
  --admin-local-base /var/local/users \
  --config-file /usr/share/scripts/etc/user-local-dirs.ini \
  --dry-run
```

### Writing Local Template Changes Back to NFS (`sync-template`)

When you update a templated profile on one workstation (for example bookmarks, certificates, or extensions in `.mozilla`) and want those changes propagated to other workstations:

1. Close the application so SQLite databases and lock files are flushed cleanly.
2. Run `sync-template`:

```bash
# Sync a single templated directory (accepts relative paths, ~/.mozilla, or ~/.mozilla/)
sync-template .mozilla

# Sync multiple directories at once
sync-template .mozilla .config/chromium

# Sync all configured template: directories for this host
sync-template --all

# Force sync even if lock files are present
sync-template --force .mozilla
```

This atomically mirrors `/var/local/users/<user>/<path>` into a staging directory, swaps it into `$HOME/<path>.template` (discarding any stale cache files from the previous `.template`), excludes `.template-stamp` and configured cache subdirectories, and updates `.template-stamp` in both locations so other workstations pull the updated template on their next login.

### CLI Arguments (`setup-user-dirs.py`)

* `--home-prefix` (required): Only act when `$HOME` is under this prefix (`Path.is_relative_to()`).
* `--admin-cache-base` (required): Preferred local base directory for user caches (`<admin-cache-base>/<username>/`).
* `--admin-local-base` (optional, required for `--write-back` / `--write-back-all`): Preferred local base directory for persistent and templated paths (`<admin-local-base>/<username>/`).
* `--config-file` (optional): Path to the INI configuration file (default: `/usr/share/scripts/etc/user-local-dirs.ini`).
* `--skel-base` (optional): Central skeleton directory fallback for `template:` entries (default: `<config-dir>/../skel`).
* `--rsync-bin` (optional): Explicit path to `rsync` binary (default: auto-detect via `PATH`).
* `--rsync-timeout` (optional): Positive timeout in seconds passed to `rsync --timeout` and enforced on the subprocess.
* `--lock-pattern` (optional, repeatable): Additional runtime lock filename or glob checked during `--write-back`.
* `--fallback-base` (optional, repeatable): Fallback base directories used if preferred directories cannot be created, are not owned by the current UID, or are not writable. Defaults to `/var/tmp` and `/tmp`.
* `--dry-run` (optional): Prints detected host identifiers, matched INI sections, lock patterns, `rsync` settings, and effective target paths without making changes.
* `--write-back <path>` (optional, repeatable): Syncs a configured `template:<path>` directory back from local storage to `$HOME/<path>.template` and updates `.template-stamp`.
* `--write-back-all` (optional): Syncs all configured `template:<path>` directories back to `$HOME/<path>.template`.
* `--force` (optional): Allows `--write-back` to proceed even if runtime lock files (`parent.lock`, `SingletonLock`, etc.) are detected.
* `--progress` (optional): Prints live status messages to stderr during migrations or template syncs.

### Exit Codes

* `0`: Success, `--dry-run`, or `$HOME` does not match `--home-prefix`.
* `1`: General error (missing/unwritable directories, invalid configuration, or non-timeout `rsync` failure).
* `2`: `rsync` timeout (`subprocess.TimeoutExpired` or `rsync` exit codes `30`/`35`).
* `3`: Runtime lock files detected during `--write-back` without `--force`.

In `/etc/profile.d/user-dirs.sh`, non-zero exit codes should emit a warning to `stderr` rather than aborting the login shell.

## NFS & Symlink Handling

* **Cache (`$HOME/.cache`, `cache:<path>`, and `(<subpath>)` cache entries):** Existing directories or files are renamed to `<name>.stale.<pid>.<timestamp>` and deleted without migration so active `.nfs*` files do not block creating the symlink.
* **Persistent local directories (`ADMIN_LOCAL_BASE`):** On first migration, existing directories under `$HOME` are moved into `<admin-local-base>/<username>/<path>` if the local target directory is empty, then replaced by a symlink. If the local target already contains data, the NFS directory is safely preserved as `<name>.stale.<pid>.<timestamp>`.
* **Templated directories (`template:<path>`):** Existing `$HOME/<path>` directories are converted once to `$HOME/<path>.template` (or preserved as `.stale` if `.template` already exists), synced into `<admin-local-base>/<username>/<path>`, and replaced with a symlink.
* **Broken or mismatched symlinks:** Unlinked and recreated pointing to the resolved local directory (`0700` on fallback directories).

## Uninstallation

```bash
sudo ./setup/uninstall-user-dirs.sh
```

To also remove the local cache and/or persistent local base directories on the client:

```bash
sudo ./setup/uninstall-user-dirs.sh --purge-cache-dir --purge-local-dir
```