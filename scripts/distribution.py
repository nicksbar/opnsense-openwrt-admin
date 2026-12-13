#!/usr/bin/env python3
"""Build the versioned, Git-free OPNsense source distribution (build host only)."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile

import release

# SemVer without build metadata: one immutable artifact identity per version.
VERSION = re.compile(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-rc\.([1-9][0-9]*))?\Z')
HELPERS = ('install.sh', 'install.py', 'release.py', 'transaction.py', 'logs_rollout.py')


def version_for_tag(repo, tag):
    version = (repo / 'VERSION').read_text().strip()
    if not VERSION.fullmatch(version) or tag != 'v' + version:
        raise ValueError('Tag must match VERSION: vMAJOR.MINOR.PATCH or vMAJOR.MINOR.PATCH-rc.N')
    return version


def verify_tag(repo, tag):
    version = version_for_tag(repo, tag)
    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=repo).strip()
    tagged = subprocess.check_output(['git', 'rev-parse', 'refs/tags/' + tag + '^{commit}'], cwd=repo).strip()
    if tagged != head:
        raise ValueError('Checkout is not the tagged commit')
    subprocess.run(['git', 'merge-base', '--is-ancestor', head.decode(), 'origin/main'], cwd=repo, check=True)
    if subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=no'], cwd=repo).strip():
        raise ValueError('Tracked checkout is dirty')
    return version


def build(repo, output, tag, *, checked=True):
    repo, output = Path(repo).resolve(), Path(output).resolve()
    version = verify_tag(repo, tag) if checked else version_for_tag(repo, tag)
    output.mkdir(parents=True, exist_ok=True)
    name = 'openwrt-admin-' + version
    archive = output / (name + '.tar.gz')
    if archive.exists():
        raise ValueError('Refusing to overwrite an existing distribution')
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / name
        root.mkdir()
        bundle = root / 'bundle'
        manifest = release.build(repo, bundle)
        info = {'version': version, 'commit': manifest['commit'], 'tag': tag,
                'tree': subprocess.check_output(['git', 'rev-parse', 'HEAD^{tree}'], cwd=repo, text=True).strip()}
        manifest.update(info)
        # Public provenance installed with the managed files; participates in
        # ordinary hash verification, no-op detection and source rollback.
        relative = release.SCRIPTS + 'release-info.json'
        data = (json.dumps(info, sort_keys=True, indent=2) + '\n').encode()
        p = bundle / 'payload' / relative
        p.write_bytes(data); p.chmod(0o644)
        manifest['files'].append(dict(path=relative, sha256=release.digest(data), size=len(data), mode=0o644))
        (bundle / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        release.verify(bundle)
        for helper in HELPERS:
            target = root / 'scripts' / helper
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(repo / 'scripts' / helper, target)
            target.chmod(0o755 if helper.endswith('.sh') else 0o644)
        (root / 'install.sh').write_text('#!/bin/sh\nset -eu\nHERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)\nexec sh "$HERE/scripts/install.sh" --bundle "$HERE/bundle" "$@"\n')
        (root / 'install.sh').chmod(0o755)
        for source, target in [('LICENSE', 'LICENSE'), ('README.md', 'README.md'),
                               ('docs/RELEASING.md', 'RELEASING.md'), ('VERSION', 'VERSION')]:
            shutil.copyfile(repo / source, root / target)
        docs = subprocess.check_output(['git', 'ls-files', '-z', 'docs'], cwd=repo).split(b'\0')
        for raw_name in docs:
            if not raw_name:
                continue
            name = raw_name.decode()
            if Path(name).suffix not in ('.md', '.png', '.jpg', '.svg'):
                continue
            source = release.checked_path(repo, name)
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        (root / 'INSTALL.md').write_text('Installation and recovery: see docs/DEPLOYMENT.md.\n')
        # Stable archive metadata; no build machine usernames, timestamps or paths.
        with archive.open('xb') as raw, gzip.GzipFile(filename='', mode='wb', fileobj=raw, mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode='w', format=tarfile.USTAR_FORMAT) as tar:
                for p in [root, *sorted(root.rglob('*'))]:
                    info = tar.gettarinfo(str(p), str(p.relative_to(root.parent)))
                    info.uid = info.gid = info.mtime = 0
                    info.uname = info.gname = ''
                    info.mode = 0o755 if p.is_dir() or p.stat().st_mode & 0o111 else 0o644
                    if p.is_file():
                        tar.addfile(info, io.BytesIO(p.read_bytes()))
                    else:
                        info.mode = 0o755
                        tar.addfile(info)
    checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
    (output / (archive.name + '.sha256')).write_text(checksum + '  ' + archive.name + '\n')
    return archive


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tag')
    parser.add_argument('--output', type=Path, default=Path('dist'))
    args = parser.parse_args()
    print(build(Path(__file__).resolve().parents[1], args.output, args.tag))
