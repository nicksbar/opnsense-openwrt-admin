# Durable fleet jobs — read-only diagnostics

`ap_jobs.py` supplies the private journal used by the read-only diagnostic dispatcher.
Package and firmware mutation dispatch is not enabled.
It persists request IDs, ordered AP identifiers, operation kind, deadline and
fixed outcome states. No commands, credentials or remote output are stored.
Repeated request IDs return the existing job only for identical intent.
The private SQLite journal serializes claims across connections; running or
uncertain work blocks another claim on that AP. Each AP waits for the preceding
AP to be explicitly verified. Failure or rollback stops this chain.

On startup/periodically a dispatcher must call `recover_expired()`;
expired running operations become interrupted, not failed or automatically
retried. Claim also performs recovery. Late completions cannot claim success.
This cannot stop a remote command that is still executing. A dispatcher must
hold the existing `ap_lease` across each operation, reconcile AP state after
lost SSH/service restarts, and never release uncertain work through blind retry.
The journal cannot itself attest that a worker really verified an AP.

Bounds: 64 distinct APs per request, 15-minute maximum claim lifetime, 1000
unarchived jobs before explicit archival is required; 10,000 retained jobs total. There is no automatic deletion of
unresolved history. The parent directory must be service-owned and private.
Identifiers are private operational metadata, not an anonymous support export.

## Remaining gates (#8 / #9)

- Mutation dispatcher and firmware/package-specific worker lifecycle.
- Broader least-privilege/ACL audit beyond the existing Policy API gates.
- Reconciliation/explicit resolution of interrupted operations with evidence.
- Cancellation of queued work and archival without losing unresolved records.
- Real broker-restart/lost-SSH acceptance for mutations; journal/dispatcher tests
  model process interruption and errors, not a package transaction.
- Firmware/package-specific preview, health gates and recovery (not UCI undo).

No package, firmware, reboot or configuration mutation is enabled here.

## Read-only integration

Diagnostics now exposes background collection jobs, latest-20 persisted status,
explicit resume of queued targets and cancellation of queued targets only.
The dispatcher uses FreeBSD daemon, not a browser timer or broker thread.
Snapshot members are frozen in the journal; editing a group does not retarget
an already-created job. APs removed from inventory fail before SSH.

Each target runs only the fixed diagnostic script and saves its allowlisted
observation to bounded diagnostic history. `verified` means collection persisted,
not a passing radio/Internet/roaming health gate. Failures stop subsequent targets.
No arbitrary exception text is recorded. Duplicate workers are process-locked;
per-AP mutation leases also protect sampling. Workers hold the deployment lock
shared so scoped upgrades/config applies cannot replace their files mid-collection.

Reloading the page lists existing jobs. Background jobs survive closing the page;
process death/reboot does not replay them. Expired claims become interrupted.
Only queued work can be explicitly resumed. Interrupted diagnostic collections have an explicit close action (see below);
this never resets them to success or retries their targets.
The UI retains an unconfirmed start's idempotency key in tab session storage.

This is a usable read-only dispatcher, **not** package/firmware execution.
Running work cannot be cancelled; the UI explicitly says this. Full mutation
reconciliation, archival, firmware recovery and least-privilege review remain
open. The journal cap fails closed at 1000 jobs rather than deleting evidence.

## Validation

Dispatcher tests cover persisted reload, duplicate requests, stale claims,
partial failure, queued-only cancellation, rejected operation kinds, missing
inventory and deployment-lock exclusion. These are not live fault injections.
Native OPNsense and rendered browser acceptance remain separate gates; see
[VALIDATION_MATRIX.md](VALIDATION_MATRIX.md). Do not publish operational records.

## Interrupted read-only collection recovery

The close action is restricted to diagnostic jobs. It takes the nonblocking
worker lock and all target AP leases before updating the journal. An expired
deadline alone is never treated as proof that the previous worker has stopped.
Running or purely queued jobs cannot be closed by this action.

Interrupted targets become `abandoned`, queued targets become `cancelled`, and
verified/failed observations remain unchanged. A private fixed-reason resolution
record retains the acknowledgement timestamp. Repeated requests are idempotent.
There is no SSH command, successful health attestation, replay, or deletion.
After closure a new collection may use the AP again. This is safe only because
these workers execute a fixed read-only observation script; package/firmware
jobs must not use this mechanism. That recovery remains an open gate.

The additive resolution table works with existing journals. Archive support below is additive; closure itself never archives or deletes history.


## Non-destructive archive

Finished jobs can be explicitly archived and viewed with **Show archived jobs**
(latest 20). Archival retains every target outcome, resolution, timestamp and
request ID. Duplicate requests still resolve to the original job, including
when the journal is full. Queued, running, interrupted or unknown states cannot
be archived. Failed jobs with remaining queued targets must have those targets
explicitly cancelled first. Archive does not collect, retry, cancel or attest health.

The same immediate SQLite transaction validates terminal states and records
archival, so another connection cannot archive a concurrently claimed job.
An additive archives table supports existing journals. There is no deletion,
vacuum, automatic expiry or unbounded storage promise: 1000 unarchived and
10,000 total retained jobs are hard bounds. At the total cap new jobs fail closed;
export/retention maintenance and browsable older history remain #8 follow-ups.
No package/firmware execution or mutation recovery is enabled.
