#!/usr/bin/env python3
"""Isolated FreeBSD/OPNsense tests. Never reload the installed logging service.

Run as root on a test OPNsense host. Starts a temporary loopback-only syslog-ng
instance, with private output/control/persist files, then terminates it.
Native archive PHP is tested using a copy with config/model/service calls mocked.
"""
import datetime
import json
import pathlib
import socket
import subprocess
import sys
import tempfile
import time


def check_case(snippet, subject):
    with tempfile.TemporaryDirectory(prefix="owa-log-test-") as directory:
        root = pathlib.Path(directory)
        # Bind once to find a candidate, close immediately before starting the
        # isolated daemon. Startup failure (including a port race) fails the test.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        config = snippet.replace('ip("192.0.2.1")', 'ip("127.0.0.1")')
        config = config.replace('port(5514)', f'port({port})')
        config = config.replace('192.0.2.4/32', '127.0.0.1/32' if subject == 'example_a' else '192.0.2.4/32')
        config = config.replace('192.0.2.16/32', '127.0.0.1/32' if subject == 'example_b' else '192.0.2.16/32')
        config = config.replace('/var/log/', f'{root}/logs/')
        config_path = root / "syslog.conf"
        config_path.write_text('@version: 4.2\n@include "scl.conf"\n' + config)
        subprocess.run(['/usr/local/sbin/syslog-ng', '--syntax-only', '-f', str(config_path)], check=True)
        cmd = ['/usr/local/sbin/syslog-ng', '-F', '-e', '-f', str(config_path),
               '-p', str(root / 'pid'), '--control', str(root / 'control'),
               '--persist-file', str(root / 'persist')]
        with (root / 'daemon.stderr').open('w+') as errors:
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=errors)
            try:
                time.sleep(1)
                assert proc.poll() is None, 'isolated daemon failed to start'
                marker = subject or 'REJECT_THIS_PEER'
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
                    sender.bind(('127.0.0.1', 0))
                    sender.sendto(f'<30>Jan  1 00:00:00 forged-host test: {marker} "quoted"'.encode(),
                                  ('127.0.0.1', port))
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline:
                    files = list((root / 'logs').glob('*/*.log'))
                    if (subject and len(files) == 1 and files[0].stat().st_size) or (not subject and time.monotonic() > deadline - 7):
                        break
                    time.sleep(.1)
                assert len(files) == (1 if subject else 0), 'unexpected per-AP output'
                for subject, peer in ([(subject, '127.0.0.1')] if subject else []):
                    matches = list((root / 'logs' / ('openwrt_ap_' + subject)).glob('*.log'))
                    assert len(matches) == 1
                    p = matches[0]
                    records = [json.loads(line) for line in p.read_text().splitlines()]
                    assert len(records) == 1, records
                    record = records[0]
                    assert record['peer'] == peer, record
                    assert subject in record['message'] and '"quoted"' in record['message']
                    stamp = datetime.datetime.fromisoformat(record['receipt'].replace('Z', '+00:00'))
                    assert p.name == f'openwrt_ap_{subject}_{stamp:%Y%m%d}.log'
                    assert p.stat().st_mode & 0o777 == 0o600
                    assert p.parent.stat().st_mode & 0o777 == 0o700
                assert not any('REJECT_THIS_PEER' in p.read_text() for p in files)
                print('PASS: JSON escaping, peer attribution, rejected source, receipt-date paths, permissions')
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                if proc.returncode not in (0, -15):
                    errors.seek(0)
                    print(errors.read(), file=sys.stderr)
        check_archive(root)


def check_archive(root):
    source = pathlib.Path('/usr/local/opnsense/scripts/syslog/log_archive').read_text()
    # Guard transformations so platform changes fail instead of running live PHP.
    assert source.count('$logdir = "/var/log";') == 1
    assert source.count('$mdl = new \\OPNsense\\Syslog\\Syslog();') == 1
    lines = source.splitlines()
    assert any(l.startswith('require_once(') for l in lines)
    source = '\n'.join(l for l in lines if not l.startswith('require_once(') and not l.startswith('#!'))
    source = source.replace('$mdl = new \\OPNsense\\Syslog\\Syslog();',
                            '$mdl = (object)["general" => (object)["maxpreserve" => "2", "maxfilesize" => "1"]];')
    archive = root / 'archive'
    archive.mkdir()
    source = source.replace('$logdir = "/var/log";', '$logdir = ' + json.dumps(str(archive)) + ';')
    source = source.replace('<?php', '<?php\nfunction system_syslog_start() { echo "MOCK_REOPEN\\n"; }', 1)
    folder = archive / 'openwrt_ap_example_a'
    folder.mkdir()
    for date, count in [('20400101', 1), ('20400102', 1), ('20400103', 1100000)]:
        (folder / f'openwrt_ap_example_a_{date}.log').write_bytes(b'x' * count)
    unrelated = archive / 'unrelated.txt'
    unrelated.write_text('preserve me')
    harness = root / 'archive-test.php'
    harness.write_text(source)
    result = subprocess.run(['/usr/local/bin/php', str(harness)], check=True, capture_output=True, text=True)
    assert 'MOCK_REOPEN' in result.stdout
    assert not (folder / 'openwrt_ap_example_a_20400101.log').exists()
    assert (folder / 'openwrt_ap_example_a_20400103.0001.log').exists()
    assert unrelated.read_text() == 'preserve me'
    print('PASS: native log_archive discovers AP subjects, rotates oversized files and prunes history (mock reload)')


if __name__ == '__main__':
    for subject in ['example_a', 'example_b', None]:
        check_case(pathlib.Path(sys.argv[1]).read_text(), subject)
