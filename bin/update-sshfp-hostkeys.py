#!/usr/bin/env python3
import argparse
import base64
import hashlib
import subprocess
import sys

# Mapping von SSH-Key-Typen auf die offiziellen RFC 4255 / RFC 6594 / RFC 7479 Algorithmus-Nummern
SSHFP_ALGOS = {
    "ssh-rsa": 1,
    "ssh-dss": 2,
    "ecdsa-sha2-nistp256": 3,
    "ecdsa-sha2-nistp384": 3,
    "ecdsa-sha2-nistp521": 3,
    "ssh-ed25519": 4,
    "sk-ecdsa-sha2-nistp256@openssh.com": 3,
    "sk-ssh-ed25519@openssh.com": 4,
}

def run_cmd(cmd, input_data=None, check=True):
    """Hilfsfunktion zum Ausführen von Systembefehlen."""
    result = subprocess.run(
        cmd,
        input=input_data,
        text=True,
        capture_output=True
    )
    if check and result.returncode != 0:
        raise RuntimeError(f"Befehl fehlgeschlagen: {' '.join(cmd)}\nFehler: {result.stderr.strip()}")
    return result

def get_remote_sshfp(fqdn, port=22, sha256_only=True):
    """Scannt den Zielhost via ssh-keyscan und berechnet die SSHFP-Records direkt in Python."""
    scan_cmd = ["ssh-keyscan", "-p", str(port), "-T", "5", fqdn]
    scan_res = run_cmd(scan_cmd, check=False)
    
    lines = [line.strip() for line in scan_res.stdout.splitlines() if line.strip() and not line.startswith("#")]
    if not lines:
        raise RuntimeError(f"Konnte keine SSH-Keys von {fqdn}:{port} abrufen (Host nicht erreichbar oder Port falsch?).")

    records = []
    for line in lines:
        # Format von ssh-keyscan: <hostname> <key-type> <base64-key> [comment]
        parts = line.split()
        if len(parts) < 3:
            continue

        key_type = parts[1]
        key_b64 = parts[2]

        algo_num = SSHFP_ALGOS.get(key_type)
        if not algo_num:
            continue

        try:
            key_blob = base64.b64decode(key_b64)
        except Exception:
            continue

        # SHA-256 (Fingerprint-Typ 2)
        fp_sha256 = hashlib.sha256(key_blob).hexdigest().upper()
        records.append(f"{algo_num} 2 {fp_sha256}")

        # Optional SHA-1 (Fingerprint-Typ 1)
        if not sha256_only:
            fp_sha1 = hashlib.sha1(key_blob).hexdigest().upper()
            records.append(f"{algo_num} 1 {fp_sha1}")

    return sorted(list(set(records)))

def find_ipa_zone(fqdn):
    """Ermittelt die passende DNS-Zone in FreeIPA für den gegebenen FQDN."""
    res = run_cmd(["ipa", "dnszone-find", "--raw", "--pkey-only"])
    zones = []
    for line in res.stdout.splitlines():
        line = line.strip()
        if line.startswith("idnsname:"):
            zone = line.split(":", 1)[1].strip().rstrip(".")
            zones.append(zone)

    fqdn_clean = fqdn.rstrip(".")
    matching_zones = [z for z in zones if fqdn_clean.endswith("." + z)]
    if not matching_zones:
        raise RuntimeError(f"Keine passende FreeIPA DNS-Zone für '{fqdn}' gefunden.")

    best_zone = max(matching_zones, key=len)
    record_name = fqdn_clean[:-(len(best_zone) + 1)]
    return best_zone, record_name

def get_current_ipa_sshfp(zone, record_name):
    """Liest bestehende SSHFP-Records des Hosts aus FreeIPA aus."""
    res = run_cmd(["ipa", "dnsrecord-show", zone, record_name, "--raw"], check=False)
    if res.returncode != 0:
        return None

    current = []
    for line in res.stdout.splitlines():
        line = line.strip()
        if line.startswith("sshfprecord:"):
            current.append(line.split(":", 1)[1].strip().upper())
    return sorted(current)

def main():
    parser = argparse.ArgumentParser(description="Aktualisiert und bereinigt SSHFP-Records im FreeIPA DNS.")
    parser.add_argument("hostname", help="FQDN des Zielhosts (z.B. cache.famst.jaison.ch)")
    parser.add_argument("-p", "--port", type=int, default=22, help="SSH-Port (Standard: 22)")
    parser.add_argument("--include-sha1", action="store_true", help="Auch veraltete SHA-1 Records behalten/eintragen")
    parser.add_argument("--clear", action="store_true", help="Alle vorhandenen SSHFP-Records dieses Hosts im DNS löschen")
    parser.add_argument("--dryrun", action="store_true", help="Nur anzeigen, was geändert würde")
    args = parser.parse_args()

    fqdn = args.hostname.rstrip(".")

    try:
        run_cmd(["klist", "-s"])
    except RuntimeError:
        print("Fehler: Kein gültiges Kerberos-Ticket gefunden. Bitte zuerst 'kinit' ausführen.", file=sys.stderr)
        sys.exit(1)

    try:
        zone, record_name = find_ipa_zone(fqdn)
        print(f"[*] Gefundene IPA-Zone: '{zone}' | Record-Name: '{record_name}'")

        current_records = get_current_ipa_sshfp(zone, record_name)

        if args.clear:
            new_records = []
        else:
            print(f"[*] Scanne SSH-Keys von {fqdn}:{args.port} ...")
            new_records = get_remote_sshfp(fqdn, port=args.port, sha256_only=not args.include_sha1)
            if not new_records:
                print("Keine passenden SSHFP-Records generiert.", file=sys.stderr)
                sys.exit(1)

        if (current_records or []) == new_records:
            print("[OK] SSHFP-Records im FreeIPA DNS sind bereits aktuell/sauber. Keine Änderung nötig.")
            sys.exit(0)

        current_set = set(current_records or [])
        new_set = set(new_records)

        to_remove = sorted(current_set - new_set)
        to_add = sorted(new_set - current_set)

        if to_remove:
            print("\nFolgende veraltete/orphaned Records werden ENTFERNT:")
            for r in to_remove:
                print(f"  - {r}")

        if to_add:
            print("\nFolgende neue Records werden HINZUGEFÜGT:")
            for r in to_add:
                print(f"  + {r}")

        if args.dryrun:
            print("\n[DRYRUN] Es wurden keine Änderungen am FreeIPA DNS vorgenommen.")
            sys.exit(0)

        print("\n[*] Aktualisiere FreeIPA DNS...")
        if current_records is None:
            cmd = ["ipa", "dnsrecord-add", zone, record_name]
            for r in new_records:
                cmd.extend(["--sshfp-rec", r])
            run_cmd(cmd)
        else:
            cmd = ["ipa", "dnsrecord-mod", zone, record_name]
            if not new_records:
                cmd.append("--sshfp-rec=")
            else:
                for r in new_records:
                    cmd.extend(["--sshfp-rec", r])
            run_cmd(cmd)

        print("[OK] FreeIPA DNS erfolgreich aktualisiert und bereinigt!")

    except Exception as e:
        print(f"\n[FEHLER] {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
