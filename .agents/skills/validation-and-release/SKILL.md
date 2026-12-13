---
name: validation-and-release
description: Use when validating OpenWrt Admin changes or preparing an authorized deployment and acceptance report.
---

# Validation And Release

1. Read AGENTS.md, docs/DEPLOYMENT.md, docs/VALIDATION_MATRIX.md and
   [boundary acceptance](../../../docs/NATIVE_ACCEPTANCE.md). Fetch Gitea,
   inspect worktree state and pin the reviewed commit. Do not overwrite local work.
2. Run relevant offline regression checks (`bash scripts/check.sh`, which includes
   UI syntax and PHP lint/fixtures). Docs-only changes need link/diff checks,
   not invented runtime evidence. Keep CI synthetic and credential-free.
3. Observe hosted CI for that exact commit. A queued run or job acceptance is not
   success. Native OPNsense tests use isolated fixtures and matching installed
   source verified by `native_boundary_acceptance.py --preflight`. A preflight
   pass is not case execution; a native synthetic-session pass is not real HTTP
   login, rendered UI, service or package lifecycle acceptance.
4. Only for an explicitly authorized deployment, inspect current installed hashes,
   manifest coverage (helpers/views/cache included), migration and rollback plan.
   Use the documented reviewed helper, restricted backup and pinned identities.
   No AP upgrade/reboot/config changes merely to exercise a workflow.
5. Verify installed hashes, backend evidence, authenticated rendered UI and relevant
   negative privilege/CSRF cases. Report unperformed checks explicitly. Keep raw
   client/log/config evidence private, not in the repository or PR artifacts.
6. Report commit, actual checks/skips, deployment status, backup/recovery evidence
   privately, and remaining gates. Observations saved do not mean health passed;
   archived history does not mean capacity freed. Keep unfinished acceptance
   gates open on GitHub; completed Gitea implementation issues may close with
   cross-links and explicit limitations, without requiring community admission.

## Resume and concurrent validation

Inspect existing evidence and installed hashes before retrying a completed
operation. If another worker owns acceptance, agree file ownership and leave its
runtime changes/evidence untouched; documentation edits do not require repeating
deployment. Stage only owned paths and recheck HEAD before committing/pushing.

For SSH changes, follow [SSH trust acceptance](../../../docs/SSH_TRUST.md#acceptance-and-recovery-checklist).
Never rotate a live AP key to manufacture acceptance evidence. A candidate scan
contacts an AP even though it does not change trust; synthetic CI must mock it.
For authorization, use the native boundary harness described in the validation
matrix, but do not report its synthetic sessions as an actual restricted HTTP
login. Keep package installation/lifecycle evidence separate from source rollout.

When reporting, identify the exact tested source and distinguish total tests,
skips and failures. Later commits do not inherit hosted CI success automatically.

## Local source installation

Use `sh scripts/install.sh` to preview and `--apply` for an authorized interactive
installation on OPNsense. Test first-install, upgrade, no-op, busy refusal and
rollback with synthetic roots/services before native acceptance. Do not run it on
a live firewall just to validate docs. Keep historical rollout recipes in the
engineering reference; user instructions should explain the current path once.

## Versioned distribution

Read docs/RELEASING.md. VERSION must match the vSemVer tag on that host's
reviewed main. Choose versions independently from each host's release history.
Use the same release builder on both hosts; never mirror private ancestry or
retag an existing version. Test extraction, manifest/provenance, tamper rejection,
Git-free preview and shared installer rollback before proposing a release.
Keep incremental development in 0.1.x; a feature alone does not authorize a minor
bump. Preserve published tags even when correcting future numbering.
Creating tags/releases needs approval; fixture tags belong only in temporary repos.
CI skips runtime suites only for known docs-only changes and always runs full
checks for release tags. Queued assets or workflow configuration are not publication
proof. Verify actual downloadable assets/checksum after an authorized release.

For delivered-artifact acceptance, follow the checklist in docs/RELEASING.md:
download/verify the published assets and execute the archive's real CLI, including
a repeat no-op check. A local rebuild or direct install() call is not equivalent.
Use the approved browser hostname/session before diagnosing a certificate blocker;
read menu routes, check actual rendered data and restore temporary UI filters.
Do not weaken TLS or infer write/ACL acceptance from read-only page rendering.

Before approved public promotion, review the public history/metadata as well as
the tree. Compare the proposed public tree with the pinned Gitea source and
account for intended differences; use the previous GitHub release as the
changelog baseline. Never reuse a published version on the same host. Do not assume another host's
job token, release event or upload has been proven by a Gitea success.
