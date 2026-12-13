# Reading AP health and Stats

## RAM: use it, but keep headroom

Linux uses otherwise idle RAM for useful caches. A large “used” number is not,
by itself, a fault. **Available memory** is the more useful capacity indicator:
the kernel estimates how much memory applications can use without swapping,
accounting for reclaimable memory and reserves. It is not just raw free memory.

The plugin currently reads OpenWrt `ubus system info`'s `memory.available` and
`memory.total`. The displayed used percentage is `100 - available / total * 100`.
It is not the sum of application RSS and does not identify the largest consumer.
The dashboard's memory health threshold uses **available percent** (by default,
warning below 20%, critical below 10%). A tooltip supplies the observed value and
threshold. Availability and precision depend on the AP firmware.

Low available headroom deserves attention even when traffic still works. Look
for a sustained trend, reclaim/stall activity where supported, OOM events,
reboots or deteriorating client service before diagnosing a leak or choosing a
remedy. A low snapshot is not proof of a leak, but “Linux caches RAM” is not a
reason to dismiss it either. No swap on an AP is not itself a configuration fault.

Use native `ubus system info`, `/proc/meminfo` and supported optional kernel
pressure/counter sources for a read-only investigation. Missing PSI or counters
means **unavailable**, not zero pressure. No OOM message in a bounded log means
only that none was found in that retained window. Do not install monitoring agents,
clear caches, kill processes or reboot an AP merely to make its health badge green.

## What is actually retained today?

- Dashboard/Inventory resource health remains the latest poll.
- Stats now retains configurable per-AP RAM headroom, load and root-disk aggregates
  after upgrading; see [resource history](RESOURCE_HISTORY.md) for bounds and limits.
- Stats retains hourly per-AP/network **client-count and signal** aggregates.
- Client traffic rates do not yet have equivalent retained time series. Resource
  minima/peaks are retained because an hourly mean can hide a short adverse event.
- AP-side signals, rates and log categories are observations, not room coverage,
  end-to-end throughput measurements or causal diagnoses.

Planned Stats improvements include sustained alerts, adaptive history
downsampling, optional pressure counters,
radio/client experience and correlation. Those remaining items are a backlog,
not an installed capability claim.

References: [Linux memory fields](https://docs.kernel.org/filesystems/proc.html),
[pressure stall information](https://docs.kernel.org/accounting/psi.html), and
[OpenWrt's native system-info implementation](https://github.com/openwrt/procd/blob/master/system.c).
