# Platform-first community plugin readiness

## Destination and process

The target is a maintainable OPNsense community plugin. This fork can be a
staging area, not proof of acceptance or an independent official plugin feed.
Gitea remains the development home. Contributing to the original OpenWrt Admin
project and acceptance into `opnsense/plugins` are separate maintainer decisions;
coordinate ownership and avoid competing plugin names or release channels.
No public issue, PR, package publication or upstream contact is authorized by
this document. Obtain owner approval and review public-safe history first.

This long-term gate is tracked in
[GitHub #4](https://github.com/nicksbar/opnsense-openwrt-admin/issues/4), not as a
prerequisite for closing completed Gitea implementation work. A locally built
development plugin does not need community admission. Native security,
[local package/lifecycle acceptance](https://github.com/nicksbar/opnsense-openwrt-admin/issues/3)
and retention remain explicit independent gates linked from
[native acceptance](NATIVE_ACCEPTANCE.md).

Official plugin contribution guidance (checked 2026-12-13) asks for:

- An issue first, with time for discussion; proposals based on current master.
- BSD-2-Clause licensing, explanation of the problem/solution and code review.
- Existing-service integration, normally with MVC/API GUI pages; any service
  binary should be available in FreeBSD ports, with no bundled precompiled binary.
- Small reviewable initial submissions: a large initial codebase cannot be
  reviewed/integrated. Propose a minimal inventory/read-only slice and discuss
  the fleet architecture before offering the full application.
- AI-use disclosure including tool/model, and realistic maintainer ownership.
  Record actual provenance; do not invent model identities or contributor credit.

Before proposing that slice, resolve or explicitly discuss:

1. Existing upstream maintainer intent, namespace, license/dependency provenance,
   plugin metadata and ongoing maintenance/release responsibilities. Preserve
   current attribution; do not silently replace the maintainer field.
2. A clean FreeBSD/OPNsense package build using the plugins framework, declared
   dependencies, install/upgrade/removal, model migrations and configd integration.
   Our source-file deployment helpers are development tools, not package acceptance.
3. Security issue #10: native restricted-user/CSRF tests, authenticated privileged
   transport, host-key enrollment/rotation, secret preservation and retention.
4. Synthetic compatibility fixtures plus explicitly identified native/device
   coverage (#30). One household does not establish supported configurations.
5. Public documentation, complete-history privacy review, AI disclosure, repeatable
   test instructions and a small reviewable proposal (#31). No acceptance claims.

## Native controls before new mechanisms

For every new control, document: required outcome, existing platform mechanism,
version/capability evidence, optional dependencies, security/rollback properties,
and the smallest missing orchestration layer. Prefer a link to native controls
when no fleet-specific workflow is needed. Never bypass platform authorization.

- OPNsense: MVC models/forms and API endpoints for settings, framework ACL/CSRF,
  configd for privileged backend calls, templates for generated configuration,
  supported service lifecycle and native logging/retention. The former HTTP
  transport has been replaced by fixed configd/private Unix IPC and native
  generated configuration. Preserve that boundary; the #48 assessment is
  historical design context, not a reason to restore the old transport.
- OpenWrt: UCI for scoped configuration, ubus for advertised runtime operations,
  procd/service interfaces for lifecycle, native wireless/hostapd capabilities and
  logd for observation. Treat SSH as transport, not a reason for arbitrary shell.
- Identity: use the active OPNsense DHCP/neighbor provider, not an assumed AP DHCP
  server. Keep source/freshness evidence and handle missing/disabled providers.
- Packages: detect opkg/apk and release/target capabilities. Firmware uses the
  supported image/sysupgrade path and compatibility checks, not blanket upgrades.
  Existing execution quarantine remains until recovery gates pass (#9).
- Roaming: inspect actual wpad/hostapd and client capabilities; assess usteer or
  other available components before implementing policy. Installing full wpad,
  rpcd ACLs or steering daemons has security/resource costs and requires approval.

Native components do not inherently supply fleet intent, deduplication, rollout
history or safe cross-device sequencing. Custom orchestration must explain that
gap while retaining native execution and clearly labelled evidence.

## Evidence and references

- [OPNsense plugin contribution policy](https://github.com/opnsense/plugins/blob/master/CONTRIBUTING.md)
- [OPNsense module/plugin architecture and style](https://docs.opnsense.org/development/examples/helloworld.html)
- [OpenWrt UCI guide](https://openwrt.org/docs/guide-user/base-system/uci)
- [OpenWrt ubus guide](https://openwrt.org/docs/techref/ubus)
- [OpenWrt procd implementation](https://github.com/openwrt/openwrt/blob/main/package/system/procd/files/procd.sh)
- [UCI implementation](https://github.com/openwrt/uci/blob/master/cli.c)
- [ubus implementation](https://github.com/openwrt/ubus/blob/master/cli.c)

The OpenWrt documentation fetch was challenged/unavailable during this review;
UCI/ubus CLI and procd source were accessible. Those sources confirm mechanisms,
not universal availability or transaction safety on all releases. Recheck current
platform documentation and target capabilities when implementing a control.
