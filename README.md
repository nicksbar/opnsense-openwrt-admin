# OpenWrt Admin for OPNsense

Manage an OpenWrt AP fleet from the OPNsense web interface: understand clients,
review shared configuration, collect diagnostics, and plan package requirements
without visiting each device separately.

**Status: development integration targeting a community plugin.** This fork is
not an officially accepted OPNsense community plugin or a hardware certification.
Gitea is the primary development home. Upstream contribution is a staged goal;
see [community readiness](docs/COMMUNITY_READINESS.md).
Deferred [native security](https://github.com/nicksbar/opnsense-openwrt-admin/issues/2),
[local packaging](https://github.com/nicksbar/opnsense-openwrt-admin/issues/3),
[community integration](https://github.com/nicksbar/opnsense-openwrt-admin/issues/4)
and [retention](https://github.com/nicksbar/opnsense-openwrt-admin/issues/5)
gates are tracked on GitHub. They remain open without holding completed Gitea
implementation issues open. Local plugin development does not require community
admission; no acceptance or certification is implied.

## What you can do today

### See the fleet and its clients

- **Inventory and dashboard:** register devices and inspect polled availability,
  uptime, load, memory, firmware and hardware information over SSH.
- **Clients:** view wireless associations across APs, signal and traffic counters,
  with refresh-persistent text search for clients, APs and networks.
- **DHCP identity hints:** enrich observed clients with configured OPNsense IPv4
  lease/reservation names from Kea, ISC or dnsmasq. APs need not run DHCP.
  Sources and incomplete lookups are reported; a lease never invents a wireless
  association. IPv6 identity joining is not implemented.
- **Historical statistics:** compare hourly RAM headroom minima/means, load and
  disk peaks per AP, plus client counts and signal trends by network/time range.
  [Resource history](docs/RESOURCE_HISTORY.md) starts after upgrading, with bounded
  retention and explicit gaps/unsupported values. These are observations, not a site survey
  or a guarantee of coverage, throughput or roaming success.

### Review and manage shared settings

- **Configuration profiles:** selectively import supported radio, Wi-Fi, roaming,
  network/VLAN, firewall and system settings. Unselected settings stay unmanaged.
- **AP groups:** assign profile intent and multiple AP members, map radios,
  compare per-device changes and resolve ownership conflicts before applying.
- **Guarded configuration apply:** reviewed, canary-first sequential changes use
  native rpcd staging and timed rollback, with reachability/effective-setting/BSS
  checks before confirmation. A failed gate stops the remaining rollout;
  earlier successful devices are not automatically rolled back.
- **Package intent:** import and edit required/forbidden packages, associate them
  with groups, and compare installed APK/opkg inventory and hardware constraints.
  Full/basic wpad conflicts and firmware/core-package changes are surfaced.
  **This is planning, not an install/remove or firmware flashing service.**

See [health and memory interpretation](docs/OBSERVABILITY.md) for current metric
semantics and what Stats does—and does not—retain.

### Diagnose and retain evidence

- **Fleet diagnostic jobs:** bounded background read-only collection with durable
  request IDs, per-AP progress, overlap protection and sequential verification.
  Interrupted diagnostic jobs can be explicitly closed without claiming success
  or retrying them. Completed jobs can be archived; history supports pagination
  and export. Archiving preserves records and does not free retained capacity.
- **Diagnostic reports:** bounded history, private downloads and cross-AP
  log-category correlation. A saved observation is not a passed health check.
- **Centralized logging:** searchable bounded AP history using native syslog-ng,
  reversible forwarding and optional host-key-pinned SSH tunnels. Legacy UDP
  forwarding is unencrypted. Masking cannot recognize every arbitrary secret.
- **SSH login keys:** use a plugin-managed ed25519 keypair or an existing system
  key authorized on the AP. Login authorization is separate from host identity.
- **SSH host identity:** discover candidate fingerprints from Inventory, then
  explicitly enroll or rotate an independently verified key. Polling never
  silently trusts a new host; stale confirmations and changed keys fail closed.
  Private bounded audit records distinguish pending and completed operations.

Details: [configuration](docs/CONFIGURATION_PROFILES.md) ·
[packages](docs/FLEET_PACKAGE_PROFILES.md) · [fleet jobs](docs/FLEET_JOBS.md) ·
[diagnostics](docs/OUTAGE_DIAGNOSTICS.md) · [logging](docs/AP_LOGGING.md).

## Screenshots

Screenshots of the installed UI with identifying details masked.

### Inventory and centralized logging

![Inventory and logging controls; device rows masked](docs/images/inventory.png)

### Fleet clients and filtering

![Clients search and traffic columns; client and AP identities masked](docs/images/clients.png)

## Important limits

- Package installation/removal, custom firmware builds and firmware flashing
  remain **disabled**. UCI rollback cannot recover a broken package transaction
  or failed firmware boot.
- Whole-configuration cloning and blanket package upgrades are quarantined.
- Configuration groups currently support one group per AP, up to eight APs.
  Radio/network mappings require review; mixed hardware is not automatically
  interchangeable.
- History has finite active/retained limits. Capacity warnings do not implement
  safe rotation or deletion; retained-history maintenance remains unfinished.
- Security review is ongoing: restricted-account HTTP acceptance, clean package
  lifecycle and native SSH trust UI acceptance remain gates. Do not treat this as an independently audited production release.
- Test fixtures are not real-device certification. See the
  [compatibility matrix](docs/COMPATIBILITY.md) and
  [validation matrix](docs/VALIDATION_MATRIX.md) for evidence and unverified cases.
  Contributors testing #10/#48 should use the
  [boundary acceptance runbook](docs/NATIVE_ACCEPTANCE.md), not production APs
  or owner sessions as substitute test fixtures.

## Architecture

```text
OPNsense web UI (PHP/Volt)
    └─ OPNsense API controllers / ACL
         └─ BrokerClient → fixed configd action → private Unix IPC
                                                   └─ Python worker → SSH → OpenWrt devices
```

The broker polls devices (default every 60 seconds) and keeps local state in
`/var/db/openwrt-admin/state.sqlite`. Policy and fleet evidence have separate
private storage; not all operational state is included in config.xml backups.
Management payloads use private one-time request files; only a random request
identifier enters configd arguments/logs. Management stays on root-private Unix sockets; there is no TCP listener. Native rc.d controls the worker lifecycle.
Worker, logging and policy consumers read a private, versioned template-generated
snapshot rather than the full firewall configuration. The fixed generator uses
native OPNsense Config/Template modules, private staging and atomic publication.
The snapshot includes the managed SSH key and must remain root-only; generation
failure is not permission to fall back to config.xml.

## Requirements and installation

On OPNsense, the current implementation needs Python 3, native PHP/MVC and
configd integration, and an SSH key authorized on managed devices. On OpenWrt it needs SSH and ubus; Wi-Fi visibility
also depends on available hostapd/driver capabilities. Optional components are
not silently installed. Discover device capabilities before assigning intent.

Download a versioned release archive and its checksum, verify and extract it on
OPNsense, then run as root from the extracted directory (**no Git required**):

```sh
sh install.sh          # preview
sh install.sh --apply  # confirm, back up, install or upgrade
```

For upgrades, download and verify the next release and run the same commands. No AP agent, firmware update
or new firewall port is needed. Dependencies must already be installed.
See [installation and recovery](docs/DEPLOYMENT.md) and [release policy](docs/RELEASING.md) for prerequisites and first use.
This is a source installer, not yet a supported community package; native install,
upgrade and recovery acceptance remain tracked in the validation matrix.

Open **Services → OpenWrt Admin** (`/ui/openwrtadmin`) after installation.

## Security and backups

Only trusted AP administrators should receive the current coarse plugin
management privilege; there is no read-only operator role. The worker has no
production TCP listener. Management uses a fixed configd action and root-private
Unix sockets; never publish or relax their permissions. Root and the trusted
web execution identity remain trusted; this is not protection against a
compromised privileged application. Web authentication and CSRF remain required.

Polling uses strict SSH host verification. Use **SSH host identity** in Inventory
to discover candidates and enroll or rotate one independently verified SHA256
fingerprint. Discovery never establishes trust. Existing trusted entries remain
valid; new APs cannot poll until enrolled. See [SSH trust](docs/SSH_TRUST.md).
A changed key is rejected, not an invitation to disable checking.
Plugin-managed private keys are stored in config.xml and therefore configuration
backups. Protect those backups and the separate private journals/databases.
See [security boundaries and remaining acceptance](docs/SECURITY.md).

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

## Client search and names

Search Clients by hostname, MAC, IP, description or AP/network. Names come from
configured IPv4 DHCP sources (Kea, ISC or dnsmasq); unavailable or conflicting
sources are labelled rather than guessed. [Identity sources and limits](docs/CLIENT_IDENTITIES.md).

## Testing

Offline regression tests under `tests/` cover configuration, fleet history,
private IPC/generated snapshots, storage permissions and SSH enrollment/rotation.
They use synthetic state and mocked services; OpenSSH-specific tests require the
native tools and may skip when unavailable. PHP fixtures need PHP. No CI test
should contact an AP or use live credentials.

```sh
bash scripts/check.sh
```

Offline tests are not native, browser or package acceptance. See the
[validation matrix](docs/VALIDATION_MATRIX.md) and
[SSH acceptance checklist](docs/SSH_TRUST.md#acceptance-and-recovery-checklist).

# AI Disclosure

Codex 5.4 was used for this project, mainly for OPNSense plugin platform compliance, the implementation of test cases, and general code review. Git commit messages were summarized using VSCode's git commit message summary tool.

Additional refinement has used OpenClaw-assisted Codex sessions for implementation,
validation and documentation. See contributor guidance for per-change disclosure.
