# Deployment engineering reference

Historical rollout procedures and scoped developer helpers. **For current installation,
use [the installation guide](DEPLOYMENT.md).** Old issue numbers and rollout steps
are background, not prerequisites for new users.

# Safe deployment: staging and narrow transactional activation

The old `scripts/deploy-dev.sh` is disabled. It previously deleted installed
plugin directories before linting replacements, and suppressed restart errors.
Do not use an older copy of that script to deploy this fork.

## Management transport cutover

Current source uses configd/private Unix IPC, not loopback HTTP. Older narrow
broker/template-only transactions below are **not sufficient to migrate an
HTTP-based installation**. Do not mix old PHP clients with the new worker or
upgrade only broker.py. This remains a reviewed, operator-authorized rollout,
not a generic clean-install command or a certified community package.

Install the following as one coordinated plugin-owned change:

- `BrokerClient.php`: fixed configd caller and private request staging.
- `actions_openwrtadmin.conf`: the fixed `management` action and group gate.
- `worker_management.py`, `worker_ipc.py`, `worker_status.py` and `broker.py`.
- Native `etc/rc.d/openwrtadmin` and its delegating `brokerctl.sh`.

The release builder includes tracked IPC modules and the native action/service
files. `policy_rollout.py` recognizes the relevant scoped paths and checks private
worker health; `transaction.py` also uses private health, but retains its narrower
file scope and cannot perform the initial coordinated migration by itself.
The status-only example action is optional, not the management transport.

Before activation, verify exact installed hashes, lint staged sources, exclude
active/queued applies and fleet jobs, and retain restricted source/mode manifests
and consistent SQLite snapshots. Hold the existing operation/deployment locks.
Stop the worker before replacement, reload configd's action registration, then
start the worker using rc.d. Startup creates/checks root 0700 runtime storage and
www 0700 request staging; sockets and request files must be 0600. Do not manually
make these writable to other users or expose another listening port.

Verify real PHP/configd/worker status and read-only inventory/client/fleet queries,
unchanged AP reachability and retained history, absence of TCP port 9783, denial
of unprivileged socket access and fail-closed missing-worker behavior. Check the
authenticated browser and negative CSRF cases separately from CLI tests.

On failure, stop the new worker, restore the coordinated source set and modes,
reload configd and restart the previous worker. Preserve newer journals/history;
never blindly replay an uncertain operation. Reboot persistence and clean-install,
removal and package-build acceptance remain separate validation gates. No AP
firmware/package update or AP configuration change is needed for this cutover.

## Offline release preparation

Run `./scripts/check.sh`, then:

```
python3 scripts/release.py build /tmp/openwrt-admin-release-UNIQUE
python3 scripts/release.py verify /tmp/openwrt-admin-release-UNIQUE
python3 scripts/release.py plan /tmp/openwrt-admin-release-UNIQUE --root /path/to/test-root
```

Build includes only Git-tracked files under explicit plugin-owned paths. It
excludes untracked configs, keys, databases and Python cache files. Keep the
checkout clean: `commit` identifies HEAD, but hashes describe the actual staged
bytes, including any working-tree edits. Bundles must live outside the checkout.
An existing output directory is never overwritten. File modes are explicit.

Verify rejects payload tampering, duplicate/unmanaged destinations, unlisted
files, and symlinks. These checks detect corruption, NOT authenticity: use a
trusted bundle/manifest transfer and review its provenance. This is not signing.

Plan validates the bundle, then reports create/replace/unchanged, current and
proposed hashes. It does not copy, remove, restart, or read firewall credentials.
No removed/extra installed file is automatically deleted. No SSH transport is
built in; target `/` refers to the machine where the command is run.

## Required before enabling live installation (issue #7 remains open)

1. Snapshot installed file hashes and check drift against the approved baseline.
   Inspect OPNsense version, free storage, ownership and active service state.
2. Capture a restricted local backup of managed files with original ownership,
   mode and missing-file markers. Preserve all unknown installed files.
3. Snapshot `/var/db/openwrt-admin/state.sqlite` using SQLite's backup API (not a
   naked copy of an active WAL database). Protect AP credentials/config snapshots
   contained in that DB; never commit or display its contents. Preserve config.xml
   and managed keys under restricted backup policy if deployment needs them.
4. Lint all staged PHP files on the matching OPNsense PHP runtime, parse XML,
   compile Python into a temporary cache and syntax-check shell scripts BEFORE
   replacing installed files. Do not run the broker against live APs for testing.
5. Require an explicit approved release/plan, detect changed destinations since
   preflight, serialize deployment, then replace only manifest-listed files.
6. Activate only necessary plugin services. Do not blindly restart firewall,
   DHCP, syslog, or PHP-FPM. Surface every failed restart.
7. Verify broker status, UI rendering and unchanged AP reachability; rollback on
   failure, preserving rollback diagnostics. Define migration compatibility before
   restoring any DB. A file-only atomic rename is not a fleet-wide transaction.

The general release planner remains read-only. The separate narrow transaction
runner below covers only broker Python and UI templates; a successful plan alone
is not deployment authorization or readiness for broader changes.

## Validation gates for staging

- Run the offline release/preflight tests and verify the generated manifest.
- Lint all PHP and parse XML on the matching target runtime before installation.
- SSH execution must accommodate the OPNsense user's csh shell: sending raw
  multiline shell-quoted Python with `-c` is not portable. Use `python3 -` when
  stdin carries the program, or a one-line encoded program when stdin carries data.
- This does not validate Volt rendering, ACL behavior or service activation.


## Narrow transaction runner (review before any live use)

`transaction.py` now implements an explicit apply path for changed `broker.py`
and `views/OPNsense/OpenWrtAdmin/*` files only. A release that changes PHP,
models/ACLs, service hooks, syslog or configd files is refused **before stopping
anything**. No generic installer replaces the quarantined legacy script.

An operator must transfer the reviewed bundle and both Python helpers over a
trusted connection, generate and approve the plan ON THE TARGET (not against an
empty local root), and explicitly approve live execution. Example shape only:

```
python3 release.py plan /restricted/release > /restricted/approved-plan.json
python3 transaction.py /restricted/release --plan /restricted/approved-plan.json \
  --backup /restricted/backups/unique-release-id --approve-live --assert-no-schema-change
```

This is **not a request to run it now**. The CLI requires root on OPNsense,
serializes deployment with flock, compares the approved hashes/modes/ownership,
refuses insufficient backup space, and lints pinned staged source before stopping
the broker. It does not restart PHP, configd, syslog, the firewall or any AP.

Original managed files plus mode/uid/gid and missing-file markers are saved under
an exclusive 0700 directory; contents and journal are 0600. After stopping the
broker, SQLite's backup API snapshots `state.sqlite` and checks integrity. It then
rechecks drift, atomically replaces each file, restarts only the plugin broker,
and requires a NEW completed poll with all previously registered APs reachable.
A backend success still reports `ui_check_required`: browser rendering is a
separate manual gate, not something a successful JSON status proves.

If installation/start/health fails, it attempts to stop the new broker, restore
old files and permissions (remove newly created managed files), restart the old
broker and verify recovery. Unexpected external edits or corrupt backups stop
rollback rather than overwrite unknown data. Failure is NEVER reported as
success: a restricted journal records `rolled_back` or `rollback_failed`.

### Deliberate limitations

- Schema changes are refused by default. The sole reviewed exception is
  `--migration dashboard-root-used-v1` (details below). Other releases require
  `--assert-no-schema-change`; this assertion still requires code review.
  Database restoration is manual-only, never an overwrite of new history.
- Per-file replacement is atomic, not a whole-directory or whole-fleet atomic
  transaction. No unknown installed files are removed.
- Power loss, SIGKILL, disk failure, or rollback conflicts require operator
  recovery from the retained journal/backups. Exception rollback is not an
  independent watchdog. Do not claim crash-proof deployment.
- No unattended backup deletion or retention pruning is enabled.
- Stop/start and backend poll logic still require an approved real-service
  smoke test. Unit tests inject fake services and do not validate rc.d behavior.

Transaction tests use mocked services and synthetic databases. They do not prove
native service activation; run isolated native checks before approved deployment.

## DHCP client names: deliberately narrow hotfix
`scripts/client_names_rollout.py --execute --host firewall.example
--credentials /restricted/api.credentials` installs ONLY DhcpHelper.php,
ServiceController.php and clientstats.volt. It does not deploy the dashboard DB
migration or change broker/services. Baseline hashes were compared to upstream
61a4535 and installed files; any drift refuses installation. Matching-runtime
PHP lint precedes atomic per-file replacement. Mode/ownership and restricted
backups are retained under /root/openwrt-admin-client-releases. A post-install
authenticated clients API check verifies new fields and unchanged AP reachability;
failure triggers conflict-aware file rollback and checks recovery. This is an
operator-run exception-rollback path, not power-loss/SIGKILL protection.
The HTTPS certificate is retrieved over pinned SSH. The live TLS connection must
match that exact DER certificate BEFORE sending API credentials. This is explicit
certificate pinning, independent of PKI time/hostname validation.
A mismatched certificate aborts the request.
Only counts, never household identity data or secrets, are printed.
No PHP-FPM/DHCP/firewall/AP restarts or DB migration is required.
Runtime PHP opcache timestamp validation must be on; verify it on the target.
Template browser rendering still requires a browser check after activation.

## Reviewed additive dashboard migration
Use `--approve-live --migration dashboard-root-used-v1` instead of the mutually
exclusive no-schema-change assertion ONLY for the reviewed dashboard release.
The installer still refuses changed PHP/controllers/hooks/configd/syslog sources;
previously deployed Kea files must match, not be reinstalled or downgraded.

After stopping the broker and capturing a consistent SQLite backup, the installer
adds exactly nullable INTEGER `router_status.root_used_pct`, with no default or
index. Existing rows remain intact and have unknown disk metrics until polling.
An existing column must have the compatible type/nullability/default/key shape.
Missing tables, incompatible columns and unreviewed migration names fail closed.
The transaction is idempotent, and an integrity check precedes commit.

On activation failure, restore managed code but KEEP the additive column and all
telemetry. The pre-dashboard broker uses explicit named SELECT/INSERT/UPDATE
columns, tolerates this extra nullable column, and does not drop it at startup.
Do NOT restore the pre-update database automatically: newer history would be lost.
This is not a general schema migration engine or downgrade mechanism. Snapshot
restoration remains a manual disaster-recovery action with the broker stopped.

Recovery tests use temporary directories and fake service hooks; they do not
prove real-service activation or browser rendering. Keep deployment evidence
and restricted backup locations out of public documentation.

## Private generated worker configuration (issue #48)

This source requires a coordinated upgrade beyond the Unix transport cutover.
Include `runtime_config.py`, `RuntimeConfig.php`, the three
`service/templates/OPNsense/OpenWrtAdmin/{+TARGETS,+CHMOD,runtime.xml}` files,
configd actions, rc.d script, General/Settings/Service controllers, and the broker,
logging, syslog-preview and policy consumers together. The scoped release builder
and policy rollout manifest include these paths; do not upgrade only the worker.

The fixed `openwrtadmin generate-config` action uses OPNsense's native
Config/Template modules. It renders into a root-private staging directory,
validates the projection, then fsyncs and atomically replaces
`/var/db/openwrt-admin/runtime/runtime.xml` (root 0600 inside root 0700).
Do not replace this sequence with a direct `template reload` into the live target:
the platform renderer itself writes files non-atomically. The native renderer is
retained; the small publisher adds private staging and atomic activation.

The snapshot includes only plugin inventory/settings, management LAN address and
two system retention values. The managed SSH private key remains necessary for
existing consumers and is therefore in this private snapshot: it is **not** a
public export or secret-free file. Never attach it to issues or diagnostics.
Backend consumers cannot fall back to full firewall config.xml. Missing, partial,
wrong-schema, symlinked or publicly accessible snapshots are rejected.

Startup requires generation before reconciliation/polling. General settings,
managed-key generation and inventory saves regenerate before dependent logging
reconciliation. A failed regeneration invalidates the prior snapshot; the API
reports that the model was saved but runtime generation failed. Do not assume
that resubmitting a failed save is harmless; inspect the persisted model first.
An external configuration restore/edit also requires regeneration or a reviewed
service restart before backend use; no config.xml watcher is introduced.

Acceptance before activation: native template rendering (empty/single/multiple
APs, XML escaping, no unrelated firewall data), private modes, failed-generation
invalidation, all PHP save paths, restored configurations and unchanged worker/
fleet behavior. Test real framework ACL/CSRF separately; fixture controllers do
not establish authorization. No AP changes are necessary as probes.

Rollback must restore the coordinated callers, consumers, templates and lifecycle
files. Preserve newer fleet/policy databases and protected keys. The snapshot is
regenerable private state, not a replacement for retained model/credential backups.
No automatic downgrade to config.xml-reading consumers is implemented.

## Explicit SSH trust migration

Deploy `ssh_trust.py`, the changed broker/policy/logging/tunnel helpers,
`PolicyController.php`, `index.volt` and `_ssh_trust.volt` together; clear compiled
Volt cache using the reviewed rollout helper. No AP update or trust-file rewrite
is required. Preserve existing root-private known_hosts; check its mode before
activation. New addresses no longer silently enroll during polling. Follow
[SSH enrollment and rotation](SSH_TRUST.md); do not rotate live AP keys as tests.
Native rendered UI and disposable-target rotation acceptance are separate gates.
