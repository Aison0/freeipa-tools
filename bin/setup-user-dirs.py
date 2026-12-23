#!/usr/bin/env python3
"""
Richtet lokale Cache-, State/Data- und Template-Verzeichnisse fuer Remote-Homes (NFS) ein.
Liest eine zentrale INI-Datei mit [default], Domain-Suffixen ([jaison.ch]),
Wildcards ([ws-*]) und Hostnamen ([pc01] / [pc01.jaison.ch]).

Unterstuetzte Eintragstypen:
  - <pfad> / local:<pfad>    -> <admin-local-base>/<user>/<pfad> (einmalige Migration)
  - cache:<pfad>             -> <admin-cache-base>/<user>/<pfad> (Wegwerf-Daten, ohne Migration)
  - template:<pfad>          -> <admin-local-base>/<user>/<pfad>, initialisiert aus
                                $HOME/<pfad>.template (oder Fallback <skel-base>/<pfad>),
                                inkl. Timestamp-Sync (.template-stamp) und --write-back.
  - !<pfad>                  -> Schliesst einen geerbten Pfad wieder aus.
"""

import argparse
import configparser
import fnmatch
import getpass
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

DEFAULT_FALLBACK_BASES = (
    Path("/var/tmp"),
    Path("/tmp"),
)
CACHE_DIR_NAME = ".cache"
STALE_PREFIX = ".stale"
STAMP_FILENAME = ".template-stamp"
DIR_MODE = 0o700

RUNTIME_LOCK_PATTERNS = (
    "parent.lock",
    ".parentlock",
    "lock",
    "SingletonLock",
    "SingletonCookie",
    "SingletonSocket",
)

SYNC_EXCLUDE_PATTERNS = (
    STAMP_FILENAME,
    "parent.lock",
    ".parentlock",
    "lock",
    "SingletonLock",
    "SingletonCookie",
    "SingletonSocket",
    "*.sqlite-wal",
    "*.sqlite-shm",
    "*-wal",
    "*-shm",
    "Cache",
    "Code Cache",
    "GPUCache",
    "ShaderCache",
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Set up local XDG cache, persistent state, and templated directories for remote homes."
    )
    parser.add_argument(
        "--remote-home-prefix",
        required=True,
        help="Prefix for remote home directories, e.g. /home/remote/",
    )
    parser.add_argument(
        "--admin-cache-base",
        required=True,
        type=Path,
        help="Base directory for user caches, e.g. /var/cache/users",
    )
    parser.add_argument(
        "--admin-local-base",
        type=Path,
        default=None,
        help="Base directory for persistent local user data, e.g. /var/local/users",
    )
    parser.add_argument(
        "--config-file",
        type=Path,
        default=Path("/usr/share/scripts/etc/user-local-dirs.ini"),
        help="INI config file with [default], domain, wildcard, and host sections",
    )
    parser.add_argument(
        "--skel-base",
        type=Path,
        default=None,
        help="Optional admin skeleton directory fallback for template: entries (default: <config-dir>/../skel)",
    )
    parser.add_argument(
        "--fallback-base",
        action="append",
        dest="fallback_bases",
        type=Path,
        default=None,
        help="Optional fallback base directory (default: /var/tmp and /tmp)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show matched sections and effective paths for this host without modifying anything",
    )
    parser.add_argument(
        "--write-back",
        action="append",
        dest="write_back_paths",
        default=None,
        help="Sync a configured template:<path> directory back from local disk to $HOME/<path>.template (repeatable)",
    )
    parser.add_argument(
        "--write-back-all",
        action="store_true",
        help="Sync all configured template:<path> directories back to their NFS .template directories",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Proceed with --write-back even if runtime lock files indicate the application may still be open",
    )
    parser.add_argument(
        "--progress",
        action="store_true",
        help="Print live status messages to stderr during slow migrations or template syncs",
    )
    return parser.parse_args(argv)


def status_msg(enabled: bool, text: str) -> None:
    """Gibt Statusmeldungen sofort auf stderr aus (ohne stdout KEY=VALUE zu stoeren)."""
    if enabled:
        print(f"[setup-user-dirs] {text}", file=sys.stderr, flush=True)


def is_owned_and_writable_dir(path: Path, uid: int) -> bool:
    if path.is_symlink() or not path.is_dir():
        return False
    try:
        st = path.stat()
    except OSError:
        return False

    if st.st_uid != uid:
        return False

    probe = path / f".probe.{os.getpid()}.{uid}"
    try:
        probe.touch(exist_ok=False)
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def resolve_local_base(
    username: str,
    uid: int,
    admin_base: Path,
    fallback_bases: tuple[Path, ...],
    fallback_prefix: str,
) -> Path:
    admin_dir = admin_base / username
    try:
        admin_dir.mkdir(parents=True, exist_ok=True)
        if is_owned_and_writable_dir(admin_dir, uid):
            return admin_dir
    except OSError:
        pass

    for base in fallback_bases:
        fallback = base / f"{fallback_prefix}-{username}-{uid}"
        try:
            fallback.mkdir(parents=True, exist_ok=True)
            os.chmod(fallback, DIR_MODE)
            if is_owned_and_writable_dir(fallback, uid):
                return fallback
        except OSError:
            continue

    raise PermissionError(
        f"No writable local directory available under {admin_base} or fallbacks for {username}."
    )


def template_path_for(home_dir: Path, rel_path: Path) -> Path:
    return home_dir / rel_path.parent / f"{rel_path.name}.template"


def read_stamp(directory: Path) -> float | None:
    stamp_file = directory / STAMP_FILENAME
    try:
        if stamp_file.is_file():
            raw = stamp_file.read_text(encoding="utf-8").strip()
            if raw:
                return float(raw)
    except (OSError, ValueError):
        pass
    return None


def write_stamp(directory: Path, timestamp: float) -> None:
    stamp_file = directory / STAMP_FILENAME
    stamp_file.write_text(f"{timestamp:.6f}\n", encoding="utf-8")


def has_runtime_locks(directory: Path) -> list[Path]:
    found: list[Path] = []
    if not directory.is_dir():
        return found
    for root, dirs, files in os.walk(directory):
        root_path = Path(root)
        for name in files + dirs:
            if name in RUNTIME_LOCK_PATTERNS:
                found.append(root_path / name)
    return found


def sync_directory_contents(src_dir: Path, dst_dir: Path) -> None:
    """
    Synchronisiert src_dir -> dst_dir inklusive Loeschen veralteter Dateien,
    schliesst aber Lockfiles, WAL-Dateien und .template-stamp aus.
    Nutzt bevorzugt rsync, mit reinem Python-Fallback.
    """
    dst_dir.mkdir(parents=True, exist_ok=True)
    rsync_bin = shutil.which("rsync")
    if rsync_bin:
        cmd = [rsync_bin, "-a", "--delete"]
        for pattern in SYNC_EXCLUDE_PATTERNS:
            cmd.extend(["--exclude", pattern])
        cmd.extend([f"{src_dir}/", f"{dst_dir}/"])
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res.returncode == 0:
            return
        raise RuntimeError(f"rsync failed ({res.returncode}): {res.stderr.strip()}")

    def is_excluded(name: str) -> bool:
        return any(fnmatch.fnmatchcase(name, pat) for pat in SYNC_EXCLUDE_PATTERNS)

    for root, dirs, files in os.walk(dst_dir, topdown=False):
        rel_root = Path(root).relative_to(dst_dir)
        src_root = src_dir / rel_root
        for fname in files:
            if is_excluded(fname):
                continue
            if not (src_root / fname).exists() and not (src_root / fname).is_symlink():
                (Path(root) / fname).unlink(missing_ok=True)
        for dname in dirs:
            if is_excluded(dname):
                continue
            target_subdir = Path(root) / dname
            if not (src_root / dname).exists() and not (src_root / dname).is_symlink():
                shutil.rmtree(target_subdir, ignore_errors=True)

    for root, dirs, files in os.walk(src_dir):
        rel_root = Path(root).relative_to(src_dir)
        dst_root = dst_dir / rel_root
        dst_root.mkdir(parents=True, exist_ok=True)

        dirs[:] = [d for d in dirs if not is_excluded(d)]
        for fname in files:
            if is_excluded(fname):
                continue
            s_file = Path(root) / fname
            d_file = dst_root / fname
            if s_file.is_symlink():
                if d_file.exists() or d_file.is_symlink():
                    d_file.unlink()
                d_file.symlink_to(os.readlink(s_file))
            else:
                shutil.copy2(s_file, d_file)


def ensure_symlink(
    link_path: Path,
    target_path: Path,
    migrate_existing: bool = False,
    progress: bool = False,
    label: str = "",
) -> None:
    target_path.mkdir(parents=True, exist_ok=True)
    link_path.parent.mkdir(parents=True, exist_ok=True)

    if link_path.is_symlink():
        try:
            if link_path.resolve(strict=True) == target_path.resolve(strict=True):
                return
        except OSError:
            pass
        link_path.unlink()
    elif link_path.exists() or link_path.is_mount():
        if migrate_existing and link_path.is_dir() and not any(target_path.iterdir()):
            disp = label or link_path.name
            status_msg(progress, f"Migriere {disp} auf lokale SSD ({target_path})...")
            for item in link_path.iterdir():
                shutil.move(str(item), str(target_path / item.name))
            link_path.rmdir()
        else:
            stale = (
                link_path.parent
                / f"{link_path.name}{STALE_PREFIX}.{os.getpid()}.{int(time.time())}"
            )
            link_path.rename(stale)
            if not migrate_existing:
                if stale.is_dir() and not stale.is_symlink():
                    shutil.rmtree(stale, ignore_errors=True)
                else:
                    stale.unlink(missing_ok=True)

    try:
        link_path.symlink_to(target_path, target_is_directory=True)
    except FileExistsError:
        link_path.unlink(missing_ok=True)
        link_path.symlink_to(target_path, target_is_directory=True)

    if not link_path.is_symlink() or not link_path.is_dir():
        raise RuntimeError(f"Invalid symlink at {link_path}")


def ensure_templated_dir(
    home_dir: Path,
    rel_path: Path,
    local_target: Path,
    skel_base: Path | None,
    progress: bool = False,
) -> None:
    link_path = home_dir / rel_path
    user_template = template_path_for(home_dir, rel_path)
    admin_skel = (skel_base / rel_path) if skel_base else None

    link_path.parent.mkdir(parents=True, exist_ok=True)
    local_target.mkdir(parents=True, exist_ok=True)

    # Schritt 1: Echtes NFS-Verzeichnis beim ersten Lauf in .template umwandeln
    if not link_path.is_symlink() and (link_path.exists() or link_path.is_mount()):
        if link_path.is_dir() and not user_template.exists() and not user_template.is_symlink():
            status_msg(progress, f"Wandle {rel_path} in Vorlage ({user_template.name}) um...")
            link_path.rename(user_template)
        else:
            stale = (
                link_path.parent
                / f"{link_path.name}{STALE_PREFIX}.{os.getpid()}.{int(time.time())}"
            )
            link_path.rename(stale)

    # Vorlage bestimmen: zuerst User-Template auf NFS, sonst Admin-Skeleton
    active_template: Path | None = None
    is_user_template = False
    if user_template.is_dir():
        active_template = user_template
        is_user_template = True
    elif admin_skel is not None and admin_skel.is_dir():
        active_template = admin_skel

    # Schritt 2 & 3: Initialisieren oder aktualisieren, wenn Template neuer ist
    if active_template is not None:
        tpl_stamp = read_stamp(active_template)
        loc_stamp = read_stamp(local_target)
        local_is_empty = not any(local_target.iterdir())

        should_sync = False
        reason = ""
        if local_is_empty:
            should_sync = True
            reason = "Initialisiere"
        elif tpl_stamp is not None and (loc_stamp is None or tpl_stamp > loc_stamp):
            should_sync = True
            reason = "Aktualisiere"

        if should_sync:
            status_msg(progress, f"{reason} {rel_path} aus Vorlage auf lokale SSD...")
            sync_directory_contents(active_template, local_target)
            sync_ts = tpl_stamp if tpl_stamp is not None else time.time()
            if tpl_stamp is None and is_user_template:
                try:
                    write_stamp(active_template, sync_ts)
                except OSError:
                    pass
            write_stamp(local_target, sync_ts)

    # Schritt 4: Symlink sicherstellen
    ensure_symlink(link_path, local_target, migrate_existing=False)


def perform_write_back(
    home_dir: Path,
    local_base: Path,
    configured_paths: dict[Path, str],
    requested_paths: list[str] | None,
    write_back_all: bool,
    force: bool,
) -> int:
    template_entries = {
        rel for rel, ttype in configured_paths.items() if ttype == "template"
    }
    if not template_entries:
        print("setup-user-dirs: no template: entries configured for this host.", file=sys.stderr)
        return 1

    targets: list[Path] = []
    if write_back_all:
        targets = sorted(template_entries)
    elif requested_paths:
        for raw in requested_paths:
            rel = Path(raw.strip())
            if rel not in template_entries:
                print(
                    f"setup-user-dirs: '{rel}' is not configured as a template: directory on this host.",
                    file=sys.stderr,
                )
                return 1
            targets.append(rel)

    for rel in targets:
        local_dir = local_base / rel
        if not local_dir.is_dir():
            print(
                f"setup-user-dirs: local directory {local_dir} does not exist, skipping.",
                file=sys.stderr,
            )
            return 1

        locks = has_runtime_locks(local_dir)
        if locks and not force:
            lock_names = ", ".join(sorted({p.name for p in locks}))
            print(
                f"setup-user-dirs: runtime lock file(s) detected in {local_dir} ({lock_names}). "
                f"Close the application first or pass --force.",
                file=sys.stderr,
            )
            return 1

        final_template = template_path_for(home_dir, rel)
        staging_template = (
            final_template.parent
            / f"{final_template.name}.tmp.{os.getpid()}.{int(time.time())}"
        )
        backup_template = (
            final_template.parent
            / f"{final_template.name}.bak.{os.getpid()}.{int(time.time())}"
        )

        try:
            print(f"Syncing {local_dir} -> {final_template} ...", flush=True)
            final_template.parent.mkdir(parents=True, exist_ok=True)
            sync_directory_contents(local_dir, staging_template)
            now_ts = time.time()
            write_stamp(staging_template, now_ts)

            had_old = False
            if final_template.exists() or final_template.is_symlink():
                final_template.rename(backup_template)
                had_old = True

            staging_template.rename(final_template)
            write_stamp(local_dir, now_ts)

            if had_old:
                if backup_template.is_dir() and not backup_template.is_symlink():
                    shutil.rmtree(backup_template, ignore_errors=True)
                else:
                    backup_template.unlink(missing_ok=True)

            print(f"Done: {final_template} (stamp={now_ts:.6f})", flush=True)
        except OSError as exc:
            shutil.rmtree(staging_template, ignore_errors=True)
            print(f"setup-user-dirs: write-back failed for {rel}: {exc}", file=sys.stderr)
            return 1

    return 0


def get_host_identifiers() -> tuple[str, str]:
    raw_host = socket.gethostname().strip().lower()
    fqdn = socket.getfqdn().strip().lower()

    if "." not in fqdn or fqdn == "localhost":
        if "." in raw_host:
            fqdn = raw_host
        else:
            try:
                res = subprocess.run(
                    ["hostname", "-f"],
                    capture_output=True,
                    text=True,
                    timeout=2,
                    check=False,
                )
                out = res.stdout.strip().lower()
                if res.returncode == 0 and "." in out:
                    fqdn = out
            except OSError:
                pass

    short = raw_host.split(".")[0] if raw_host else fqdn.split(".")[0]
    return short, fqdn


def section_priority(section: str, short: str, fqdn: str) -> tuple[int, int] | None:
    sec = section.strip().lower()
    if not sec:
        return None

    if sec == "default":
        return (1, 0)

    if sec == short:
        return (4, len(sec))
    if fqdn and sec == fqdn:
        return (5, len(sec))

    if any(ch in sec for ch in ("*", "?", "[")):
        if fnmatch.fnmatchcase(short, sec) or (fqdn and fnmatch.fnmatchcase(fqdn, sec)):
            return (3, len(sec))
        return None

    domain = sec.lstrip(".")
    if fqdn and "." in domain and fqdn.endswith(f".{domain}"):
        return (2, len(domain))

    return None


def resolve_ini_paths(config_file: Path) -> tuple[list[str], dict[Path, str]]:
    if not config_file.is_file():
        return [], {}

    parser = configparser.ConfigParser(
        allow_no_value=True,
        delimiters=("=",),
        comment_prefixes=("#", ";"),
        inline_comment_prefixes=("#", ";"),
    )
    parser.optionxform = str  # type: ignore[method-assign]
    parser.read(config_file, encoding="utf-8")

    short, fqdn = get_host_identifiers()

    matched: list[tuple[tuple[int, int], str]] = []
    for section in parser.sections():
        prio = section_priority(section, short, fqdn)
        if prio is not None:
            matched.append((prio, section))

    matched.sort(key=lambda item: item[0])

    active_paths: dict[Path, str] = {}
    applied_sections: list[str] = []

    for _, section in matched:
        applied_sections.append(section)
        for raw_entry in parser.options(section):
            entry = raw_entry.strip()
            if not entry:
                continue

            is_exclude = entry.startswith("!")
            remainder = entry[1:].strip() if is_exclude else entry

            target_type = "local"
            if remainder.startswith("cache:"):
                target_type = "cache"
                path_str = remainder[len("cache:"):].strip()
            elif remainder.startswith("template:"):
                target_type = "template"
                path_str = remainder[len("template:"):].strip()
            elif remainder.startswith("templated:"):
                target_type = "template"
                path_str = remainder[len("templated:"):].strip()
            elif remainder.startswith("local:"):
                target_type = "local"
                path_str = remainder[len("local:"):].strip()
            else:
                path_str = remainder

            if not path_str:
                continue

            rel = Path(path_str)
            if rel.is_absolute() or ".." in rel.parts:
                print(
                    f"setup-user-dirs: ignoring unsafe path '{entry}' in [{section}]",
                    file=sys.stderr,
                )
                continue

            if is_exclude:
                active_paths.pop(rel, None)
            else:
                active_paths[rel] = target_type

    return applied_sections, active_paths


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    skel_base = (
        args.skel_base
        if args.skel_base is not None
        else args.config_file.parent.parent / "skel"
    )

    if args.dry_run:
        short, fqdn = get_host_identifiers()
        sections, paths = resolve_ini_paths(args.config_file)
        print(f"Host: short={short!r}, fqdn={fqdn!r}")
        print(f"Config: {args.config_file}")
        print(f"Skel fallback: {skel_base}")
        print(f"Matched sections (low -> high priority): {sections}")
        print("Effective redirected paths:")
        print(f"  - [cache] {CACHE_DIR_NAME} -> {args.admin_cache_base}/<user>/{CACHE_DIR_NAME}")
        for rel_path, target_type in paths.items():
            if rel_path == Path(CACHE_DIR_NAME):
                continue
            base = args.admin_cache_base if target_type == "cache" else args.admin_local_base
            extra = (
                f" (template: $HOME/{rel_path.parent / (rel_path.name + '.template')})"
                if target_type == "template"
                else ""
            )
            print(f"  - [{target_type}] {rel_path} -> {base}/<user>/{rel_path}{extra}")
        return 0

    home_str = os.environ.get("HOME", "")
    home_dir = Path(home_str) if home_str else Path.home()

    if not str(home_dir).startswith(args.remote_home_prefix):
        return 0

    fallback_bases = (
        tuple(args.fallback_bases) if args.fallback_bases else DEFAULT_FALLBACK_BASES
    )
    username = os.environ.get("USER") or getpass.getuser()
    uid = os.getuid()

    _, configured_paths = resolve_ini_paths(args.config_file)

    if args.write_back_paths or args.write_back_all:
        if not args.admin_local_base:
            print("setup-user-dirs: --admin-local-base is required for --write-back.", file=sys.stderr)
            return 1
        try:
            local_base = resolve_local_base(
                username=username,
                uid=uid,
                admin_base=args.admin_local_base,
                fallback_bases=fallback_bases,
                fallback_prefix="local",
            )
        except OSError as exc:
            print(f"setup-user-dirs: {exc}", file=sys.stderr)
            return 1

        return perform_write_back(
            home_dir=home_dir,
            local_base=local_base,
            configured_paths=configured_paths,
            requested_paths=args.write_back_paths,
            write_back_all=args.write_back_all,
            force=args.force,
        )

    try:
        cache_base = resolve_local_base(
            username=username,
            uid=uid,
            admin_base=args.admin_cache_base,
            fallback_bases=fallback_bases,
            fallback_prefix="cache",
        )
        xdg_cache_dir = cache_base / CACHE_DIR_NAME
        ensure_symlink(home_dir / CACHE_DIR_NAME, xdg_cache_dir, migrate_existing=False)

        local_base: Path | None = None
        local_data_root = ""
        if args.admin_local_base:
            local_base = resolve_local_base(
                username=username,
                uid=uid,
                admin_base=args.admin_local_base,
                fallback_bases=fallback_bases,
                fallback_prefix="local",
            )
            local_data_root = str(local_base)

        for rel_path, target_type in configured_paths.items():
            if rel_path == Path(CACHE_DIR_NAME):
                continue
            if target_type == "cache":
                ensure_symlink(
                    link_path=home_dir / rel_path,
                    target_path=cache_base / rel_path,
                    migrate_existing=False,
                )
            elif local_base is not None:
                if target_type == "template":
                    ensure_templated_dir(
                        home_dir=home_dir,
                        rel_path=rel_path,
                        local_target=local_base / rel_path,
                        skel_base=skel_base,
                        progress=args.progress,
                    )
                else:
                    ensure_symlink(
                        link_path=home_dir / rel_path,
                        target_path=local_base / rel_path,
                        migrate_existing=True,
                        progress=args.progress,
                        label=str(rel_path),
                    )

    except OSError as exc:
        print(f"setup-user-dirs: {exc}", file=sys.stderr)
        return 1

    print(f"CACHE_DIR={xdg_cache_dir}")
    if local_data_root:
        print(f"LOCAL_DIR={local_data_root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
