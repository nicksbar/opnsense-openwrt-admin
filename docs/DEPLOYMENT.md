# Install or upgrade

OpenWrt Admin runs on OPNsense and manages OpenWrt devices over SSH.
You do not need to install an agent or update firmware on your APs.

This is a source installation, not yet a supported OPNsense community package.
Try your first installation on a disposable OPNsense system. Package lifecycle
acceptance is tracked separately from this installer.

## Before you start

- Download the versioned `.tar.gz` and matching `.sha256` from your trusted
  release page, then copy both to OPNsense. **Git is not required on OPNsense.**
- Run as root. Python 3, PHP, Jinja2 and native OPNsense MVC/configd modules must
  already be available. The installer checks prerequisites and installs no dependencies.
- Export a firewall configuration backup. Keep enough disk space for the plugin's
  private state and a source backup. Stop or finish pending configuration/fleet jobs.
- Read the changes you are installing. The script does not download updates,
  authenticate the repository, or decide which branch you should trust.

## Run it

Verify the archive against the published checksum (`sha256` on OPNsense), then
extract and enter the release directory. For example, for version 0.1.0:

```sh
sha256 openwrt-admin-0.1.0.tar.gz
cat openwrt-admin-0.1.0.tar.gz.sha256
# Compare the hashes before extracting or executing anything.
tar -xzf openwrt-admin-0.1.0.tar.gz
cd openwrt-admin-0.1.0
sh install.sh
sh install.sh --apply
```

The first command previews the number of files to install or replace. The second
asks for confirmation, checks staged sources, backs up installed files and private
state, briefly stops the plugin worker, installs the coordinated release, reloads
configd and checks the worker. It leaves unrelated files alone.

For upgrades, download and verify the new release, then run the same commands
from its extracted directory. Do not copy individual worker, controller or template files.
An already matching installation needs no restart.

The installer does **not** change AP settings, enroll SSH keys, install packages,
upgrade firmware, restart DHCP/firewall/PHP-FPM, or delete old backups. Worker
startup reconciles the saved local logging service and tunnels.

## First use

1. Open **Services → OpenWrt Admin** (`/ui/openwrtadmin`).
2. Choose or generate an SSH login key in Settings and authorize its public key
   on each AP using OpenWrt's normal SSH administration.
3. Add APs to Inventory. Discover their SSH host keys and compare fingerprints
   through an independent trusted channel before enrolling them.
4. Confirm Inventory, Clients and Logs show fresh data. A new empty inventory is
   valid; successful worker startup does not certify AP connectivity or UI behavior.

In the repository documentation, see [SSH identity](SSH_TRUST.md) and [logging](AP_LOGGING.md) for those workflows.
Only trusted AP administrators should have the plugin management privilege.

## If installation fails

The script prints a private recovery directory under `/root/openwrt-admin-backups`.
Its manifest records installed paths, original metadata and rollback status.
Ordinary activation failures trigger source rollback. Existing databases and keys
are never replaced with an older snapshot automatically.

Keep the directory private: it can contain credentials, client history and logs.
If rollback fails, stop and inspect the manifest before retrying. Recover the
coordinated files and original modes with the worker stopped, reload configd, then
start the worker. Restore databases only as a deliberate disaster-recovery step;
doing so can discard newer history. Power loss and interrupted installers require
manual recovery; this is not an independent recovery watchdog.

Old HTTP-based installations and developer-only narrow rollout tools are covered
in [the engineering reference](DEPLOYMENT_REFERENCE.md). They are not the normal
installation path. Clean package install/removal, reboot persistence and browser
acceptance still require native testing; source installation is not certification.

## Developer checkout (optional)

Developers with Git already installed can still use `sh scripts/install.sh` and
`sh scripts/install.sh --apply` from a clean trusted checkout. This is not required
for release consumers. See [release policy](RELEASING.md) for versioning and builds.
