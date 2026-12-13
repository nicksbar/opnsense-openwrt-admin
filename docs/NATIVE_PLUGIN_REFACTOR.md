# Native plugin boundary assessment

Issue #48; source audit against merged `6a6c879`, 2026-12-13.

This is a historical assessment, not current transport inventory or current
issue-closure policy. The configd/private Unix and generated-snapshot cutovers
are implemented. Completed Gitea implementation work is separate from the
[GitHub acceptance/integration gates](NATIVE_ACCEPTANCE.md); community admission
does not block local plugin development. Statements below about open #10/#48/#31
record the assessment's earlier state, not a new acceptance requirement.
This is an implementation design, not an implemented security boundary or
permission to deploy. Security #10 and community readiness #31 remain open.

## Priority and scope

Prioritize native integration before adding package/firmware execution or more
management controls. Do not rewrite the working fleet engine merely to change
its appearance. OPNsense already supplies our model/API/ACL, configd service
operations, rc.d lifecycle and syslog-ng integration. Retain these and improve
the missing boundaries in small reviewable changes.

Official guidance checked for this assessment:

- [configd](https://docs.opnsense.org/development/backend/configd.html): frontend
  actions should register configd actions; prefer rc(8) service start/stop.
  `script_output`, `allowed_groups` and action parameters exist. Their actual
  authorization/timeout semantics must be verified on supported core versions.
- [templates](https://docs.opnsense.org/development/backend/templates.html):
  generated files use vendor/application templates and `+TARGETS`. Do not edit
  another service's generated configuration or assume template output is private.
- [Community requirements](COMMUNITY_READINESS.md): a package framework build,
  declared dependencies, lifecycle acceptance and maintainer discussion are
  separate from this architecture change.

## Current boundary inventory

| Surface | Source and behavior | Refactor consequence |
| --- | --- | --- |
| Frontend | `mvc/app/controllers/OPNsense/OpenWrtAdmin/Api/{Service,Settings,Policy,Logging}Controller.php` | Preserve public API contracts and framework method/CSRF checks |
| ACL | `mvc/app/models/OPNsense/OpenWrtAdmin/ACL/ACL.xml`: broad plugin management patterns | No read-only role today; do not claim least privilege |
| Direct transport | `mvc/app/library/OPNsense/OpenWrtAdmin/BrokerClient.php`: cURL or HTTP stream to loopback; 2/15/45/180/900-second timeouts | Both transports must migrate or fail closed; never silently fall back to HTTP |
| Broker | `scripts/OPNsense/OpenWrtAdmin/broker.py`: root scheduler, SQLite, SSH, loopback HTTP handler | Polling/history need a long-lived worker, not public root HTTP |
| Native actions | `service/conf/actions.d/actions_openwrtadmin.conf`: start/stop/restart/status/poll-now and logging actions | Reuse existing integration; inspect all argument and group gates |
| Lifecycle | `etc/rc.d/openwrtadmin` and `etc/inc/plugins.inc.d/openwrtadmin.inc` | Existing rc.d and GUI hooks; brokerctl also duplicates start/stop/status logic |
| CLI bridge | `scripts/OPNsense/OpenWrtAdmin/brokerctl.sh`: root HTTP readiness/poll plus duplicate daemon control | Migrate readiness and poll callers with the server; converge lifecycle on rc.d |
| Templates | `service/templates/OPNsense/Syslog/local/openwrtadmin.conf` only | No broker runtime configuration template package yet |
| Packaging | root `Makefile` declares metadata and includes plugins framework | Not a standalone package-build result; dependency and lifecycle coverage still required |

Paths above are relative to `src/opnsense`, except `etc/*` relative to `src`.

### HTTP operations and callers

All current HTTP routes terminate in `broker.py`. PHP methods are in
`BrokerClient.php`; service/settings/policy controllers consume their envelopes.

| Method / route | Caller / effect |
| --- | --- |
| GET status, routers, clients | PHP status/inventory/client display; brokerctl readiness also calls status |
| GET config-sync-job, config-backups | PHP legacy job/backup queries; preserve explicit quarantine behavior |
| POST stats | PHP filtered historical observations; read-only despite POST |
| POST poll-now | PHP and brokerctl; schedules observation work |
| POST router-actions | PHP device actions; retain allowlist and package-update quarantine |
| POST config-sync, config-restore | PHP legacy synchronization/restore; do not reactivate on migration |
| POST policy | PHP policy controller; multiplexes library edits, inspection, plans, applies and fleet jobs |

Route names have `/v1/` prefixes. A configd wrapper must not treat the entire
policy dispatcher as read-only. `job` reconciles state, and diagnostic/package
inspection can contact devices. Separate effects from HTTP verbs. Preserve
structured errors as errors even when transport returns HTTP 200 today.

### Backend configuration dependencies

- `broker.py`: reads plugin settings, inventory and SSH configuration directly
  from `/conf/config.xml` (`_load_tuning`/`load_config` implementation).
- `ap_logging.py`: `CONFIG` reads inventory, key/collector settings and management
  interface state; also supports the policy transport's SSH path.
- `ap_policy.py`: `Remote.inventory` and management-address checks parse the same
  XML through the logging transport.
- `ap_syslog_config.py`: collector configuration CLI parses XML.
- `DhcpHelper.php`: separate frontend IPv4 identity-source parsing. It is not a
  broker caller; retain native DHCP configd lookups and source provenance. Do not
  fold all firewall DHCP state into the AP worker's configuration.

A generated configuration replacement must cover every backend consumer, not
just the polling daemon. Never make workers read the full firewall configuration
as a fallback when their generated snapshot is missing or invalid.

## Proposed target (pending prototype acceptance)

```text
Authenticated MVC API + ACL/CSRF
    -> fixed, typed configd actions
        -> bounded local bridge
            -> permissioned Unix socket -> fleet/polling worker -> native AP operations
Model/template configuration -> private validated runtime snapshot -> worker/helpers
rc.d + configd + plugin hooks -> one lifecycle implementation
```

Why retain a worker: scheduling, shared database coordination, durable request
IDs, active leases and asynchronous rollout/history are not supplied by an rc.d
script or an individual configd invocation. configd is the privileged entry
point, not a replacement for fleet orchestration.

Compare alternatives before committing the prototype:

1. **Fixed configd actions + root-only worker socket (preferred direction):**
   preserves native frontend integration and removes broad local TCP access.
   Requires verified configd group behavior, bounded serialization and IPC tests.
2. **Direct PHP permissioned socket:** less bridge code, but places the web
   process inside the worker's authorization boundary and bypasses the preferred
   configd frontend pattern. Do not choose just to reduce code.
3. **configd forwarding to existing loopback HTTP:** useful only as a temporary
   development adapter. Does not remediate local-process access while the TCP
   listener remains reachable. Never call it completion of #10 or #48.
4. **Per-request processes with no daemon:** appropriate for bounded helper work,
   not a substitute for the current scheduler and durable worker ownership.

A Unix socket alone is not sufficient. Specify parent-directory ownership,
socket mode, peer permissions, stale-socket handling and service-start races.
Verify configd's reachable actions/groups; merely using configd is not proof of
per-user authorization. No general shell, arbitrary path or URL proxy action.

## Reviewable delivery slices and gates

1. **Boundary/contract fixtures, without production activation.** Prototype status
   through one fixed configd action and a bounded bridge using synthetic state.
   Validate explicit versioned JSON envelopes, maximum input/output sizes,
   malformed/truncated responses, socket failure and timeout behavior. Native
   PHP/configd tests must prove behavior before switching any caller.
2. **Private generated runtime configuration.** Add a dedicated template package
   and schema. Verify JSON escaping, file/directory modes, ownership and atomic
   replacement on native OPNsense. Minimize secrets; prefer references to private
   key files. Exercise missing/invalid/stale snapshots, settings reload and key
   preservation. Refactor logging/policy consumers too; no silent XML fallback.
3. **Read operations and polling.** Move status/inventory/clients/stats and CLI
   readiness/poll callers. Preserve bounded errors and stale-data evidence. Do
   not expose raw private backups through an output action.
4. **Typed management operations.** Split/allowlist dispatcher capabilities;
   validate action-specific schemas independently in bridge and worker. Secrets
   must not travel in configd argv or logs. Establish a supported bounded payload
   channel first: arbitrary caller-selected spool paths are not acceptable.
   Requests accept quickly and expose durable IDs rather than occupying configd
   for a whole rollout. Preserve deduplication, lease exclusion, request status,
   cancellation and interrupted-work reconciliation. No automatic retry after a
   transport timeout. Review 180/900-second legacy timeout assumptions rather
   than copying them into configd.
5. **Atomic cutover and lifecycle consolidation.** Stop new work, require no
   active/uncertain mutation, snapshot private state consistently, install both
   callers and server, close TCP 9783, and verify it stays closed after reboot.
   Remove duplicated brokerctl lifecycle code while retaining documented CLI
   compatibility. Mixed-version startup must fail visibly, not enable fallback.
6. **Package and security acceptance.** Build in the supported OPNsense plugins
   framework with declared dependencies; test install/upgrade/disable/removal/
   reboot. Preserve private evidence by policy; never silently delete history or
   keys during removal. Native restricted-user, logged-out and CSRF-negative
   tests must cover every management entry point. Test unprivileged local socket
   denial and authorized configd access, not only owner-session success.

### Deployment and rollback criteria

No live AP mutation is needed to validate IPC. Use synthetic inventory and
isolated databases. Native service activation requires separate approval and a
reviewed backup/migration manifest. A file rollback must preserve newer journals
and never resume/replay uncertain work. Rolling back to TCP also reintroduces
its security limitation: require an explicit recovery decision, not automatic
fallback. Do not open a public bind or disable host-key verification to recover.

OpenWrt execution remains scoped UCI/ubus and service operations, discovered per
device. No remote agent installation, dependency installation, package changes
or firmware flashing is part of this refactor. SSH host-key enrollment/rotation
and historical-artifact retention remain additional security gates.

## What this assessment completes

The current boundary/caller/configuration inventory and native-alternative
comparison for #48. Prototypes, migration implementation, package builds, native
privilege/CSRF tests and deployment acceptance remain outstanding. No security
issue should be closed on this document alone.

## Implemented prototype: status-only private IPC

`worker_ipc.py` now implements a version-1 newline JSON status protocol,
`StatusServer` and `query_status`. It creates no directories, reads no firewall
configuration and starts no broker/AP work. It requires an existing root-owned
0700 parent, non-writable root-owned ancestors, and a root-owned 0600 Unix
socket. Symlinks and pre-existing/stale socket paths are refused, not deleted.
Cleanup removes only the inode created by this instance. A serial server with a
backlog of four avoids per-connection thread growth; frames are capped at 4096
bytes, with a two-second absolute socket deadline. The injected status provider
must remain quick and local: this prototype does not preempt a blocked provider
callback. Load/fairness and lock-contention acceptance remain required.

Only `{version: 1, action: "status"}` is accepted. The response projects `status`
and boolean `poll_running`, deliberately omitting poll summaries, addresses,
identities and exceptions. Duplicate Python JSON fields, invalid framing,
unknown keys/actions/versions and malformed response types fail closed.
No shell, filesystem path, URL, arbitrary dispatcher or TCP fallback is exposed.

`worker_status.py` accepts no arguments and queries the fixed private socket.
`ConfigdWorkerClient.php` calls only `openwrtadminipc status`, validates bounded
versioned output and maps failure to a generic unsuccessful BrokerClient-shaped
envelope without retry. It does not substitute missing state with success.
`examples/configd/actions_openwrtadminipc.conf` registers this fixed operation
for wheel as a prototype; it is intentionally outside installed action files.
Actual configd caller/group semantics must still be tested natively.

**Historical prototype state (superseded by full cutover below):** the broker did not instantiate `StatusServer`,
controllers still used HTTP `BrokerClient`, the prototype action was not installed and
TCP 9783 was unchanged. Copying only the adapter does not migrate anything.
Existing frontend status includes more fields; this smaller contract must not
silently replace it. Test native serialization/timeouts and explicit UI contract
mapping before switching a caller. No production deployment helper is expanded
for these prototype files yet.

Tests cover synthetic socket round trips, status projection, malformed/oversized/
truncated frames, deadlines, duplicate keys, callback exception masking, path
policy, existing-path refusal, replacement-safe cleanup and fixed CLI arguments.
Socket fixtures isolate transport testing from path policy; they do not prove
FreeBSD peer denial. PHP uses a stub Backend: it is not framework/configd/ACL
acceptance. Next: isolated native configd/PHP/socket tests, bounded worker status
integration and private generated configuration before any production cutover.

### Native acceptance and bounded deployment

The status prototype has now been installed and tested on native OPNsense:
Python regression suite (323 tests, 10 platform skips), PHP source lint and
adapter fixtures; real configctl and Core Backend PHP round trips to a temporary
synthetic status provider; unprivileged direct socket denial; and fail-closed
adapter behavior after stopping that provider. The PHP call explicitly limits
configd execution to five seconds and connection waiting to two seconds instead
of inheriting the platform's long defaults.

The four-file installation consists of worker_ipc.py, worker_status.py,
ConfigdWorkerClient.php and the example's fixed configd action. Configd was
reloaded by a service restart. Existing production broker/controllers were not
modified or restarted. No persistent status socket/provider was enabled: the
installed action currently reports unavailable, intentionally. Synthetic status
is never presented as production worker health. This proves native transport,
not browser authorization, full lifecycle or production migration acceptance.

Recovery for this new-file-only slice: remove only those four recorded additions,
then reload configd. Do not restore databases, remove existing actions, or replay
jobs. Deployment records must retain hashes and absent-file markers privately.
Future package integration still needs an installed action under src, native
worker lifecycle and generated configuration before replacing any caller.

## Full management transport cutover (PR #51)

The production worker now binds only root-owned Unix sockets inside a root 0700
runtime directory. PHP BrokerClient stages at most 1 MiB JSON in an exclusive
0600 file in `/var/run/openwrtadmin-requests` (www-owned 0700). A fixed wheel-gated
configd action receives only a random 128-bit identifier, consumes the regular,
non-symlink, single-link request file once, validates a fixed method/route schema,
and relays it to the worker. Root and www request-file owners are supported for
OPNsense's root CGI and www FPM deployments. Payloads do not enter argv/configd
logs. There is no HTTP fallback, caller-selected socket, shell command or file
path. Existing API method/CSRF/ACL and policy action validation remain in force.

The long-lived worker retains polling, databases, job leases, deduplication and
quarantines. Existing handlers are reused **in-process**, not exposed by a TCP
listener. The status-only bridge remains available with its minimal projection.
At most eight concurrent management handlers are accepted; ingress/egress frames
and transport deadlines are bounded. A deadline/disconnection is uncertain, not
proof that a mutation failed; callers must inspect retained job state, never
blindly retry. Operations are not killed mid-rollback when their caller leaves.

Lifecycle uses rc.d rather than a second daemon implementation in brokerctl.
A process-lifetime exclusive lock permits removing only root-owned stale sockets
on restart and prevents a second worker from stealing the live endpoint. An
unprivileged local process cannot reach worker sockets or consume staged requests.
The trusted web execution identity can invoke authorized management; this is not
isolation from a compromised root/web application. config.xml/template migration,
fine-grained roles and SSH enrollment/rotation remain separate #48/#10 gates.

Deployment requires a quiescent fleet (no running/queued targets), private source
and SQLite backups, native lint/tests, configd action reload and worker restart.
Verify real PHP/configd/worker calls, no port 9783 listener, AP reachability and
history preservation. On acceptance failure restore the backed-up files/modes,
reload configd and restart the prior worker; do not replay operations. No AP
configuration, package or firmware update is part of this migration.

## Generated runtime projection implementation

The next implementation replaces full XML reads in broker/logging/policy/syslog
preview with `runtime_config.read_root`. The native Config/Template generator is
the only Python configuration-loading entry point. Native rendering remains in
use; custom code is limited to bounded schema/permission checks, private staging,
atomic publication and failure invalidation. This is needed because the native
renderer writes targets directly before applying final permissions.

The projection is deliberately XML to retain existing consumers' parsed-node
contracts without rebuilding firewall configuration access. It contains only
plugin fields, LAN management address and two syslog retention values, with
explicit XML escaping. Native `+CHMOD` plus private staging protects the managed
key; key-file-reference conversion remains a possible later reduction, not an
implemented secret-free snapshot claim. All save/start hooks regenerate; external
configuration restores need explicit regeneration/startup. No XML fallback.

Installed OPNsense's Template constructor does not accept the newer upstream
`template_dir` parameter. Production uses only `target_root_directory`, verified
against the installed native implementation. Isolated tests change the fixture
loader only; they do not replace installed templates or read production config.

This does not close the package build/lifecycle and native authorization gates,
nor security #10's SSH trust enrollment/rotation and retention review.
