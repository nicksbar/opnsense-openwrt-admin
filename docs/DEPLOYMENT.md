# Safe deployment: staging and narrow transactional activation

The old `scripts/deploy-dev.sh` is disabled. It previously deleted installed
plugin directories before linting replacements, and suppressed restart errors.
Do not use an older copy of that script to deploy this fork.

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
