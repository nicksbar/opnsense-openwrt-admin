# Validation matrix

For repeatable Linux commands, native-source preflight and the operator cases
associated with Gitea implementation #10/#48, use [NATIVE_ACCEPTANCE.md](NATIVE_ACCEPTANCE.md). That runbook
separates synthetic fixtures, native sessions, real login, SSH and package gates.
Unfinished acceptance is now tracked in its linked GitHub issues. Local package
development does not require community admission, and completed implementation
issues need not remain open until all integration gates pass.

## Automated checks without AP access

`bash scripts/check.sh` runs Python fixtures, shell syntax, whitespace checks and
PHP fixtures when available. Tests use synthetic databases and mocked services.
DHCP fixtures use synthetic mounted XML and a temporary ISC lease file, never
the host's real config or lease store. They cover configured/disabled providers,
empty sources, expiry/recycled addresses, malformed responses, conflicts,
static fallback and safe source-error reporting. PHP SimpleXML (`php-xml` on
Debian) is required; both hosted job containers install it.
Rollout fixtures mock privileged ownership changes; production ownership
enforcement remains unchanged and ownership failures must surface explicitly.

`python3 scripts/check_ui_scripts.py` checks raw inline JavaScript in ten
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

## Native boundary acceptance evidence

Generated snapshot implementation has isolated native coverage: real installed
OPNsense Config/Template modules with synthetic empty/single/multi-AP models,
XML metacharacters and multiline key preservation, unrelated config exclusion,
private publication and invalidation after rendering failure. Full native tests
and PHP lint are separate from deployed save/start/restore acceptance. Fixture
loaders point only at staged templates; no production template or model is changed.

Security fixtures verify GET start/stop/restart/poll-now returns before configd
or worker access. To finish framework acceptance, test all management controller
families (General, Settings, Service, Policy, Logging) using logged-out requests,
a restricted authenticated user without the plugin privilege, and an authorized
operator with missing/invalid CSRF. Denial must occur before backend effects.
Use harmless payloads and isolated/synthetic backends; never use reboot, radio
changes or real apply as negative-test probes. Creation or permission changes to
native test accounts require an approved setup; do not reuse owner credentials
as evidence of restricted-user denial. Retain only sanitized results.

Still separate: SSH fingerprint enrollment and explicit rotation/recovery,
package-framework build plus install/upgrade/disable/removal/reboot, sensitive
artifact access/retention review, and production acceptance after coordinated
installation. These remain open GitHub acceptance gates; fixture passes do not
complete them. Gitea implementation closure is a separate scoped decision.

### Repeatable native session / model acceptance

On a private disposable native checkout with matching plugin source installed,
run `python3 scripts/native_boundary_acceptance.py --preflight` before
`python3 scripts/native_boundary_acceptance.py`. Preflight refuses mismatched
installed controllers/libraries/models/ACLs/runtime templates/generator and
does not claim any native cases passed. This is intentionally not
part of synthetic CI. It loads the installed OPNsense MVC framework, real plugin
controllers and ACL definitions without framework stubs. Configuration, users,
sessions, ACL cache, model saves/restores and rendered snapshots stay in a private
temporary directory; no controller action is dispatched and no backend runs.

The 25-case matrix covers General, Settings, Service, Policy and Logging:
anonymous denial; authenticated synthetic session without the plugin privilege;
authorized session with missing/invalid CSRF; and an authorized valid-token
positive control. Native model serialization/save/restore and native template
projection are also checked. This is stronger than mocked method tests but is
**not** an HTTP login/account provisioning test or clean package lifecycle test.
Live missing/invalid-CSRF checks and normal key-hidden responses remain separate.
The runner validates all 25 JSON case results and save/restore evidence before
projection, loads the verified checkout generator, and uses private `/tmp`
paths regardless of TMPDIR. Linux runner guard tests do not execute the framework.

Telemetry storage must create and upgrade root-private directories and a 0600
database even under a permissive umask; reject linked database files. SQLite
sidecars inherit the database's restrictive modes. A source-deployed installation
is not a package-managed installation: `pkg which` and plugin-framework availability
must be checked before claiming package install/upgrade/removal acceptance.
