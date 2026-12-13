#!/usr/bin/env python3
"""Offline syntax check for fleet templates; no broker, browser or AP access."""
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VIEWS = ROOT / 'src/opnsense/mvc/app/views/OPNsense/OpenWrtAdmin'


def main():
    with tempfile.TemporaryDirectory(prefix='owa-js-check-') as tmp:
        for name in ('configuration', 'packages', 'diagnostics', 'stats',
                     'general', 'index', 'logs', '_logging_plan', '_ssh_trust', 'clientstats'):
            blocks = re.findall(r'<script(?:\s[^>]*)?>(.*?)</script>', (VIEWS / (name + '.volt')).read_text(), re.S)
            if not blocks:
                raise ValueError('No inline scripts: ' + name)
            for index, block in enumerate(blocks):
                path = Path(tmp) / (name + '-' + str(index) + '.js')
                path.write_text(block)
                subprocess.run(['node', '--check', str(path)], check=True)
    print('PASS: fleet template JavaScript syntax')


if __name__ == '__main__':
    main()
