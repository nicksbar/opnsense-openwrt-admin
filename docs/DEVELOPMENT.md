# Development

This fork builds on [Udo/opnsense-openwrt-admin](https://github.com/Udo/opnsense-openwrt-admin)
at baseline `61a45352c0462418e5e339ccdffe9c367468a4ed`. Preserve upstream
copyright, attribution and the BSD license.

## Repository workflow

[AGENTS.md](../AGENTS.md) is the authoritative contributor/agent guidance;
[CLAUDE.md](../CLAUDE.md) imports it for Claude Code. Develop on feature branches
and open Gitea PRs, with Gitea issues as the primary backlog. Never push directly
to `main`. Port approved, public-safe changes through separate GitHub branches
and PRs without importing private Gitea ancestry.

Deferred acceptance/integration blockers live on GitHub:
[native security](https://github.com/nicksbar/opnsense-openwrt-admin/issues/2),
[local packaging](https://github.com/nicksbar/opnsense-openwrt-admin/issues/3),
[community readiness](https://github.com/nicksbar/opnsense-openwrt-admin/issues/4)
and [historical retention](https://github.com/nicksbar/opnsense-openwrt-admin/issues/5).
Keep Gitea issues scoped to implementation and cross-link transferred gates.
Community admission is not required to develop/build/install a local plugin;
neither transfer nor implementation closure claims acceptance passed.

Keep reusable rules here and in AGENTS.md rather than duplicating tool-specific
instructions. Add custom skills only for recurring workflows that need more
than these rules and the existing runbooks.

## Offline checks

```sh
bash scripts/check.sh
```

This includes UI syntax, PHP lint/fixtures and CI classifier tests. See
[release policy](RELEASING.md) for tag builds and change-scoped hosted checks.

Use synthetic fixtures, temporary databases and mocked SSH/services. Never start
the production broker or contact APs as part of CI. PHP fixtures run locally
when PHP is available; hosted checks require it.
For a shared Linux host without PHP, use the read-only disposable container
command in [boundary acceptance](NATIVE_ACCEPTANCE.md#1-repeatable-checks-on-a-linux-development-host).
The same runbook defines native-source preflight, real HTTP positive/negative
controls, package lifecycle and sanitized reporting for #10/#48.

## Contribution gates

- Make focused changes with regression tests and explicit errors.
- Separate Linux checks from native OPNsense and authenticated browser evidence.
- Review schema compatibility, backups and rollback before deployment.
- Never commit credentials, keys, config.xml, real logs, client identities,
  operational screenshots, private service URLs or deployment evidence.
- Use documentation addresses and synthetic labels in examples.
- Review the complete proposed public history, not just its final tree.

See [VALIDATION_MATRIX.md](VALIDATION_MATRIX.md),
[DEPLOYMENT.md](DEPLOYMENT.md) and [COMPATIBILITY.md](COMPATIBILITY.md).

Security boundary and remaining audit gates: [SECURITY.md](SECURITY.md).

Platform-first architecture and community acceptance: [COMMUNITY_READINESS.md](COMMUNITY_READINESS.md).
Repository workflow skills: `.agents/skills/platform-first-design/` and
`.agents/skills/validation-and-release/`. These supplement, not replace, AGENTS.md.

## Native plugin refactor

Prioritize the [boundary assessment and staged migration](NATIVE_PLUGIN_REFACTOR.md)
for #48 before expanding privileged execution. Its inventory is an assessment,
not proof of deployed transport isolation or completion of security #10.

## Documentation and parallel acceptance

When a validation worker is active, documentation work can proceed on the same
feature branch without rerunning deployment or changing its runtime files. Check
HEAD and the worktree before and after edits, stage only owned paths, and preserve
uncommitted work. Share the new commit with the validation owner: a previous
exact-commit CI result does not apply automatically to the updated branch.

Keep README capabilities distinct from installed-version claims. Put durable
procedures in runbooks and reusable decision rules in repository skills. Avoid
fixed test totals in general docs; report actual totals/skips with the tested
commit in PR evidence. Skills and docs never grant deployment or trust-mutation
permission. For SSH acceptance use [the trust checklist](SSH_TRUST.md#acceptance-and-recovery-checklist).
