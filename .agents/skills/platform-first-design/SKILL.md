---
name: platform-first-design
description: Use when designing OpenWrt Admin controls, reviewing architecture, or assessing community-plugin readiness.
---

# Platform First Design

1. Read AGENTS.md, docs/COMMUNITY_READINESS.md and the relevant existing runbook.
   Identify the requested outcome and applicable open issues; do not duplicate work.
2. Check official platform guidance and existing implementations. Record exact
   versions/capabilities and a native alternative before proposing custom code.
   If documentation is blocked, name the limitation and inspect upstream source.
3. Choose the smallest integration: OPNsense model/API/ACL/configd/templates;
   OpenWrt scoped UCI/ubus/procd interfaces. Document why any custom layer remains.
   Check privilege, optional dependencies, footprint, conflicts and rollback.
4. Cover absent components, DHCP-less APs, multiple radios/targets/releases,
   opkg/apk and unsupported operations with synthetic fixtures or explicit gates.
   Unsupported must not become success or an automatic dependency installation.
5. Update nonduplicate issues and the design/runbook. Verify the proposal records
   native alternatives, evidence and remaining acceptance; publication requires
   separate owner approval and maintainer discussion.

## Current integration boundaries

Management already uses fixed configd actions, private one-time payload files
and Unix IPC. Configuration comes from a private generated snapshot. Preserve
those boundaries; do not design new localhost HTTP routes or config.xml fallbacks.
Use [the refactor assessment](../../../docs/NATIVE_PLUGIN_REFACTOR.md) for staged
intent, but inspect current source before treating its inventory as current.

For SSH identity work, read [SSH trust](../../../docs/SSH_TRUST.md). Native
OpenSSH discovery is only a candidate source, not independent verification.
Keep inventory scope, stale-confirmation rejection, audit and unrelated trust
entries intact; do not broaden this into automatic enrollment or AP key changes.

For health/Stats design, read docs/OBSERVABILITY.md and inspect actual storage
before promising history. Distinguish Linux available headroom from raw free/cache
or process RSS, counters from rates, and unsupported/stale/reset data from zero.
Keep optional kernel/driver metrics capability-gated and collection bounded; use
native ubus/proc data before proposing agents. A threshold crossing is evidence,
not a leak diagnosis or authorization to restart, clear caches or tune an AP.

Stats collection cadence, aggregation interval, retention age/caps and page refresh
are separate controls. Preserve legacy bucket durations on preference changes;
do not overlap buckets or imply historical detail was backfilled. Show related
metrics together, prioritize actionable headroom, and keep non-additive memory
categories and sample-count limitations explicit.
