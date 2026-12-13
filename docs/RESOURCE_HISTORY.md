# AP resource history

Stats adds AP resource charts alongside the existing client/signal history:

- Available RAM as **percent and MiB**, with the interval mean and lowest observed value.
- One-minute load (not CPU utilization) and root filesystem usage, with interval mean/maximum.
- Per-AP sample coverage, low-memory sample counts, last observation and observed uptime resets.

Use the existing AP and time filters. Network filters affect the Wi-Fi charts
only: an AP's RAM is not attributable to one SSID. Missing metrics/intervals stay
unavailable/gaps, never zero. A first installation/upgrade starts collecting new
resource observations; old snapshots cannot be reconstructed into a timeline.

## Layout and frequency

The summary comes first, followed by all resource charts: RAM headroom in percent
and MiB, load, disk usage, then free/cache/buffer/slab/total memory details.
Categories overlap; these are not an additive usage breakdown.

**Settings → Resource history interval (minutes)** controls future resource
buckets: 1–60 minutes, default **5**. Polling is a separate setting (default 60
seconds); a bucket shorter than polling cannot create extra observations.
Wi-Fi client/signal history remains hourly. This control changes aggregation,
not SSH frequency, page refresh or retention days.

Existing hourly history stays hourly. On a setting change, the current bucket
finishes first; a transition to a coarser interval can create one partial bucket.
Each point carries its own duration, so gaps stay gaps across resolution changes.
Changing preferences never manufactures historical detail.

At five minutes, two APs produce up to 576 rows/day; 20,000 rows cover about
34 days before the row cap (the byte cap may trim sooner). At one minute that is
about 7 days. More APs shorten coverage further. Queries still cap at 4,000 points
and disclose truncation; narrow the date range to see a complete fine-grained view.

## Read the chart correctly

The solid line is the interval mean; the dashed line preserves an observed low
point (RAM) or peak (load/disk). An interval average can hide a brief shortage.
The summary's overall mean is weighted by valid samples, not by bucket count.
Available-memory bytes and percent come from the same native system-info reply.
See [memory interpretation](OBSERVABILITY.md) for cache/headroom semantics.

Warning counts include critical samples, using the thresholds at collection and
unrounded native fractions (the dashboard snapshot displays rounded percentages).
They are **sample counts**, not continuous durations, alert hysteresis or proof of
stalls/OOM/leaks. Coverage includes unreachable polls; RAM coverage excludes
unavailable values. Uptime resets mean observed decreases, not diagnosed reboot
causes. No additional PSI, process/RSS or OOM collection is enabled in this slice.

## Bounds and integration

Collection reuses the existing native `ubus system info` poll and private
`state.sqlite`; it starts no service, installs no AP agent and adds no SSH calls.
The additive `router_resource_hourly` table does not change existing Wi-Fi history
or fleet/audit journals. Old code can ignore this table on source rollback;
databases are not automatically restored over newer history.

Resource retention follows the existing Stats retention setting, with additional
hard limits of **20,000 rows and 16 MiB of logical aggregate JSON**. The oldest
resource points are trimmed when any bound is reached, so configured days are a
maximum age, not a guaranteed duration. SQLite indexes/free pages/WAL and other
tables are outside that logical-byte cap: this is **not a 16 MiB database-file cap**.
No automatic VACUUM or destructive journal maintenance is added.

Each resource query is limited to 31 days and the newest 4,000 points; the response
and page disclose clipped/truncated ranges. A longer Wi-Fi range remains valid;
choose a narrower resource interval to inspect older retained points. Existing AP
and network queries now reject malformed or more than 64 selected values.

OPNsense's local system reporting is not an existing remote-AP resource feed in
this plugin. Reusing the current poller, ACL/API and Chart.js/history pattern avoids
a new RRD feed, exporter or daemon solely for these metrics. A future broader
native reporting integration remains a separate design choice, not an implicit
dependency or claim that native reporting lacks extensibility.

Sustained-pressure alerts, adaptive downsampling, pressure/OOM
counter capability support, radio efficiency and event correlation remain open.

## Signal data quality

New Wi-Fi collection accepts finite numeric signed RSSI from -127 through -1 dBm.
Zero, positive, boolean, non-finite or unsupported values are unknown—not excellent
reception. The same rule feeds AP histograms, client signal and network aggregates;
a client with unknown RSSI still counts as a client. Existing hourly signal
aggregates are left intact: previously contaminated extrema/means cannot be
repaired accurately without the discarded original samples. Do not assume every
historical spike has the same diagnosed cause.
