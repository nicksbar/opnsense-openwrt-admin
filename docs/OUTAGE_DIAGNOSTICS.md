# Fleet diagnostics

The Diagnostics page collects read-only snapshots for a configuration group.
Collection is on demand, not a continuous monitor. Unobserved intervals and failed
samples are unknown, never treated as healthy. No AP configuration or packages
are changed; no reboot, crash or radio restart is used as a diagnostic probe.

## Evidence

- Timestamp and last successful diagnostic snapshot, uptime and uptime decreases.
- Available-memory history, radio up/pending/disabled/retry state, BSS counts.
- Uplink error/drop counter deltas on br-lan (not all physical port counters).
- Firmware release/revision/kernel/board and supported boot-slot identity.
- Cross-AP log category counts in receipt-time minute buckets. No message text,
  client identities, AP names, addresses, SSIDs or credentials are downloaded.

An uptime decrease does not prove a crash. DFS/driver/authentication categories
are evidence, not causal diagnoses or roaming-success measurements. Missing
counters, counter resets and missing logs stay unknown. The panel uses local
inventory names, but downloads contain ordinal aliases only. Aliases are local
to the selected report; timing/firmware/resource patterns remain private.

## Bounds and recovery

Collection uses a fixed SSH script through existing pinned inventory transport,
a 20-second per-AP SSH deadline and a 60-second admission window (one in-flight
call may finish afterward). Group size is limited to eight. Collection fails
fast when another collection or AP operation holds its shared lease. Failed APs
are recorded individually; no raw stderr/exception is returned or stored.

Filtered observations persist under the root-only policy/diagnostics directory:
0600 history, 0700 directory, at most 120 batches, 3,840 APs across history,
32 APs per batch/report, 16 radios per AP,
1 MiB history, seven-day visible retention; pruning runs on the next collection.
Report windows are 1–168 hours. Broker restart does not erase history. An
interrupted collection may lose its in-flight batch; previously stored history
is atomically retained, with no automatic retry and no AP writes.

Log correlation opens the existing log DB read-only, selects only known category,
receipt time, AP identity and count, uses a two-second query budget, and returns
at most 500 latest category buckets with an explicit truncation flag. Missing
or unavailable collection is reported, not inferred to mean no events.

## Acceptance

Offline privacy, malformed response, retention, duplicate samples, lock/symlink,
partial failure, group scope and bounded event-correlation tests are automated.
Native runtime, browser, download and installed-file verification evidence is
recorded in the PR after testing; this document alone is not acceptance proof.

See [VALIDATION_MATRIX.md](VALIDATION_MATRIX.md) for separate native and browser
gates. Keep actual observations, resource measurements, downloads and restricted
backup locations private. A pair of healthy samples does not prove absence of
an outage, a memory leak or a roaming failure.
