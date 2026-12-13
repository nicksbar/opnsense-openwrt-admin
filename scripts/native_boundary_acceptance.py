#!/usr/bin/env python3
"""Explicit native-only acceptance; never dispatch actions or change live models.

Run on an OPNsense disposable validation checkout with the matching plugin
installed. Uses the real installed MVC framework and model, synthetic users,
private temporary configuration/session/cache paths and no AP credentials.
Not a replacement for HTTP login or package lifecycle acceptance.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile


REPO = Path(__file__).resolve().parents[1]


def verify_installed_source(repo, installed_root):
    """Only read plugin source, never configuration, credentials or telemetry."""
    repo, installed_root = Path(repo), Path(installed_root)
    paths = []
    for kind in ('controllers', 'library', 'models'):
        paths.extend((repo / 'src/opnsense/mvc/app' / kind / 'OPNsense/OpenWrtAdmin').rglob('*'))
    paths.extend((repo / 'src/opnsense/service/templates/OPNsense/OpenWrtAdmin').iterdir())
    paths.append(repo / 'src/opnsense/scripts/OPNsense/OpenWrtAdmin/runtime_config.py')
    records = []
    for source in sorted(paths):
        if source.is_dir():
            continue
        relative = source.relative_to(repo / 'src')
        target = installed_root / relative
        if source.is_symlink() or target.is_symlink() or not target.is_file():
            raise RuntimeError('Native acceptance source missing or linked: ' + str(relative))
        raw = source.read_bytes()
        if raw != target.read_bytes():
            raise RuntimeError('Native acceptance source mismatch: ' + str(relative))
        records.append(str(relative) + ':' + hashlib.sha256(raw).hexdigest())
    if not records:
        raise RuntimeError('No native acceptance source to verify')
    return {'matched_files': len(records),
            'source_sha256': hashlib.sha256('\n'.join(records).encode()).hexdigest()}


def preflight():
    native = Path('/usr/local/opnsense/mvc/app/config/config.php')
    if not native.is_file():
        raise RuntimeError('Native OPNsense framework required; Linux fixtures are not native acceptance')
    if not Path('/usr/local/bin/php').is_file():
        raise RuntimeError('Native PHP at /usr/local/bin/php required')
    return verify_installed_source(REPO, Path('/usr/local'))


def load_runtime():
    path = REPO / 'src/opnsense/scripts/OPNsense/OpenWrtAdmin/runtime_config.py'
    spec = importlib.util.spec_from_file_location('native_acceptance_runtime', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preflight', action='store_true',
                        help='Verify matching installed source only; do not run native cases')
    args = parser.parse_args()
    verified = preflight()
    if args.preflight:
        print(json.dumps(dict(verified, preflight='passed', native_cases_run=False)))
        return
    fixture = REPO / 'tests/native_boundary_acceptance.php'
    runtime_config = load_runtime()
    # The PHP fixture accepts only a private /tmp/owa-boundary-* root.
    with tempfile.TemporaryDirectory(prefix='owa-boundary-', dir='/tmp') as directory:
        root = Path(directory)
        root.chmod(0o700)
        result = subprocess.run(['/usr/local/bin/php', str(fixture), str(root)],
                                check=True, timeout=60, capture_output=True, text=True)
        evidence = json.loads(result.stdout)
        if (not isinstance(evidence, dict)
                or type(evidence.get('native_framework_cases')) is not int
                or evidence['native_framework_cases'] != 25
                or evidence.get('synthetic_model_save_restore') != 'passed'
                or evidence.get('live_accounts_or_config_modified') is not False
                or evidence.get('backend_actions_dispatched') is not False):
            raise RuntimeError('Native acceptance returned incomplete or unexpected evidence')
        for source, expected in [('saved.xml', '61'), ('config.xml', '60')]:
            target = root / ('runtime-' + expected)
            runtime_config.generate(directory=target, config_path=str(root / source))
            model = runtime_config.read_root(target / 'runtime.xml')
            if model.findtext('./OPNsense/OpenWrtAdmin/settings/poll_interval_seconds') != expected:
                raise RuntimeError('Saved/restored projection mismatch')
    print(json.dumps(dict(verified, **evidence, native_saved_restored_projection='passed',
                          production_config_changed=False)))


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, subprocess.CalledProcessError, subprocess.TimeoutExpired, json.JSONDecodeError) as error:
        if isinstance(error, RuntimeError):
            raise SystemExit(str(error)) from None
        raise SystemExit('Native acceptance failed; no passing evidence recorded. Inspect the isolated fixture locally.') from None
