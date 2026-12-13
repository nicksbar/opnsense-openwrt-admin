---
name: validation-and-release
description: Use when validating OpenWrt Admin changes or preparing an authorized deployment and acceptance report.
---

# Validation And Release

1. Read AGENTS.md, docs/DEPLOYMENT.md, docs/VALIDATION_MATRIX.md and
   [boundary acceptance](../../../docs/NATIVE_ACCEPTANCE.md). Fetch Gitea,
   inspect worktree state and pin the reviewed commit. Do not overwrite local work.
2. Run relevant offline regression checks (bash scripts/check.sh and
   python3 scripts/check_ui_scripts.py). Docs-only changes need link/diff checks,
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
