# sync-local-groups

Automatic synchronization of local Linux system groups (`/etc/group`) for centrally managed user accounts (e.g., **FreeIPA** or **SSSD**) upon login via PAM (`pam_exec.so`) or manual CLI execution.

## Overview & How It Works

When using centralized directory services such as FreeIPA, users logging into local workstations or servers often require membership in local system groups (e.g., `audio`, `video`, `kvm`, `libvirt`, `docker`, `plugdev`) to access local hardware or services.

`sync-local-groups.py` resolves this dynamically when a user session is opened (`PAM_TYPE=open_session`):

1. **Group Discovery:** Retrieves all effective groups for the user (FreeIPA + local via NSS) as well as current local group memberships from `/etc/group`.
2. **Rule Evaluation:** Evaluates the configuration file `<SCRIPTS_BASE_DIR>/etc/ipa-local-groups.conf` (default: `/usr/share/scripts/etc/ipa-local-groups.conf`) from top to bottom (**"Last Match Wins"**).
3. **Synchronization:**
   * Missing local groups are added via `usermod -aG`.
   * Explicitly negated groups (`!group`) are removed via `gpasswd -d`.
   * Groups that do not exist on the local host are silently ignored.
4. **Logging:** All applied membership changes are logged to `syslog` (`LOG_INFO`).

## Repository & Remote Layout

Binaries and configuration files are **not** copied into `/usr/local/bin` or `/etc/security` during installation. Instead, they are referenced directly from a shared remote base path (controlled via `SCRIPTS_BASE_DIR`, default `/usr/share/scripts`):

| File | Remote Path (Default) | Description |
| :--- | :--- | :--- |
| `bin/sync-local-groups.py` | `/usr/share/scripts/bin/sync-local-groups.py` | Main script for evaluating and applying group memberships |
| `etc/ipa-local-groups.conf` | `/usr/share/scripts/etc/ipa-local-groups.conf` | Rule set for user and group mappings |
| `setup/install-sync-local-groups.sh` | *(repository only)* | Configures the PAM hook pointing to `SCRIPTS_BASE_DIR/bin/sync-local-groups.py` |
| `setup/uninstall-sync-local-groups.sh` | *(repository only)* | Removes the PAM hook without touching remote files |
| `sync-local-groups.README.md` | *(repository only)* | Documentation for this tool |

## Prerequisites

* Python 3 (`python3`)
* Standard user management utilities (`usermod`, `gpasswd`)
* PAM with `pam_exec.so`
* Reachable remote directory at `SCRIPTS_BASE_DIR` (default: `/usr/share/scripts`) with `bin/` and `etc/`
* Root privileges (`sudo`) for PAM setup and production execution

## Installation

1. Make the setup scripts executable and run the installer as `root` (no local binary or config copies are created):

   ```sh
   chmod +x setup/install-sync-local-groups.sh setup/uninstall-sync-local-groups.sh
   sudo ./setup/install-sync-local-groups.sh
