"""Read-only native syslog configuration renderer; never installs or reloads.

Use configured inventory, not transient reachable status. Caller owns activation,
local-address validation and rollback. Do not feed arbitrary payload hostnames in.
"""
import argparse
import ipaddress
import json
import socket
import sys
import uuid
import xml.etree.ElementTree as ET
from runtime_config import SNAPSHOT, read_root


def ipv4(value):
    address = ipaddress.IPv4Address(value)
    if address.is_unspecified or address.is_multicast or address.is_loopback or str(address) == '255.255.255.255':
        raise ValueError('unicast management IPv4 address required')
    return str(address)


def resolve_ipv4(host):
    return sorted({item[4][0] for item in socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_DGRAM)})


def inventory_sources(root, selected=None, resolver=None):
    """Return stable UUID -> peer IPs; fail on ambiguous/shared source identity.

    Hostname resolution is explicit and pinned for this render. DNS changes need
    a new render/validated activation, never payload-based discovery.
    """
    wanted = None if selected is None else {str(uuid.UUID(item)) for item in selected}
    found, owners = {}, {}
    routers = root.findall('./OPNsense/OpenWrtAdmin/routers/router')
    if len(routers) > 256:
        raise ValueError('inventory exceeds receiver limit (256)')
    for router in routers:
        ident = str(uuid.UUID(router.get('uuid', '')))
        if wanted is not None and ident not in wanted:
            continue
        if ident in found:
            raise ValueError('duplicate router UUID')
        address = (router.findtext('address') or '').strip()
        if not address:
            raise ValueError('router address required')
        try:
            peers = [ipv4(address)]
        except ValueError:
            # An invalid numeric address must not become a DNS lookup.
            try:
                ipaddress.ip_address(address)
            except ValueError:
                if resolver is None or any(c in address for c in '\r\n\x00/ :";{}'):
                    raise ValueError('literal IPv4 required unless hostname resolution explicitly enabled')
                peers = sorted({ipv4(item) for item in resolver(address)})
                if not peers or len(peers) > 16:
                    raise ValueError('hostname must resolve to 1–16 management IPv4 addresses')
            else:
                raise ValueError('unsupported management address')
        for peer in peers:
            if peer in owners:
                raise ValueError('multiple APs share the same source IP')
            owners[peer] = ident
        found[ident] = peers
    if wanted is not None and wanted != set(found):
        raise ValueError('selected router missing from inventory')
    return dict(sorted(found.items()))


def render(root, receiver_ip=None, port=5514, selected=None, resolver=None):
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError('dedicated receiver port must be 1024–65535')
    # Explicit override for non-LAN management networks. Dynamic/absent LAN
    # addresses fail closed; never substitute 0.0.0.0.
    receiver_ip = ipv4(receiver_ip or root.findtext('./interfaces/lan/ipaddr', ''))
    sources = inventory_sources(root, selected, resolver)
    if not sources:
        return '# No selected APs: receiver disabled (no source or listener).\n', {}
    if any(receiver_ip in peers for peers in sources.values()):
        raise ValueError('receiver address collides with an AP address')
    lines = [
        '# Generated from configured AP inventory; do not edit. No runtime activation.',
        'source s_openwrt_ap {',
        f'    network(ip("{receiver_ip}") port({port}) transport("udp") ip-protocol(4)',
        '        log-msg-size(8192) so-rcvbuf(262144));',
        '};',
    ]
    mapping = {}
    for ident, peers in sources.items():
        subject = 'openwrt_ap_' + uuid.UUID(ident).hex
        mapping[ident] = {'subject': subject, 'peers': peers}
        expression = ' or '.join(f'netmask("{ip}/32")' for ip in peers)
        lines += [
            f'filter f_{subject} {{ {expression}; }};',
            f'destination d_{subject} {{',
            f'    file("/var/log/{subject}/{subject}_${{R_YEAR}}${{R_MONTH}}${{R_DAY}}.log"',
            '        create-dirs(yes) owner("root") group("wheel") perm(0600) dir-perm(0700)',
            '        template("$(format-json receipt=${R_ISODATE} peer=${SOURCEIP} hostname=${HOST} program=${PROGRAM} message=${MESSAGE})\\n"));',
            '};',
            f'log {{ source(s_openwrt_ap); filter(f_{subject}); destination(d_{subject}); }};',
        ]
    return '\n'.join(lines) + '\n', mapping


def preview(root):
    """Non-secret GUI plan. Capabilities describe implemented actions, not health."""
    snippet, mapping = render(root)
    general = root.find('./OPNsense/Syslog/general')
    def value(name, default):
        text = general.findtext(name) if general is not None else None
        return default if text is None or not text.strip() else int(text)
    count, size = value('maxpreserve', 31), value('maxfilesize', None)
    if count < 1 or (size is not None and size < 1):
        raise ValueError('invalid inherited system retention')
    labels = {str(uuid.UUID(r.get('uuid', ''))): (r.findtext('hostname') or '').strip()
              for r in root.findall('./OPNsense/OpenWrtAdmin/routers/router')}
    return {
        'schema_version': 1,
        'preview_only': True,
        'activation_available': False,
        'forwarding_available': False,
        'delivery_test_available': False,
        'receiver': {'address': ipv4(root.findtext('./interfaces/lan/ipaddr', '')),
                     'port': 5514, 'transport': 'udp'},
        'retention': {'source': 'system', 'files_per_ap': count, 'max_file_mib': size},
        'routers': [dict(router_uuid=ident, label=labels.get(ident) or ident, **item)
                    for ident, item in mapping.items()],
        'configuration': snippet,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default=str(SNAPSHOT))
    parser.add_argument('--receiver-ip', help='default: configured static LAN IPv4')
    parser.add_argument('--port', type=int, default=5514)
    parser.add_argument('--router', action='append', help='UUID subset; default all configured APs')
    parser.add_argument('--resolve-hostnames', action='store_true')
    parser.add_argument('--preview-json', action='store_true', help='read-only GUI preview from saved inventory')
    parser.add_argument('--mapping', action='store_true', help='output non-secret UUID/source mapping instead')
    args = parser.parse_args()
    try:
        root = read_root(args.config)
        if args.preview_json:
            sys.stdout.write(json.dumps(preview(root)) + '\n')
            return
        snippet, mapping = render(root, args.receiver_ip,
                                  args.port, args.router,
                                  resolve_ipv4 if args.resolve_hostnames else None)
    except (ValueError, ET.ParseError, OSError):
        # Do not echo config values, exceptions or full XML (may contain keys).
        parser.exit(2, 'Invalid receiver/inventory configuration; no changes made.\n')
    sys.stdout.write(json.dumps(mapping, indent=2) + '\n' if args.mapping else snippet)


if __name__ == '__main__':
    main()
