# Firmware-aware package planning

Packages & firmware is a read-only planner, not an installer. Selectively import
required/forbidden packages from a connected AP, edit intent and attach one
package profile to a configuration group. Other installed packages remain
unmanaged. Revision checks and deletion guards protect group associations.

Comparisons report missing/forbidden packages, full/basic wpad conflicts,
hardware/manager mismatch, core/kernel-image requirements and overlay warnings.
Package names alone do not prove FT/802.11k/v runtime capabilities. APK and opkg
inventory parsers have synthetic coverage, not universal hardware certification.

Blanket package upgrades are deliberately refused before SSH execution. No
install/remove/update/image-build/flash/reboot action is enabled.

## Remaining execution gates

- Resolve dependencies/removals through the installed package manager.
- Verify repository freshness, signatures, release, architecture and kernel ABI.
- Require firmware-image handling for kernel/kmod, libc and core networking.
- Validate image board/target metadata, signatures, hashes and free storage.
- Share mutation locks, durable idempotency and canary-first sequencing.
- Require explicit disruption consent and post-update management/radio/log checks.
- Reconcile lost connections and unknown outcomes instead of retrying blindly.
- Verify device-specific console/boot recovery before promising rollback.

UCI timed rollback cannot undo package transactions or firmware boot failure.
Keep package intent, policy SQLite and restricted UCI backups with private
recovery instructions. Do not publish inventory, household names or backup paths.

See [FLEET_JOBS.md](FLEET_JOBS.md) and [COMPATIBILITY.md](COMPATIBILITY.md).
