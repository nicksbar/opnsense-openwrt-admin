# Compatibility

Fixture coverage is not hardware certification. Native OPNsense integration,
heterogeneous hardware and real firmware recovery require isolated acceptance.

| Scenario | Evidence / limitation |
| --- | --- |
| APK and opkg inventory | Synthetic parser coverage; physical compatibility must be verified |
| Mixed boards, targets or managers | Planner checks constraints; use hardware-specific groups/profiles |
| Full/basic wpad | Explicit requirements/exclusions; names do not prove roaming capabilities |
| DSA/swconfig, VLAN and guest networks | No universal network translator; require reviewed hardware-specific diffs |
| Multiple radios, mesh or wired-only devices | Explicit mapping and device-specific acceptance required |
| Single-slot/dual-image firmware | Boot-slot telemetry is not recovery proof; firmware writes disabled |
| Kea IPv4 clients | Synthetic lease/source coverage; never create Wi-Fi associations from leases |
| Other DHCP backends and IPv6 | Additional identity-source support remains incomplete |
| Framework privileges | Comprehensive non-admin ACL/CSRF and SSH enrollment/rotation acceptance required |

## Contribution and execution gates

Preserve upstream licensing and attribution. Demonstrate clean install, upgrade,
removal and recovery on a disposable OPNsense environment. Audit shipped ACLs
and lifecycle hooks. Review complete public history and examples for sensitive
data; never publish private acceptance records or deployment credentials.

Package/firmware execution requires solver, image and recovery gates documented
in [FLEET_PACKAGE_PROFILES.md](FLEET_PACKAGE_PROFILES.md). Do not enable writes
just to make the UI appear complete.

Run [offline checks](VALIDATION_MATRIX.md) without AP credentials. Separate
observed support, synthetic fixtures and unknowns in every public report.
