#!/usr/bin/env python3
"""
Richtet lokale Cache- und State/Data-Verzeichnisse fuer Remote-Homes (NFS) ein.
Liest eine zentrale INI-Datei mit [default], Domain-Suffixen ([jaison.ch]),
Wildcards ([ws-*]) und Hostnamen ([pc01] / [pc01.jaison.ch]).

Unterstuetzt:
  - Normale Pfade -> <admin-local-base>/<username>/<path> (inkl. Migration)
  - cache:<pfad>  -> <admin-cache-base>/<username>/<path> (Wegwerf-Daten, ohne Migration)
  - !<pfad>       -> Schliesst einen geerbten Pfad wieder aus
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
DIR_MODE = 0o700


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Set up local XDG cache and persistent state directories for remote homes."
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
    return parser.parse_args(argv)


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


def ensure_symlink(
    link_path: Path,
    target_path: Path,
    migrate_existing: bool = False,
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


def get_host_identifiers() -> tuple[str, str]:
    """Ermittelt (short_hostname, fqdn) in Kleinbuchstaben inkl. hostname -f Fallback."""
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
    """
    Prueft, ob eine INI-Sektion auf den Host passt, und gibt einen Sortierschluessel
    (Stufe, Laenge) zurueck. Hoehere Werte = hoehere Prioritaet. None = passt nicht.
    """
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
    """
    Parst die INI-Datei und liefert (angewandte_sektionen, {rel_path: target_type}).
    target_type ist entweder "local" oder "cache".
    """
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

    if args.dry_run:
        short, fqdn = get_host_identifiers()
        sections, paths = resolve_ini_paths(args.config_file)
        print(f"Host: short={short!r}, fqdn={fqdn!r}")
        print(f"Config: {args.config_file}")
        print(f"Matched sections (low -> high priority): {sections}")
        print("Effective redirected paths:")
        for rel_path, target_type in paths.items():
            base = args.admin_cache_base if target_type == "cache" else args.admin_local_base
            print(f"  - [{target_type}] {rel_path} -> {base}/<user>/{rel_path}")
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

    try:
        local_cache = resolve_local_base(
            username=username,
            uid=uid,
            admin_base=args.admin_cache_base,
            fallback_bases=fallback_bases,
            fallback_prefix="cache",
        )
        ensure_symlink(home_dir / CACHE_DIR_NAME, local_cache, migrate_existing=False)

        _, configured_paths = resolve_ini_paths(args.config_file)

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
            if target_type == "cache":
                ensure_symlink(
                    link_path=home_dir / rel_path,
                    target_path=local_cache / rel_path,
                    migrate_existing=False,
                )
            elif local_base is not None:
                ensure_symlink(
                    link_path=home_dir / rel_path,
                    target_path=local_base / rel_path,
                    migrate_existing=True,
                )

    except OSError as exc:
        print(f"setup-user-dirs: {exc}", file=sys.stderr)
        return 1

    print(f"CACHE_DIR={local_cache}")
    if local_data_root:
        print(f"LOCAL_DIR={local_data_root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
