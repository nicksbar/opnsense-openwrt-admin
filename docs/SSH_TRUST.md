# SSH host enrollment and rotation

Uses installed OpenSSH (`ssh-keyscan`, `ssh-keygen`, `ssh`), native MVC ACL/CSRF
and the existing configd/private-worker boundary. No AP agent or package needed.
Keyscan discovers public candidates; it cannot establish their authenticity.

1. Add an inventory AP, then open **SSH host identity** on Inventory.
2. Inspect saved trust; discover candidates without changing trust.
3. Obtain a SHA256 fingerprint independently (AP console, or an already trusted
   administrative channel: `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`
   where that OpenSSH key exists). OpenWrt commonly uses Dropbear: inspect its
   native host key with the installed compatible tooling. Do not assume OpenSSH
   host-key paths on OpenWrt or install components solely for this step.
4. Enter the independently verified fingerprint, check confirmation, then enroll.
5. Refresh AP status and confirm connectivity. This does not authorize a key on
   the AP, change its configuration, or prove the supplied login key works.

For a legitimate host-key change, resolve queued/running/interrupted fleet work
and outstanding configuration jobs first. Discover and independently verify the
new key, then explicitly rotate. All key types for this address are replaced by
that one verified key. Unrelated addresses and explicit aliases remain. Hashed
entries use native OpenSSH lookup/removal. Wildcards, CA and revocation rules
require manual native-file review, not automatic rewriting.

Changing inventory or trust while confirming invalidates confirmation. A timeout
or audit write failure is ambiguous: inspect current saved trust and audit before
retrying. No retry automatically enrolls, deletes trust, or relaxes verification.
Bounded private audit retains the latest 128 events (10 per address in the UI),
operator identity, fingerprints, before/after and pending/completed status.
No private keys are stored in that audit. A pending event is not proof of success.

Upgrade all changed Python helpers, controller and included Volt view together.
Existing entries remain usable; absent trust now fails closed (no polling TOFU).
Trust revision changes invalidate multiplexed session names and cause log tunnels
to reconnect. Prior idle sessions expire normally; no AP reboot/disconnect test
is required. Protect known_hosts and its directory as 0600/0700 respectively.
Back up private trust and audit together before migration; rollback must not
silently reintroduce first-use trust. No trust-file rewrite is needed to upgrade.

Synthetic tests cover enrollment, rotation, hashed entries, alias preservation,
wrong fingerprints, stale revisions, replay, unsafe storage and API actor spoofing.
Native PHP/OpenSSH, rendered UI and disposable-target changed-key acceptance must
be recorded separately; never rotate production AP keys merely as a test.

## Acceptance and recovery checklist

For Linux tool setup, exact-source native preflight and the separate HTTP/package
gates, use [boundary acceptance](NATIVE_ACCEPTANCE.md). This section owns the
trust-specific operator cases; the native session harness does not exercise them.

Use a disposable native OPNsense environment and synthetic/disposable SSH target
for trust mutations. Production AP trust is not a test fixture. Record the source
commit and sanitized outcomes; keep real keys, addresses and audit output private.

- **Baseline:** back up private trust/audit, record existing trust revisions and
  ensure unrelated inventory entries remain unchanged. Verify 0700 directories
  and 0600 files, and deny an unprivileged read.
- **Enrollment:** scan the disposable inventory target; scanning alone must not
  write trust. Independently verify its fingerprint. Reject a wrong fingerprint,
  stale confirmation and replay; accept the confirmed candidate, then verify a
  normal strict-verification connection. This is not AP login-key provisioning.
- **Rotation:** change only the disposable target key. Confirm ordinary access
  rejects the mismatch. Resolve outstanding jobs, independently verify the new
  candidate and explicitly rotate. Verify old trust is replaced only for that
  address, unrelated/alias entries survive, and logging sessions use new trust.
- **Authorization:** check logged-out and restricted-account HTTP requests are
  denied, plus missing/invalid CSRF for an authorized operator. Use harmless
  payloads; denial must precede trust changes. An owner session or mocked/native
  session harness is not restricted-account login evidence.
- **Recovery:** for a timeout or pending audit entry, inspect saved trust and
  audit before retrying. Never equate an error response with an unchanged file.
  Recover using reviewed private backups without restoring automatic first-use
  trust; do not delete known_hosts or disable strict checking as a workaround.

Report synthetic, native CLI/framework and rendered UI/disposable-target results
separately. Implementation in this branch is not proof of deployment, successful
rotation in the installed UI, or completion of native security acceptance.
The Gitea implementation record is now separate from
[native SSH/security acceptance](https://github.com/nicksbar/opnsense-openwrt-admin/issues/2);
closing the former does not certify the latter.
