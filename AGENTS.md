# Repository rules

## Development and review

- Gitea is the primary repository and issue tracker. Develop there first.
- Start every change on a feature branch. Push feature branches and open Gitea
  pull requests; never push directly to `main` or bypass branch protection.
- Do not merge a PR unless explicitly requested. Link relevant Gitea issues and
  report actual validation, limitations and remaining acceptance gates.
- Keep implementation issues in Gitea. Track deferred native/security acceptance,
  local package lifecycle, community integration and historical retention in
  GitHub issues, with cross-links. Completed implementation may close without
  community admission; transferring a gate does not mean it passed.
- Create nonduplicate Gitea issues for discovered feature work outside the task.
- Port reviewed changes to GitHub only when explicitly approved. Work from the
  current GitHub base on a publication branch and open a GitHub PR. Never push
  private Gitea ancestry, mirror refs/tags or force-push shared branches.

## Platform-first and community target

- Target a maintainable OPNsense community plugin, not a private appliance fork.
  Acceptance is a maintainer decision, not a consequence of passing our tests.
- Before adding a control, inspect current OPNsense/OpenWrt documentation and
  existing platform components. Reuse supported MVC/API, ACL, configd, templates,
  UCI, ubus and service lifecycle controls where they meet the requirement.
- Record the native option, availability/version limits and reason for any custom
  mechanism. An absent optional component is not a reason to silently install it.
- Keep privileged management behind fixed configd actions and private Unix IPC.
  Do not restore the former HTTP listener or add transport/config fallbacks.
  Backend programs consume the private template-generated snapshot, not config.xml;
  generate it through native OPNsense modules and fail closed on generation errors.
- Use OpenWrt scoped UCI changes and supported ubus/service interfaces. Discover
  capabilities, do not assume interface names, radios, package manager, DHCP-on-AP
  or k/v/r support. UCI rollback cannot undo package or firmware transactions.
- Missing components may be recommended with dependency, resource, compatibility
  and disruption costs; installation/enabling still requires operator approval.
- Keep fleet intent/history where platform controls do not provide it, but invoke
  native mechanisms for execution rather than rebuilding them.
- Follow PSR-12 for new PHP; preserve applicable licenses and attribution. External
  service binaries must be assessed against FreeBSD ports availability.
- Read [community readiness](docs/COMMUNITY_READINESS.md) before architectural or
  publication decisions. Use the repository skills under `.agents/skills/` for
  platform design and validation. Skills do not grant operational authority.

## Changes and validation

- Preserve upstream copyright, license and attribution.
- Keep changes focused; follow existing helpers, formatting and API contracts.
- Add regression tests for fixed or introduced behavior. Surface errors rather
  than returning success-shaped fallbacks.
- Use `bash scripts/check.sh` (includes UI syntax and PHP lint/fixtures) for
  relevant offline changes. PHP changes also require fixtures and source lint.
  Documentation-only changes need no runtime tests.
- Use synthetic fixtures, temporary databases and mocked SSH/services. Never
  start the production broker, contact APs or use device credentials in CI.
- Linux tests and raw JavaScript syntax are not native OPNsense, rendered Volt,
  browser, privilege or real-device acceptance. State these limits explicitly.
- For #10/#48 boundary testing, follow [native acceptance](docs/NATIVE_ACCEPTANCE.md).
  Verify exact installed source before native tests; never substitute mocked
  sessions for HTTP login or source deployment for package lifecycle acceptance.

## Privacy and operations

- Do not commit credentials, keys, config.xml, real logs/client identities,
  unredacted operational screenshots, private service URLs or deployment evidence.
  Explicitly requested documentation screenshots must mask identities before
  capture, be visually reviewed, and contain no raw capture or private metadata.
- Use synthetic labels and RFC 5737 documentation addresses in examples.
- Before GitHub publication, review the complete proposed history, metadata,
  files and artifacts for private material. A secret scanner is not a guarantee.
- Live deployment, service restarts and AP/firewall configuration changes require
  separate explicit approval, pinned identities, restricted backups and a
  reviewed migration/rollback plan. Never run deployment helpers blindly.
- Do not enable quarantined whole-config or blanket package upgrades. Package
  and firmware execution remain disabled until their documented gates pass.

See [development](docs/DEVELOPMENT.md), [validation](docs/VALIDATION_MATRIX.md),
[deployment](docs/DEPLOYMENT.md) and [compatibility](docs/COMPATIBILITY.md).

## Coordinated work and security acceptance

- Before resuming, inspect branch, diff and existing issue/PR evidence. Do not
  repeat deployment, enrollment or comments just because a completion was delayed.
- When another agent owns validation, keep documentation changes separate from
  its runtime files and evidence. Stage explicit paths; do not reset, stash or
  commit another worker's changes. Recheck the branch head before pushing.
- SSH discovery is not authentication. Never introduce polling TOFU, trust a
  keyscan result automatically, or replace known_hosts to resolve a mismatch.
  Enrollment/rotation requires independent fingerprint verification; ambiguous
  outcomes require saved-trust/audit inspection before any retry.
- Distinguish implementation, synthetic tests, native framework tests, real HTTP
  authorization, disposable-target trust acceptance and package lifecycle tests.
  Document pending gates; a PR merge or source deployment cannot close them.

## Human-facing documentation

- Describe the current workflow first. Put obsolete migrations and implementation
  chronology in the engineering reference, not the install quick start.
- Keep concise steps, defaults and actionable errors; link detailed security and
  acceptance evidence instead of repeating it in every section.
- The release installer is `sh install.sh` (preview) or `--apply`; it needs no Git.
  Developer checkouts retain `sh scripts/install.sh` and `--apply`
  (interactive installation). Reuse release path validation and backup helpers.
  Never trade locks, private backups, explicit trust or failure reporting for brevity.
- A source installer is not a community package. Keep package acceptance distinct.

## Versioned releases and CI

- Follow docs/RELEASING.md: Gitea and GitHub version independently; a vSemVer
  tag must match `VERSION` on that host's reviewed main commit. Never invent
  automatic version bumps.
- Tagging/publishing requires explicit approval. A workflow change does not authorize
  creating a release, pushing tags or syncing private Gitea history to GitHub.
- Reuse scripts/distribution.py and install.py; do not add a separate installer.
  Release consumers must not need Git, builds or dependency auto-installation.
- Docs-only CI may skip runtime tests; unknown/shared/security/workflow changes run
  the full offline suite. Releases always run full checks. Keep the stable check.
