# Centralized AP logging

## Supported workflow

1. Open **Services → OpenWrt Admin → Settings → Centralized AP logging**.
2. Choose UDP port (default 5514), history age (7 days), and database cap (32 MiB).
   Click **Enable / apply collector**. This syntax-checks the complete native
   syslog-ng config, preserves other snippets, backs up prior state, reloads only
   syslog-ng, and verifies both listener and worker before reporting readiness.
3. In **Routers**, enable forwarding on **one AP first**. Only the four system
   logging UCI fields change. Existing destinations are not silently replaced:
   the separate Replace action requires explicit confirmation. Pending AP system
   UCI changes cause refusal rather than committing unrelated edits.
4. The action saves the original field presence/values before SSH changes,
   restarts only OpenWrt logging, sends a unique `logger` marker, and checks that
   it arrives under that AP's UUID. Failure restores original fields; failed
   rollback stays recorded as `rollback_failed` and requires attention.
5. Verify the filtered log viewer and AP last-received/test times, then enable
   another AP. Test delivery is also available independently.
6. **Restore** returns the AP's prior fields, including absent vs empty values.
   Restore all managed APs before **Disable collector**. History is retained.

## Architecture and limits

**OpenWrt built-in log forwarding → native OPNsense syslog-ng → bounded program
pipe → dedicated searchable SQLite database.** No extra AP package or custom
Python network listener is used. UDP is unencrypted, spoofable and lossy. Only
configured source IPs are accepted, on the static management LAN address—never
0.0.0.0 or WAN. No firewall rules are added automatically.

Configured inventory, not current reachability, supplies stable AP UUIDs. An AP
save/add/remove reconciles the native receiver if enabled. Managed AP connection
edits/removal are blocked until forwarding is restored, so backups cannot become
stranded at a different address. New APs become accepted sources automatically;
forwarding on a new AP still requires explicit opt-in. Unreachable APs are kept
in the inventory; operations fail visibly rather than implying delivery.

The CLI uses fixed configd actions, strict numeric/UUID/category validation,
parameterized configd invocation, serialized controls, and host-key-verified SSH
against the broker's known_hosts. Establish AP trust through normal broker polling
first. Current managed receiver supports literal IPv4 AP addresses and a static
LAN IPv4; hostnames, dynamic LAN addresses, IPv6, custom management interfaces,
TLS syslog and multiple AP destinations are not implemented.

### Storage and retention

The managed path deliberately creates **no raw text-log copy**: it avoids the
unbounded raw spool in the earlier design. The prototype file renderer/importer
remain development utilities; see AP_LOGGING_DESIGN_HISTORY.md. They are NOT the
active managed receiver. Native OPNsense text-log rotation is not used to rotate
SQLite, and no global system logging policy is changed.

- 5,000 newest events, up to 4,096 UTF-8 bytes per stored message, plus age pruning.
- Explicit SQLite max_page_count cap, 8–128 MiB (default 32 MiB). DELETE journaling
  may temporarily require another database-sized file; reserve **2× cap plus a
  few MiB** for state/backups. This is a DB/journal budget, not a filesystem quota.
- On SQLite-full, evict oldest 500 rows and retry once. Worker errors are counted;
  if storage remains unavailable the native pipe is bounded, not a disk spool.
- Native destination queue: 256 messages. Worker accepts at most 50 messages per
  second, counts rate drops/rejections/storage errors, and reports a heartbeat.
  Counters describe the current worker lifetime, not all historical losses.
  Upstream UDP/kernel/native-queue drops are not measurable by these counters.
- State, database and backups are root-only. Backup history is bounded (10 per
  AP forwarding identity and 10 each activation/disable). Row age is pruned during
  reads/writes and once per second while the worker is running.
- Shrinking below the existing DB's allocated size is refused. Lowering retention
  can prune history immediately; code/config rollback does not resurrect expired
  telemetry. History/data are not rolled back to an old snapshot on service failure.
- Receipt time is the firewall's time, not the AP clock. Categories are hints, not
  diagnoses; a DFS startup check is not a radar detection. A frozen kernel may
  never transmit its final crash message.
- Common named secrets are redacted and private-key records omitted. This is not
  guaranteed sanitization: unnamed credentials, device identifiers and personal
  network activity can remain. Restrict plugin privileges and exported data.

## Files, deployment and recovery

- Managed state/store/backups: `/var/db/openwrt-admin/ap-logging/` (0700, files0600).
- Native include: `/usr/local/etc/syslog-ng.conf.d/openwrtadmin-ap.conf`.
- Fixed configd actions: `logging-status/enable/disable/forward/restore/test/query/
  reconcile/guard`. No HTTP-provided shell command or arbitrary file path.
- syslog-ng owns the worker process; restart recreates it and preserves SQLite
  history. State/include persist on disk across ordinary firewall restarts.
- The release installer profile `managed-ap-logging-v1` refuses an already-active
  collector. Restore AP forwarding and disable it before deploying backend updates
  using this profile. Installation backs up files and broker DB and checks a fresh
  all-AP poll plus logging status; no AP forwarding is changed by installation.
- On activation failure the previous snippet/state are restored and native syslog
  reloaded. On AP failure, inspect the recorded phase and restore from the GUI;
  external AP setting drift is not overwritten silently. Operation requests can
  outlast a browser timeout; refresh status before retrying.
- To uninstall, restore all APs, disable collection, then remove installed code.
  Keep history/backups unless explicitly choosing to erase them. Do not delete
  unrelated syslog configuration or turn off OPNsense system logging.

## Validation

Offline tests cover policy bounds, fixed commands, POST gates, injection attempts,
state/receiver rollback, AP backup ordering, destination conflicts, restoration,
external drift, worker readiness, FIFO/symlink defenses in the file importer,
redaction, receipt retention, DB capacity/eviction, and filtered pagination.
`scripts/check_managed_syslog.py` runs a separate loopback-only native syslog-ng
and worker in a private temp directory, tests transport identity/source rejection,
redaction, permissions, DB cap and receiver restart. It never reloads production.
Keep live acceptance records private; test passage alone is not delivery.

### Platform-specific activation notes

Recent OPNsense builds provide OpenSSH at `/usr/local/bin/ssh`. The manager
checks fixed trusted executable locations rather than assuming the base-system
path. The isolated deployment gate also performs read-only SSH field collection
from the first real AP before any forwarding change.

Volt can retain compiled parent views after a partial update. Managed deployment
backs up and expires only the plugin's index/general/logging-partial compiled
views under `/var/lib/php/cache`; unrelated templates are untouched. If a browser
retains an old page, refresh with the release build query string. No global
PHP/web-server restart or cache wipe is necessary.

### Delivery verification and forwarder startup

OpenWrt's procd/logread startup is asynchronous. A single marker immediately
following logging restart can be lost before forwarding is ready. The verifier
sends the same unique marker at most four times within a bounded window and only
succeeds after that exact marker appears under the intended AP UUID. It does not
infer success from settings, process existence or SSH exit status. Repeated probe
loss still triggers restoration. Program context (hostapd/dropbear/etc.) is kept
in sanitized stored messages for interpretation and category filters.

## Unified Logs navigation

Use **Services → OpenWrt Admin → Logs**:

- **AP logs** is the only AP history viewer. It uses the installed OPNsense
  `UIBootgrid` component (numbered pages, previous/next, page size, refresh,
  column selection and literal-text search). Combined filters select AP,
  category, exact syslog severity and receipt-time history/custom range.
- **Plugin logs** embeds the existing native OPNsense diagnostics log partial
  for `core/openwrtadmin`; its system retention, search and severity behavior
  are unchanged. This is not a copy of plugin logs in the AP database.
- Settings contains collector policy/status only. Routers retains reversible
  forwarding/test/restore controls, with **View logs** links selecting that AP.
  Neither page embeds another log table.

AP pages have exact filtered counts and at most 200 records per request. The
first request pins a maximum record ID; paging does not continually shift as
new logs arrive. Apply/refresh or changed filters/search/page size starts a new
snapshot. Retention still expires records, including during a browsing session.
Record IDs use SQLite AUTOINCREMENT so deleting all retained rows does not admit
new arrivals into an old snapshot. Legacy stores are rebuilt transactionally,
preserving retained IDs/data and seeding the sequence from the highest retained
ID. Already-deleted pre-upgrade IDs cannot be recovered. Existing writers remain
compatible; migration errors roll back and surface rather than losing history.
Back up the store and reserve migration space before activation. Restoring a
legacy backup cannot preserve the new non-reuse guarantee.
All retained APs share one chronological receipt-time view by default; this is
not yet an outage-correlation diagnostic. Search treats `%`, `_` and backslashes
literally and never passes search text as shell syntax or SQL syntax.

New syslog records preserve bounded, redacted `hostname` and numeric `severity`
metadata. Hostname is an **AP claim**, never the inventory identity. Older rows
retain `NULL` fields and display **Unknown** severity; no guess is made from
message text. Reported hostname is available as an optional grid column and in
search. Syslog categories include boot/reboot (not proof of a crash).

### Live-collector UI/metadata upgrade

`scripts/logs_rollout.py` is a narrow, hash-pinned rollout library for this
upgrade, not a replacement for the full release installer. It accepts only the
explicit Logs-related file set. The manager control lock excludes concurrent
GUI mutations; the old worker can continue ingesting. It takes restricted code,
state/snippet backups and a consistent SQLite snapshot, lints, atomically
installs files, restarts configd and applies the same collector policy through
the native syslog-ng activation path. No AP forwarding/radio settings change,
and no broker restart is needed. On failure it restores code and receiver state
and reloads native logging. **It never restores the database over new receipts**:
nullable additive metadata columns are compatible with old writers/readers.
The snapshot is for manual disaster recovery, not routine rollback. Shared-
browser verification and real delivery checks remain separate acceptance gates.

The narrow installer also backs up and expires OPNsense's generated
`opnsense_menu_cache.xml` (native one-hour TTL), so the renamed Logs entry and
breadcrumbs appear immediately without a web-service restart or global cache
wipe. Acceptance gates: [VALIDATION_MATRIX.md](VALIDATION_MATRIX.md).
