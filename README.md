# opnsense-openwrt-admin

OPNsense plugin for managing a fleet of OpenWrt access points and routers from a central firewall UI.

## Features

- **Router inventory** — register OpenWrt routers by address, with live status polling (load, uptime, memory, firmware version, hardware model)
- **Wi-Fi client visibility** — see all associated clients across all APs in one table, with signal strength, throughput, and DHCP hostname enrichment
- **Historical stats** — graph hourly client counts and signal quality per Wi-Fi network over time, filterable by AP, network, and time window
- **Configuration profiles** — selectively import settings, assign profiles to AP groups, review per-AP changes, and apply sequentially with timed rollback
- **Centralized logs** — bounded AP history, filtered pagination, reversible forwarding, and optional host-key-pinned SSH tunnels
- **Read-only diagnostics** — durable background collection jobs, per-AP evidence, explicit interruption recovery, and non-destructive archival
- **Package planning** — compare required/forbidden packages and hardware constraints; package and firmware execution remain disabled
- **Managed SSH keypair** — generate a dedicated ed25519 keypair stored in the plugin config; or use any existing system key

## Architecture

```
OPNsense web UI (PHP/Volt)
    └─ REST API (PHP controllers)
         └─ BrokerClient → HTTP → broker daemon (Python)
                                       └─ SSH → OpenWrt routers
```

The **broker** (`broker.py`) is a long-running Python daemon that:
- Polls each router via SSH every `poll_interval_seconds` (default 60 s)
- Stores live state and config backups in a local SQLite database (`/var/db/openwrt-admin/state.sqlite`)
- Exposes a localhost-only HTTP API on `127.0.0.1:9783`

## Requirements

On **OPNsense**:
- Python 3 at `/usr/local/bin/python3`
- `curl` (for broker control script)
- SSH key authorized on each managed router

On each **OpenWrt router**:
- SSH daemon running on port 22 (default)
- `ubus` available (standard on OpenWrt)
- `hostapd` (for Wi-Fi client data; optional)
- The OPNsense SSH public key in `/root/.ssh/authorized_keys` (or the configured SSH user's `authorized_keys`)

## Security considerations

### SSH host key trust on first connect

The broker uses `StrictHostKeyChecking=accept-new`, which automatically accepts and persists a router's host key the first time it connects. This is convenient but means a man-in-the-middle attacker present at initial enrollment will be permanently trusted. 

### Private key storage

The plugin-managed SSH private key is stored as plain text in `/conf/config.xml` and is included in any OPNsense configuration backup.

### Broker HTTP API

The broker listens on `127.0.0.1:9783` with no authentication. Any local process on the firewall can trigger polls or router actions. The attack surface is limited to privileged local processes, but a compromised plugin running on the same machine could interact with the broker.

## Installation

Copy the plugin files to OPNsense:

```sh
# MVC, model, and views
cp -r src/opnsense/mvc/app/ /usr/local/opnsense/mvc/app/

# Broker daemon and control script
cp -r src/opnsense/scripts/OPNsense/ /usr/local/opnsense/scripts/OPNsense/

# configd actions
cp src/opnsense/service/conf/actions.d/actions_openwrtadmin.conf \
   /usr/local/opnsense/service/conf/actions.d/
configd restart

# rc.d service script
cp src/etc/rc.d/openwrtadmin /usr/local/etc/rc.d/
chmod +x /usr/local/etc/rc.d/openwrtadmin

# Plugin hook
cp src/etc/inc/plugins.inc.d/openwrtadmin.inc /usr/local/etc/inc/plugins.inc.d/

# Rebuild menu cache
rm -f /var/lib/php/tmp/opnsense_menu_cache.xml
```

The UI is available at `/ui/openwrtadmin`.

The legacy `scripts/deploy-dev.sh` is disabled. Review the bounded release,
backup, migration and activation procedures in
[DEPLOYMENT.md](docs/DEPLOYMENT.md) before installing this fork. The manual copy
commands above describe file locations, not a safe upgrade or rollback.

## Configuration

All settings are under **Services → OpenWrt Admin → Settings**:

| Setting | Default | Description |
|---|---|---|
| Poll interval (s) | 60 | How often the broker polls each router |
| SSH connect timeout (s) | 5 | Timeout for establishing an SSH connection |
| SSH command timeout (s) | 15 | Timeout per SSH command |
| Max parallel polls | 8 | How many routers are polled concurrently |
| Config backup limit | 8 | Max historical backups per router per config type |
| Hourly stats retention (days) | 90 | How long aggregated client-count and signal history is retained before automatic cleanup |

Changes to poll interval, max parallel polls, SSH timeouts, backup limit, and hourly stats retention take effect after restarting the broker service.

Per-router settings (under **Services → OpenWrt Admin → Routers**):
- **SSH username** — defaults to `root`; change if you use a dedicated SSH user
- **SSH public key** — select the firewall key to authorize on this router
- **AP group** — manage selected settings through configuration profiles; legacy whole-config synchronization is quarantined

## Testing

The broker has a stdlib-only unit test suite under `tests/` that exercises config sync logic, backup deduplication, and SSH error classification using temporary in-memory state.

```sh
make test
# or
python3 -m unittest discover -s tests -p 'test_*.py'
```

For Python, shell and optional PHP fixtures, run `bash scripts/check.sh`.
GitHub Actions also requires PHP lint and fleet JavaScript syntax checks in an
isolated Linux container without AP credentials or deployment access. Native
OPNsense and live UI acceptance remain separate gates; see
[the validation matrix](docs/VALIDATION_MATRIX.md).

# AI Disclosure

Codex 5.4 was used for this project, mainly for OPNSense plugin platform compliance, the implementation of test cases, and general code review. Git commit messages were summarized using VSCode's git commit message summary tool.