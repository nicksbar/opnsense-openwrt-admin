# Validation matrix

## Automated checks without AP access

`bash scripts/check.sh` runs Python fixtures, shell syntax, whitespace checks and
PHP fixtures when available. Tests use synthetic databases and mocked services.
Rollout fixtures mock privileged ownership changes; production ownership
enforcement remains unchanged and ownership failures must surface explicitly.

`python3 scripts/check_ui_scripts.py` checks raw inline JavaScript in nine
templates. The dashboard contains generated Volt JSON and requires native
rendering; raw syntax checks do not validate translations, framework behavior,
API contracts or visual layout.

## GitHub-hosted CI

`.github/workflows/offline-tests.yml` runs on `ubuntu-latest` for pushes, pull
requests and manual dispatch. A disposable Node 22 Debian container installs
Python, PHP, Bash and Git, then runs offline fixtures, all PHP source lint and
fleet JavaScript syntax. Checkout is SHA-pinned, repository permissions are
read-only and Git credentials are not persisted. No secrets, live-device access,
deployment or self-hosted runner are required. PHP lint failures fail the job.
The job trusts only its exact mounted checkout for Git ownership checks; the
checkout action's temporary safe-directory configuration is not assumed to
persist into later container shell steps.

The existing `.gitea/workflows/offline-tests.yml` uses self-hosted Linux labels
and the same offline check commands. Runner assignment is installation-specific.
A configured workflow is not evidence of a successful hosted run.

## Native OPNsense acceptance

Use an isolated, restricted temporary checkout, not installed plugin paths.
Run the Python suite, PHP fixtures/lint, Volt compilation and native loopback
syslog harnesses. Record actual results and platform skips privately. Native
syntax/API success is not rendered UI evidence.

## Operator-approved live acceptance

1. Pin SSH identity; inspect installed versions, hashes, drift and available space.
2. Refuse active/uncertain applies and capture restricted file/SQLite backups.
3. Approve a bounded release and explicit migration/rollback plan.
4. Activate only affected services; verify unchanged AP reachability and logging.
5. Use the authenticated browser to test import/save/compare, job history,
   settings, key-hidden defaults, filters, pagination and stale/error notices.
6. Validate negative ACL/CSRF cases in an isolated environment.

Do not perform disruptive VLAN/radio/package/firmware writes merely to make
a checklist pass. Keep addresses, household observations, credential incidents,
backup locations and raw output out of public validation reports.
