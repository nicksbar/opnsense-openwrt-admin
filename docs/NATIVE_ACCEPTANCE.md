# Testing the management boundary

Use this checklist with [VALIDATION_MATRIX.md](VALIDATION_MATRIX.md),
[SECURITY.md](SECURITY.md) and [SSH_TRUST.md](SSH_TRUST.md). Passing one layer
does not pass the others. Gitea implementation issues #10/#48 may close when
their scoped changes are merged; unfinished acceptance is tracked separately:

- [Native security/SSH acceptance](https://github.com/nicksbar/opnsense-openwrt-admin/issues/2).
- [Local plugin package/lifecycle acceptance](https://github.com/nicksbar/opnsense-openwrt-admin/issues/3).
- [Community integration and maintainer review](https://github.com/nicksbar/opnsense-openwrt-admin/issues/4).
- [Historical-artifact retention decision](https://github.com/nicksbar/opnsense-openwrt-admin/issues/5).

Local plugin development/build/install does not require community admission.
These gates still block their respective readiness claims, not ordinary
implementation PR closure. Moving them is not a passing result.
Work through feature branches/PRs; do not deploy, rotate keys, change real accounts
or restart services merely to run tests.

## 1. Repeatable checks on a Linux development host

From a clean checkout, run:

```sh
bash scripts/check.sh
python3 scripts/check_ui_scripts.py
```

PHP fixtures are optional in a local run when PHP is absent; that skip is not a
PHP pass. The following disposable container runs the full hosted-check toolset
without installing dependencies on the shared host:

```sh
docker run --rm \
  --mount "type=bind,src=$(pwd),dst=/workspace,readonly" \
  --workdir /workspace \
  -e PYTHONPYCACHEPREFIX=/tmp/owa-pycache \
  node:22-bookworm bash -eu -c '
    apt-get update
    apt-get install --yes --no-install-recommends \
      python3 python3-jinja2 php-cli php-xml bash git ca-certificates openssh-client
    git config --global --add safe.directory /workspace
    bash scripts/check.sh
    find src -type f -name "*.php" -print0 | xargs -0 -r -n 1 php -l
    php -l tests/native_boundary_acceptance.php
    python3 scripts/check_ui_scripts.py
  '
```

This assumes a regular checkout with its `.git` directory inside it. A linked
worktree needs its Git metadata mounted read-only at the referenced path too.
The checkout is mounted read-only; temporary databases, keys and caches remain
inside the disposable container. No host-network mode, AP access, device
credentials, production broker or host-service management is required.

These checks cover payload/method gates, synthetic Unix transport permissions,
projection failure handling, journal semantics, storage privacy and mocked SSH
trust changes. They do not load the native OPNsense framework or test login.
Record test counts, skips, command exit status and commit; inspect actual hosted
CI separately. Do not reuse historical run counts as current evidence.

## 2. Native framework/session/model checks

Use a private checkout on a disposable OPNsense instance with the matching
plugin source already installed through a separately approved procedure. The
harness does not install anything. First run:

```sh
python3 scripts/native_boundary_acceptance.py --preflight
```

Preflight reads only plugin source files and compares installed controllers,
libraries, models/ACLs, runtime templates and the runtime generator with this
checkout. Missing, linked or mismatched source fails; do not bypass the check
or install over production just to satisfy it. It reports a source-set digest,
not a native test pass. Record native OS/PHP/framework versions separately.

Then, on that same disposable instance:

```sh
python3 scripts/native_boundary_acceptance.py
```

The harness uses real installed framework/controller classes and ACL definitions,
but synthetic users, sessions and configuration. It calls route guards, **not**
controller actions: no configd/worker operation or AP command is dispatched.
It requires exactly 25 cases across General, Settings, Service, Policy and
Logging: anonymous, restricted session, missing CSRF, invalid CSRF, and authorized
valid-token control. Positive controls prevent an always-deny guard from passing.

Real model serialization/save/restore and runtime projection use only a
caller-owned 0700 `/tmp/owa-boundary-*` directory. The generator is loaded from
the checkout, and matching installed native templates are used. The directory
is removed on success or failure. Exact JSON results are checked before claiming
a pass; a failed subprocess, partial matrix or projection mismatch is a failure.
The output does not include configuration, accounts or key material.

**Not covered:** real HTTP routing/login/account provisioning, role assignment,
rendered Volt/browser behavior, installed service lifecycle, or package upgrades.
Do not report synthetic-session acceptance as restricted-account HTTP acceptance.

## 3. Actual HTTP authorization and CSRF

This requires explicit approval and a disposable instance. Create an enabled,
temporary local user without either the OpenWrt Admin management privilege or
all-pages access. Use a separate browser profile and normal login, not an owner
session or an injected session. Never paste credentials or tokens into issues.

Exercise read-only API requests from the actual browser with its normal CSRF
handling; do not use reboot, apply, radio, package or forwarding actions.

| Family | Read-only control |
| --- | --- |
| General | `/api/openwrtadmin/general/get` |
| Settings | `/api/openwrtadmin/settings/searchRouter` |
| Service | `/api/openwrtadmin/service/status` |
| Policy | `/api/openwrtadmin/policy/request` with `catalog` and empty data |
| Logging | `/api/openwrtadmin/logging/status` |

For each family, record:

- Logged-out denial or verified redirect to login, never a successful protected
  response. Native route guards may report 401 while HTTP routing redirects.
- Restricted logged-in user denied before backend effects; plugin UI also denied.
- Grant only the plugin management privilege, log out/in, then verify the
  authorized valid-token read-only control succeeds.
- Authorized POST with missing and invalid CSRF returns 403, not an empty success.
- Ordinary General/Settings responses omit managed private key fields.

Use synthetic inventory on the disposable instance and compare backend effects
without exposing raw output. If a positive control fails, investigate rather than
claiming the negative cases passed. Restore permissions/remove the temporary
user through the approved operator procedure afterward.

## 4. SSH trust UI and changed-key recovery

Use disposable SSH targets with synthetic inventory. The
[trust acceptance and recovery checklist](SSH_TRUST.md#acceptance-and-recovery-checklist)
owns baseline, enrollment, changed-key rotation, authorization and recovery cases;
record each of those outcomes, not a single generic SSH pass. Never rotate a
production AP host key for acceptance. Confirm nonterminal fleet/configuration
work prevents rotation; an uncertain response requires trust/audit inspection,
not an automatic retry or relaxed checking.

Offline mocked keyscan/keygen fixtures do not prove rendered UI or live transport
recovery. Record each layer separately.

## 5. Package, lifecycle and generated-configuration acceptance

Use a disposable native build/install environment with the matching official
`opnsense/plugins` framework. A source deployment and `pkg which` reporting
unowned files are not package acceptance. Do not uninstall or reboot production.

Record versions/dependencies and test clean build/install, upgrade with synthetic
settings/history retained, disable/enable/restart, reboot recovery and removal.
Verify private Unix transport, absence of TCP 9783, private generated configuration,
storage modes, failure when generation/worker is absent and preserved job IDs.
Test a harmless synthetic model save and configuration restore/regeneration,
including failure invalidation so stale inventory/credentials are not reused.
Document retained data after uninstall and a reviewed recovery plan; do not
automatically delete journals, logs, configuration or trust.

## 6. Historical artifacts and reporting

Current redaction and 0600 files do not erase old database pages, archives,
configuration backups or deployment copies. The operator must choose retention
(private/offline recovery or separately approved removal) for each artifact
class. No deletion is authorized by this checklist. Report decisions and access
denial with synthetic labels, never real paths, client identities or contents.

For each case, report only:

```text
Case: native-session / HTTP-restricted / SSH-rotation / package-upgrade / ...
Source: exact commit and preflight source digest, when applicable
Environment: native/software versions or disposable Linux container
Result: pass / fail / blocked / not run
Expected versus observed: safe status, count or permission verdict
Skipped or remaining gates: explicit reason
Production/AP/account changes: none, or separately approved disposable scope
```

Keep raw logs, sessions, private backups, tokens and screenshots out of Git and
public PRs. Attach sanitized evidence to the Gitea PR/issues, preserving which
commit and environment were actually tested. A branch update invalidates any
affected exact-source acceptance until rerun; it does not erase prior evidence.
