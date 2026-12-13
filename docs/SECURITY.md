# Management security boundary

This is a privileged AP-management plugin, not an unprivileged inventory service.
Do not interpret the following controls as a completed independent security audit.

## Web and broker access

- OPNsense authenticates the web/API entry points. The plugin ACL currently grants
  `ui/openwrtadmin/*` and `api/openwrtadmin/*` as one management privilege; there
  is no read-only operator role. Grant it only to trusted AP administrators.
- API controllers inherit OPNsense framework authentication/CSRF behavior. Offline
  controller fixtures replace that framework: they prove payload/method gates,
  **not** authorization or CSRF enforcement. Native acceptance must include a
  logged-out request, an authenticated user without the plugin privilege, and
  missing/invalid CSRF tokens. Historical owner-session checks alone are not a
  complete least-privilege test matrix.
- The root worker exposes only private Unix sockets in a root-owned 0700
  directory, with 0600 socket modes. No production TCP/HTTP listener exists.
  Unprivileged local processes are outside that socket boundary; root remains
  trusted. The legacy HTTP handler is retained only for regression/route reuse.
- PHP management goes through the fixed wheel-gated configd action. Payloads
  travel via exclusive 0600 one-time files in a private www spool, not argv/logs.
  Both root CGI and www FPM file ownership are accepted. This does not isolate
  management from a compromised trusted web execution identity. Existing API
  authentication/CSRF remains essential. See the native plugin refactor runbook.
- Requests, responses and concurrency are bounded. Transport failure never proves
  a mutation did not run; inspect retained jobs before considering another apply.

## AP SSH trust

Polling and logging use strict native OpenSSH verification with a plugin-private
known_hosts file, no global/user SSH configuration, DNS trust, agent identity or
automatic key updates. Discovery never authenticates a device. Explicit enrollment
and rotation require an independently verified fingerprint and unchanged inventory
address/trust revision. Rotation replaces only that address's trusted keys; shared
aliases are preserved. See [operator workflow](SSH_TRUST.md). Existing trusted
entries are preserved, not retroactively independently verified. Never delete all
known hosts or disable checking to work around a changed-key error.

## Sensitive data and pending acceptance

Structured credentials and key material are masked in plugin logs and diagnostic
exports; arbitrary free-form secrets cannot be guaranteed detectable. Private
journals/backups still contain sensitive operational data and require restricted
access. Redaction is not retroactive secure erasure of old archives/backups.

Before claiming full native security acceptance, retain evidence under
[GitHub #2](https://github.com/nicksbar/opnsense-openwrt-admin/issues/2) for:

- native restricted-user ACL and full CSRF negative tests across management APIs;
- browser acceptance for key preservation/reveal and untrusted client/log text;
- host-key enrollment/rotation and changed-key recovery without relaxed trust;
- local broker transport authorization and upgrade/recovery compatibility;
- review of historical sensitive artifacts and explicit retention decisions
  under [GitHub #5](https://github.com/nicksbar/opnsense-openwrt-admin/issues/5).

Use the [boundary acceptance checklist](NATIVE_ACCEPTANCE.md) for exact commands,
positive/negative cases and safe evidence reporting. A native synthetic session
is not normal HTTP login; package lifecycle and retention decisions require
separate disposable/operator acceptance.

Offline boundary tests use isolated synthetic Unix sockets; they never start
the production broker or contact APs.
Native PHP-to-broker and brokerctl compatibility, rendered browser behavior and
live service acceptance remain separate deployment gates.

## Generated runtime configuration and service method guards

Current source replaces worker/helper full-firewall XML access with a private,
versioned template projection; only the fixed native generator opens config.xml
through OPNsense's Config module. Root-only staging and atomic replacement avoid
the native renderer's non-atomic live writes. Consumers reject unsafe modes,
symlinks/hardlinks, oversized or partial documents and unsupported schema; there
is no full-configuration fallback. The managed SSH private key is still included
in the private projection for existing SSH consumers. Protect it like a key file.
A failed regeneration removes the previous snapshot rather than silently using
outdated inventory/credentials. See the coordinated upgrade procedure.

Start, stop, restart and poll-now now explicitly require POST before configd or
worker access, independent of framework defaults. These method gates supplement,
not replace, OPNsense authentication, ACLs and CSRF enforcement. The new synthetic
negative fixtures do not establish native restricted-user acceptance.

These changes complete scoped Gitea implementation work but do not complete native SSH trust UI acceptance,
package lifecycle acceptance, historical-artifact retention decisions or the
native restricted-user/CSRF matrix. Those remain linked GitHub acceptance gates
in [the runbook](NATIVE_ACCEPTANCE.md). Community admission is not a prerequisite
for local development or closing merged implementation issues.
