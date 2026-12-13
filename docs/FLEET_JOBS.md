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

Diagnostics now exposes background collection jobs, paged persisted status,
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
open. The journal cap fails closed at 1000 unarchived jobs rather than deleting evidence.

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
and cursor paging. Archival retains every target outcome, resolution, timestamp and
request ID. Duplicate requests still resolve to the original job, including
when the journal is full. Queued, running, interrupted or unknown states cannot
be archived. Failed jobs with remaining queued targets must have those targets
explicitly cancelled first. Archive does not collect, retry, cancel or attest health.

The same immediate SQLite transaction validates terminal states and records
archival, so another connection cannot archive a concurrently claimed job.
An additive archives table supports existing journals. There is no deletion,
vacuum, automatic expiry or unbounded storage promise: 1000 unarchived and
10,000 total retained jobs are hard bounds. At the total cap new jobs fail closed;
export does not lower either count. Recovery/closure also does not lower either
count. Archival frees only unarchived capacity, never total retained capacity.
No package/firmware execution or mutation recovery is enabled.

## Browsing and bounded evidence export (#39)

Use the existing authenticated/allowlisted Policy `request` endpoint with
`action: "fleet_list"` and an object `data`:

- `archived`: boolean, default `false`; existing boolean callers remain valid.
- `terminal`: `"all"` (default), `"terminal"` or `"unresolved"`. Terminal means
  every target is verified, failed, rolled_back, cancelled or abandoned. Unknown
  states count as unresolved; failed jobs with queued targets are unresolved.
- `limit`: integer 1–100, default 20 (booleans/strings are rejected).
- `cursor`: opaque returned string or `null` (default, starts a fresh snapshot).
  Do not construct cursors; malformed, oversized (>256 characters), out-of-range
  or filter-mismatched cursors fail explicitly.
- `export`: boolean, default `false`.

Responses have `status: "ok"`, `cursor` (this page), `next_cursor` (or `null`),
`archived`, `terminal`, `limit`, and `jobs`. Jobs include existing `id`, `kind`,
`created`, `targets` plus nullable `archived`, `resolved`, `reason`.
The listing is private administration data and is **not** the download.
Use the returned `cursor` to reload or export the same page; change filters or
Refresh to start a new snapshot. Ordering uses descending journal insertion
sequence, not the clock, so even backdated concurrent appends are excluded.
There is no offset/latest-20 visibility ceiling: paging reaches old archived and
unarchived records within the retained cap. Outcomes, resolution and archive
membership remain live, not frozen historical versions; an explicit archive or
state change may change filter membership. Reads do not replay work.

With `export: true`, `report` replaces `jobs`. The report is
`{"schema":1,"collections":[...]}`; each collection has a page-local
`collection-N` alias, allowlisted `kind`, `created`, `archived`, nullable
`resolution: {"resolved": timestamp, "reason": fixed_code}`, and `targets`.
Targets contain only collection-local ordinal `ap-N`, fixed `state`, and
nullable claim `deadline`. Unknown codes are exported as `"unknown"`; invalid
timestamps are `null`. These are the existing journal timestamps: no completion
timestamp is invented. No AP IDs, job/request identifiers, inventory labels,
addresses, credentials, tokens, commands, raw AP output or exception text are
included in the report. Page/navigation cursors are outside the downloaded
report. Aliases do not correlate APs across collections; timing still makes
this private evidence, not a guarantee of anonymity.

Each export is at most 100 collections × 64 targets and 1 MiB of serialized
report JSON; an oversized export fails rather than truncating silently. The UI
downloads **one confirmed page**, not an unbounded whole-journal export; page
through and download additional pages explicitly. Failed/stale listing or export
requests are shown explicitly and disable paging/download until refreshed.
Previous/Next preserve the snapshot; Refresh includes newer entries.

No journal migration is required: cursors use existing SQLite row IDs, targets,
resolutions and archives. Existing deduplication and unresolved history are
unchanged; neither browsing nor export deletes, archives or releases capacity.
There is no retention/deletion maintenance workflow here; at 10,000 retained
jobs new requests fail closed, while duplicate requests still return their
original jobs. Do not delete the journal to bypass the cap.

Offline regression tests cover old archived/unarchived pages, concurrent
appends, strict limits/cursors/filter binding, safe evidence with resolution,
maximum export size, unchanged capacity/deduplication, and executable UI
paging/download/stale-response handling. Linux/Node tests are not native
OPNsense, rendered Volt/browser, privilege or real-device acceptance. Those
remain gates; no devices, broker or mutation execution are used by these tests.

## Capacity preflight (#45)

Normal fleet listings include a journal-wide `capacity` object, independent of
page/filter selection: active, archived, total, terminal, unresolved,
maintenance_candidates, active_limit, total_limit, new_jobs_remaining,
blocked_by (`active`, `total`, or null) and near_limit (either cap at least 90%).
The Diagnostics page shows both allowances and actionable limit warnings.
Counts are a point-in-time advisory, not a reservation: concurrent requests can
consume remaining capacity. Creation still enforces both limits transactionally.
Expired claims are recovered by the existing listing workflow, not by the
capacity query. Candidates count only archived, terminal diagnostic jobs; this
is informational, not permission to delete them. Capacity metadata is excluded
from evidence downloads. There is no maintenance executor or new API action.

Safe rotation still needs request-id replay protection across segments, private
recoverable backups, cross-segment unresolved AP exclusion, bounded disk use,
and crash/concurrency acceptance. Do not delete journals or reset request IDs
to bypass capacity. #45 remains open; no automatic deletion is implemented.
