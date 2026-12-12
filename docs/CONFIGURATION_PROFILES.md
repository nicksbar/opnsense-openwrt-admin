# Configuration profiles and AP groups

Configuration profiles replace the quarantined roaming baseline and whole-config
copy workflow. Inventory retains connection and identity fields.

1. Create a profile or selectively inspect/import a connected AP.
2. Select radio, Wi-Fi, roaming, network/VLAN, firewall or system options.
3. Own only intended settings; everything else remains unmanaged.
4. Assign profiles and members to a group (one group per AP, up to eight APs).
5. Explicitly map ambiguous radios; radio numbers are not portable identities.
6. Compare against live configuration and resolve conflicting ownership.
7. Review per-AP changes and approve a canary-first sequential apply.

Management addresses, hardware paths, hostname and NAS identity are not cloned.
Imported channels remain unmanaged. Automatic channels are independent AP
selection, not distributed coordination. Shared management address/protocol
changes are refused.

## Safety and recovery

Plans expire after ten minutes and bind to object revisions and AP config hashes.
Requests have idempotency identifiers; inspect the existing job after a timeout.
Failed gates stop later APs without silently rolling back earlier successes.

An accepted apply waits for the exclusive deployment lease while diagnostic
workers hold shared leases. Its PID is recorded while queued so reconciliation
does not mistake a waiting live worker for an abandoned job. Waiting has no
independent timeout; lock-holder exit releases the lease. The worker rechecks
job status after acquisition and never runs concurrent applies.

Native rpcd session-local staging precedes timed apply. Confirmation requires
effective options, management reachability and active BSS checks. AP-local timed
rollback remains authoritative after connectivity loss. Interrupted work is
reconciled, never replayed or automatically confirmed. DFS CAC can exceed the
validation window; do not treat incomplete validation as success.

Private storage lives under `/var/db/openwrt-admin/policy`, outside config.xml
backup. Exports omit credentials and cannot restore credential ownership.
Retain restricted host backups; old SQLite pages/backups are not securely erased.

## Upgrades and limits

The narrow policy installer refuses an existing library by default. Reviewed
same-schema upgrades require explicit `upgrade_existing=True`, validated schema
and integrity, idle-job checks, safe locks and a consistent restricted snapshot.
Unknown schemas and active/uncertain work fail closed. File rollback retains the
current library and newer log receipts; restoring a database is manual recovery.

See [DEPLOYMENT.md](DEPLOYMENT.md) and
[VALIDATION_MATRIX.md](VALIDATION_MATRIX.md). Native service, rendered browser,
real VLAN/radio writes and comprehensive privilege acceptance remain separate
gates. No public operational deployment records are included.
