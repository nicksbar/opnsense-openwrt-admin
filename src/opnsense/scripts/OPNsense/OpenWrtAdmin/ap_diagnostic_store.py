"""Private bounded diagnostic history; never persists raw SSH output or log text."""
from contextlib import contextmanager
import fcntl
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import time

from ap_diagnostics import MAX_APS, MAX_SAMPLES, build_report, number

SCRIPT = r'''set -eu
ubus -S call system info
printf '\n__OWA_RADIOS__\n'
ubus -S call network.wireless status
printf '\n__OWA_LINK__\n'
ubus -S call network.device status '{"name":"br-lan"}'
printf '\n__OWA_BOARD__\n'
ubus -S call system board
printf '\n__OWA_SLOT__\n'
if command -v fw_printenv >/dev/null 2>&1; then fw_printenv -n boot_part 2>/dev/null || true; fi
'''
RETENTION = 7 * 86400
LIMIT = 1048576
HISTORY_APS = MAX_SAMPLES * MAX_APS


def parse_observation(raw, identity, now):
    if not isinstance(raw, str) or len(raw.encode()) > LIMIT:
        raise ValueError('Diagnostic response too large')
    info, raw = raw.split('\n__OWA_RADIOS__\n', 1)
    radios, raw = raw.split('\n__OWA_LINK__\n', 1)
    link, raw = raw.split('\n__OWA_BOARD__\n', 1)
    board, slot = raw.split('\n__OWA_SLOT__\n', 1)
    info, radios, link, board = map(json.loads, (info, radios, link, board))
    if not all(isinstance(v, dict) for v in (info, radios, link, board)) or len(radios) > 16:
        raise ValueError('Invalid diagnostic objects')
    rows = []
    for value in radios.values():
        if not isinstance(value, dict) or not isinstance(value.get('interfaces', []), list):
            raise ValueError('Invalid radio state')
        rows.append(dict({k: value.get(k) if type(value.get(k)) is bool else None
                          for k in ('up', 'pending', 'disabled', 'retry_setup_failed')},
                         BSS_count=min(len(value.get('interfaces', [])), 64)))
    memory, counters = info.get('memory', {}), link.get('statistics', {})
    release = board.get('release', {})
    if not all(isinstance(v, dict) for v in (memory, counters, release)):
        raise ValueError('Invalid diagnostic fields')
    def token(value):
        return value if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9,._+~/\-]{1,128}', value) else None
    result = dict(AP=identity, observed_at=int(now), uptime=number(info.get('uptime')),
                  memory={k: number(memory.get(k)) for k in ('total', 'available')}, radios=rows,
                  uplink={k: number(counters.get(k)) for k in ('rx_errors', 'tx_errors', 'rx_dropped', 'tx_dropped')},
                  firmware={k: token(v) for k, v in dict(board=board.get('board_name'), kernel=board.get('kernel'),
                            release=release.get('version'), revision=release.get('revision')).items()},
                  boot_slot=slot.strip() if slot.strip() in ('1', '2') else None)
    build_report([[result]])  # Reject malformed uptime/time before persistence.
    return result


class History:
    def __init__(self, root, clock=time.time):
        self.root, self.clock = Path(root), clock
        for p in (self.root, *self.root.parents):
            if p.is_symlink(): raise ValueError('Diagnostic directory symlink refused')
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.root.stat().st_uid != os.geteuid(): raise ValueError('Diagnostic owner mismatch')
        self.root.chmod(0o700)
        self.path = self.root / 'history.json'

    @contextmanager
    def locked(self):
        fd = os.open(self.root / 'collect.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'r+') as handle:
            os.fchmod(handle.fileno(), 0o600)
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield

    def read(self):
        if self.path.is_symlink(): raise ValueError('Diagnostic file symlink refused')
        if not self.path.exists(): return []
        if self.path.stat().st_size > LIMIT: raise ValueError('Diagnostic history exceeds bound')
        batches = json.loads(self.path.read_text())
        build_report(batches, max_aps=HISTORY_APS)
        cutoff = self.clock() - RETENTION
        return [[r for r in batch if r['observed_at'] >= cutoff] for batch in batches if batch]

    def append(self, batch):
        # Caller holds collection lock across read, remote collection and write.
        batches = self.read()
        latest={r['AP']:r['observed_at'] for old in batches for r in old}
        batch=[r for r in batch if r['observed_at']>latest.get(r['AP'],-1)]
        if batch: batches.append(batch)
        batches = batches[-MAX_SAMPLES:]
        # Global history spans groups; each batch and group report stay bounded.
        build_report(batches, max_aps=HISTORY_APS)
        payload = json.dumps(batches, separators=(',', ':'), allow_nan=False).encode()
        while len(payload) > LIMIT and len(batches) > 1:
            batches.pop(0); payload = json.dumps(batches, separators=(',', ':'), allow_nan=False).encode()
        if len(payload) > LIMIT: raise ValueError('Diagnostic batch exceeds bound')
        import ap_logging
        ap_logging.atomic(self.path, payload)

    def report(self, identities, hours):
        if type(hours) is not int or not 1 <= hours <= 168:
            raise ValueError('Choose a time range between 1 and 168 hours')
        cutoff = self.clock() - hours * 3600
        batches = [[r for r in batch if r['AP'] in identities and r['observed_at'] >= cutoff]
                   for batch in self.read()]
        self.aliases = {}
        for batch in batches:
            for row in batch:
                if row['AP'] not in self.aliases: self.aliases[row['AP']] = 'ap-' + str(len(self.aliases) + 1)
        report = build_report(batches)
        report['collection'] = dict(mode='On demand; gaps are unobserved, not healthy.', hours=hours,
                                    retention_days=7, generated_at=int(self.clock()), expected_aps=len(identities),
                                    observed_aps=len(self.aliases),
                                    unsampled_aps=len(set(identities)-set(self.aliases)))
        import ap_logging
        report['log_events'] = log_summary(ap_logging.DATA/'logs.sqlite', batches, cutoff, self.clock())
        return report


def log_summary(path, batches, cutoff, now):
    """Aggregate receipt-time categories only, never read message/peer/name columns."""
    aliases = {}
    for batch in batches:
        for row in batch:
            if row['AP'] not in aliases: aliases[row['AP']] = 'ap-' + str(len(aliases) + 1)
    result = dict(status='unavailable', events=[], time_basis='Collector receipt time; not AP event time.', truncated=False)
    path = Path(path)
    if not aliases or not path.exists() or path.is_symlink(): return result
    deadline = time.monotonic() + 2
    try:
        with closing(sqlite3.connect('file:'+str(path)+'?mode=ro', uri=True, timeout=1)) as db:
            db.set_progress_handler(lambda: int(time.monotonic()>deadline), 1000)
            sql = 'SELECT router_uuid,CAST(received_at/60 AS INTEGER)*60,category,count(*) FROM ap_logs WHERE received_at>=? AND received_at<=? AND router_uuid IN ('+','.join('?' for _ in aliases)+') GROUP BY 1,2,3 ORDER BY 2 DESC,1,3 LIMIT 501'
            rows = db.execute(sql, (cutoff, now, *aliases)).fetchall()
        allowed = {'wifi_driver','memory','dfs','uplink','authentication','other'}
        result.update(status='ok', truncated=len(rows)>500,
                      events=[dict(ap=aliases[ap],minute=minute,category=category if category in allowed else 'other',count=count)
                              for ap,minute,category,count in reversed(rows[:500])])
    except sqlite3.Error: pass
    return result
