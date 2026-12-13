# Releases

## Version policy

`VERSION` is the single release version (also read by the draft native package
Makefile), starting at **0.1.0**. We use SemVer:

- `0.MINOR.PATCH` while interfaces and packaging are evolving: minor for features
  or breaking changes; patch for compatible fixes and documentation releases.
- `1.0.0` will mark an intentionally stable supported contract, not automatic
  community admission. Before and after 1.0, breaking changes need migration notes.
- Optional release candidates use `0.1.0-rc.1`. Tags are exactly `v` + `VERSION`.
- OPNsense configuration-model schema versions are independent; never bump those
  merely to publish an application release. We do not use OPNsense calendar versions.

A release is a manual source distribution, not an official OPNsense package.

## Publish on either host

1. Merge the reviewed changes, `VERSION` update and relevant migration/release notes
   into that host's `main`. Check hosted CI and review the release contents.
2. Tag that commit and push **that tag only**, or create/publish a release in the
   host's UI, choosing a new matching tag on `main`.
3. The Versioned release workflow checks the version and main ancestry, runs the
   full offline suite, and builds/uploads:
   - `openwrt-admin-VERSION.tar.gz`
   - `openwrt-admin-VERSION.tar.gz.sha256`
4. Verify both downloadable assets and their checksum before announcing the release.
   Add human release notes to the release page. Do not announce a failed build.

The release workflow also supports manual dispatch with an **existing tag** for
recovery. A tag alone creates a draft release which is published only after both
assets upload. A manually published release can be visible before its build ends;
wait for successful assets before using it. Direct API-created releases must emit
an Actions event or be followed by manual dispatch. Draft creation alone is not
publication. No real tag or release is created by a pull-request test.

Both hosts use the same builder and rules. Gitea remains primary; GitHub source
sync still requires review/approval. Tag each host's equivalent reviewed main
commit with the same version; do not mirror private ancestry. Commits and therefore
archive hashes can differ across the two histories. Compare the source tree IDs
and payload content when coordinating versions. Never reuse a version for different
application content or move a published tag. Build once per host from immutable
source; retries compare existing asset bytes and refuse replacement.

GitHub publishing uses its job token with `contents: write`. Gitea uses its built-in
job token (`gitea.token`); the repository/runner must permit release writes. No
personal token is embedded or copied between hosts. If publishing is denied, have
the repository operator grant scoped release-write access; do not disable controls.
Both runners need outbound HTTPS to their host's release API and upload endpoints.

## Artifact contents and verification

The archive contains only an allowlisted payload, installer helpers, manifest,
license and installation/release guidance. It excludes Git history, tests, private
configuration and operational evidence. The manifest pins file hashes/modes,
version, source commit and tree. Installed provenance lives at:

```
/usr/local/opnsense/scripts/OPNsense/OpenWrtAdmin/release-info.json
```

The archive uses deterministic metadata; identical source commits and tools should
produce identical bytes. The external checksum detects corruption, not authenticity:
obtain it and the artifact through the trusted release page. No signature or native
package certification is implied. Never pipe a download directly into a shell.

Build locally (Git/Python are needed on the **build host**, not the target):

```sh
python3 scripts/distribution.py v0.1.0 --output /tmp/openwrt-admin-release
```

This requires a clean tracked checkout of the exact existing tag on `origin/main`.
The installer needs only OPNsense's existing Python, PHP, Jinja2 and native modules.
See [installation](DEPLOYMENT.md) for the target workflow and recovery details.

## Verify the delivered artifact, not a substitute

For an authorized target acceptance run, download the published archive **and**
checksum from the same trusted release, then verify checksum, manifest version,
commit and paths before execution. Use the extracted archive's `sh install.sh`
preview and `--apply`, not a developer checkout or direct installer-library call.
Check installed hashes/modes/owners and `release-info.json`, fresh worker/AP
reachability and saved logging, plus a second invocation that no-ops without a
restart. Preserve private recovery backups and confirm trust/history/configuration
were not unexpectedly changed. A source rollback is not automatic database restore.

Use the approved hostname and authenticated shared browser for rendered checks;
a certificate failure at an IP URL does not establish that the hostname is broken.
Never disable TLS validation to manufacture a pass. Inspect the current menu/routes
rather than guessing URLs. Record exactly which views/interactions were tested;
read-only browser smoke is not restricted-user, save/restore or clean-install proof.

## Public promotion checklist

- Review the proposed public commits, author/commit metadata, docs, assets and
  complete artifact for private material. Keep local logs, backup paths and raw
  acceptance evidence out of the public source/history.
- Bring reviewed content onto a branch based on the GitHub repository's own main;
  do not push Gitea refs/history or retag its commits into GitHub. Review the
  resulting content diff and use a GitHub PR after explicit promotion approval.
- For the **same release version**, compare the exact reviewed release trees,
  not whichever main happens to be current. Later docs are still later content:
  promote them separately without moving the existing release tag, or publish a
  new patch version. Never silently rebuild an existing version from newer main.
- Treat GitHub hosted checks and its first release upload as separate evidence;
  successful Gitea builds do not prove GitHub token/runner/upload configuration.
  Repo docs after a release do not alter the immutable archive already published.
