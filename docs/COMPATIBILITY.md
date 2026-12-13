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
| Kea IPv4 clients | Configured-source discovery, lease/reservation fixtures, fixed configd lookup; never create associations from leases |
| ISC IPv4 clients | Enabled-interface discovery, UTC/epoch/never expiry and final-record fixtures; fixed lease path, native acceptance pending |
| dnsmasq IPv4 clients | Enabled IPv4-range discovery, native JSON lease and MAC-bound host fixtures; native acceptance pending |
| Static-only / no DHCP | Configured legacy static hints and empty-source fixtures; not evidence of a live lease |
| IPv6 and neighbors | Identity joining remains unsupported; do not infer MAC identity from DUID or recycled IP |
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

## Client-source boundaries

Discovery uses OPNsense's mounted configuration: `OPNsense/Kea/dhcp4/general/enabled`,
legacy `dhcpd/<interface>/enable`, and `dnsmasq/enable` with an IPv4 DHCP range.
Lookup actions are fixed `kea list leases4` and `dnsmasq list leases`; ISC reads
`/var/dhcpd/var/db/dhcpd.leases`. Source errors have fixed safe reasons and do not
hide associations. Invalid JSON/file formats fail visibly; invalid individual
records report partial enrichment. Lease inputs are capped at 4 MiB/10,000 rows.
Static hints support normalized MACs and a single IPv4 address per entry;
ambiguous/conflicting entries are omitted. No DHCP settings, DNS registration,
authoritative leases, AP packages or configuration are modified.

The parser supports standard ISC UTC dates, epoch dates and `ends never`.
Unknown file formats are not guessed. dnsmasq `expire: 0` is non-expiring;
`hostname: "*"` is unknown, not a client name. Lookup time and expiry are distinct
from lease renewal and AP telemetry. Required native/controller/browser acceptance
and additional IPv6/neighbor support remain tracked separately.

Schema/action references (facts, not runtime certification):
- [Kea DHCPv4 model](https://github.com/opnsense/core/blob/master/src/opnsense/mvc/app/models/OPNsense/Kea/KeaDhcpv4.xml)
- [Dnsmasq model](https://github.com/opnsense/core/blob/master/src/opnsense/mvc/app/models/OPNsense/Dnsmasq/Dnsmasq.xml)
- [Dnsmasq lease action](https://github.com/opnsense/core/blob/master/src/opnsense/service/conf/actions.d/actions_dnsmasq.conf)
