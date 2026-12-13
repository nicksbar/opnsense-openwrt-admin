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
- **Historical statistics:** explore hourly client counts and signal trends by
  AP, wireless network and time range. These are observations, not a site survey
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

Real rendered UI captures with device rows, identifiers and the firewall account/
host shell obscured **before capture** using solid masks, not reversible blur.
Masks intentionally hide some non-identifying values too. These images show the
installed UI, not proof that every current source change is deployed.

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
identifier enters configd arguments/logs. Root-owned Unix sockets replace the
old TCP listener, with no HTTP fallback. Native rc.d controls the worker lifecycle.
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

This is not a one-command community-package installation. Read
[deployment and rollback](docs/DEPLOYMENT.md) before any install or upgrade.
**Upgrade the PHP client, configd management action, worker IPC modules and rc.d
lifecycle together**; the generated-configuration upgrade also requires its
RuntimeConfig adapter, templates and all backend consumers. See the
[coordinated snapshot upgrade](docs/DEPLOYMENT.md#private-generated-worker-configuration-issue-48).
In either case, copying only a new broker or UI file is not a supported
upgrade from the old HTTP transport. No AP-side update or new firewall port is
required. See the [transport cutover procedure](docs/DEPLOYMENT.md#management-transport-cutover).

The legacy `scripts/deploy-dev.sh` is disabled. Validate clean installation,
upgrade, removal and recovery in a disposable OPNsense environment first.
The UI lives under **Services → OpenWrt Admin** (`/ui/openwrtadmin`).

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

## Client text filtering

The Clients page supports case-insensitive literal text filtering of hostname,
MAC, IP, DHCP description, identity source and every AP/network/radio association.
Filtering is local to the current client snapshot and remains active on refresh.
It does not create associations or change DHCP/AP state; failed refreshes retain
the prior snapshot with a stale-data notice. Raw JavaScript fixtures do not
replace authenticated browser acceptance.

### DHCP identity sources

Client hints are read only from configured IPv4 sources: enabled Kea, enabled
legacy ISC interfaces, or enabled dnsmasq with an IPv4 DHCP range. Disabled
sources are not queried, so old lease files do not silently override the active
backend. Kea/dnsmasq use fixed native configd lease actions; ISC reads its fixed
lease file and honors expiry and the final record for each address.

Legacy static maps, enabled Kea reservations and enabled dnsmasq MAC-bound host
entries can supply configured hints. Static hints do not prove a current lease
or wireless association. Dynamic hints join by normalized MAC only; conflicting
enabled sources are not arbitrarily selected. Names/descriptions are sanitized
and length-bounded. Unsupported IPv6 identity and neighbor joins are not guessed.

The API reports each source's lookup status and per-field provenance. The
displayed **checked** time is the lookup time, not an AP observation, a DHCP
daemon heartbeat or a lease-renewal timestamp. Source failures/invalid records
show an incomplete-identity notice while existing wireless associations remain
visible. This is fixture-tested support, not native hardware certification.

## Testing

Offline regression tests under `tests/` cover configuration, fleet history,
private IPC/generated snapshots, storage permissions and SSH enrollment/rotation.
They use synthetic state and mocked services; OpenSSH-specific tests require the
native tools and may skip when unavailable. PHP fixtures need PHP. No CI test
should contact an AP or use live credentials.

Recommended checks:

```sh
bash scripts/check.sh
python3 scripts/check_ui_scripts.py
```

For native framework, HTTP authorization, SSH trust and package lifecycle gates,
see the [validation matrix](docs/VALIDATION_MATRIX.md) and
[SSH acceptance checklist](docs/SSH_TRUST.md#acceptance-and-recovery-checklist).
These are separate evidence levels, not implied by an offline pass. The unit
suite alone can also be run with:

```sh
make test
# or
python3 -m unittest discover -s tests -p 'test_*.py'
```

For Python, shell and optional PHP fixtures, run `bash scripts/check.sh`.
Hosted CI also requires PHP lint and fleet JavaScript syntax checks in an
isolated Linux container without AP credentials or deployment access. Native
OPNsense and live UI acceptance remain separate gates; see
[the validation matrix](docs/VALIDATION_MATRIX.md).

# AI Disclosure

Codex 5.4 was used for this project, mainly for OPNSense plugin platform compliance, the implementation of test cases, and general code review. Git commit messages were summarized using VSCode's git commit message summary tool.

Additional refinement has used OpenClaw-assisted Codex sessions for implementation,
validation and documentation. See contributor guidance for per-change disclosure.
