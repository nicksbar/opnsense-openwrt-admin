"""Offline fleet journal substrate. No dispatcher, SSH or mutation executor.

A timed-out operation is uncertain, never automatically retried. Dispatchers must
also hold ap_operation.ap_lease for the full operation and verify actual state.
Only identifiers and fixed outcome codes belong here, never command output.
"""
from contextlib import contextmanager
import base64
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid


def ident(value):
    return str(uuid.UUID(value))


class JobStore:
    ACTIVE_LIMIT = 1000
    TOTAL_LIMIT = 10000
    PAGE_LIMIT = 100
    TERMINAL = ('verified', 'failed', 'rolled_back', 'cancelled', 'abandoned')

    def __init__(self, path):
        self.path = Path(path)
        for p in (self.path, *self.path.parents):
            if p.is_symlink():
                raise ValueError('Symlink journal refused')
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        if self.path.parent.stat().st_uid != os.geteuid():
            raise ValueError('Journal owner mismatch')
        if self.path.parent.stat().st_mode & 0o077:
            raise ValueError('Journal directory must be private')
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            if os.fstat(fd).st_uid != os.geteuid() or os.fstat(fd).st_mode & 0o077:
                raise ValueError('Journal must be private and owned by service')
        finally:
            os.close(fd)
        with self.tx() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, request TEXT UNIQUE NOT NULL,
                    kind TEXT NOT NULL, created INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS targets (
                    job TEXT NOT NULL, ap TEXT NOT NULL, ordinal INTEGER NOT NULL,
                    state TEXT NOT NULL, token TEXT, deadline INTEGER,
                    PRIMARY KEY(job,ap), FOREIGN KEY(job) REFERENCES jobs(id));
                CREATE TABLE IF NOT EXISTS resolutions (
                    job TEXT PRIMARY KEY REFERENCES jobs(id),
                    resolved INTEGER NOT NULL, reason TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS archives (
                    job TEXT PRIMARY KEY REFERENCES jobs(id), archived INTEGER NOT NULL);
                CREATE UNIQUE INDEX IF NOT EXISTS active_ap ON targets(ap)
                    WHERE state='running';
            ''')

    @contextmanager
    def tx(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('PRAGMA synchronous=FULL')
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def create(self, request, kind, aps, now=None):
        request = ident(request)
        if kind not in ('package_plan', 'diagnostic'):
            raise ValueError('Execution kind not enabled')
        aps = [ident(ap) for ap in aps]
        if not 1 <= len(aps) <= 64 or len(set(aps)) != len(aps):
            raise ValueError('Expected 1..64 distinct APs')
        with self.tx() as db:
            old = db.execute('SELECT * FROM jobs WHERE request=?', (request,)).fetchone()
            if old:
                prior = [r[0] for r in db.execute(
                    'SELECT ap FROM targets WHERE job=? ORDER BY ordinal', (old['id'],))]
                if old['kind'] != kind or prior != aps:
                    raise ValueError('Request ID reused with different intent')
                return old['id']
            if db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0] >= self.TOTAL_LIMIT:
                raise ValueError('Retained journal capacity reached; export and maintenance required')
            if db.execute('SELECT COUNT(*) FROM jobs WHERE id NOT IN (SELECT job FROM archives)').fetchone()[0] >= self.ACTIVE_LIMIT:
                raise ValueError('Active journal capacity reached; archive finished jobs explicitly')
            job = str(uuid.uuid4())
            db.execute('INSERT INTO jobs VALUES(?,?,?,?)',
                       (job, request, kind, int(time.time() if now is None else now)))
            db.executemany('INSERT INTO targets VALUES(?,?,?,?,NULL,NULL)',
                           [(job, ap, i, 'queued') for i, ap in enumerate(aps)])
            return job

    def recover_expired(self, now=None):
        """Persist uncertain outcomes; never requeue an expired operation."""
        now = int(time.time() if now is None else now)
        with self.tx() as db:
            return db.execute("UPDATE targets SET state='interrupted', token=NULL WHERE state='running' AND deadline<=?", (now,)).rowcount

    def claim(self, job, ap, timeout=120, now=None):
        job, ap = ident(job), ident(ap)
        if type(timeout) is not int or not 1 <= timeout <= 900:
            raise ValueError('Timeout out of bounds')
        now = int(time.time() if now is None else now)
        self.recover_expired(now)
        with self.tx() as db:
            row = db.execute('SELECT * FROM targets WHERE job=? AND ap=?', (job, ap)).fetchone()
            if not row or row['state'] != 'queued':
                raise ValueError('Target is not queued')
            if db.execute("SELECT 1 FROM targets WHERE job=? AND ordinal<? AND state!='verified'",
                          (job, row['ordinal'])).fetchone():
                raise ValueError('Previous AP has not passed verification')
            # Interrupted operations may still be running remotely. Do not overlap.
            if db.execute("SELECT 1 FROM targets WHERE ap=? AND state IN ('running','interrupted')", (ap,)).fetchone():
                raise ValueError('AP has unresolved work')
            token = str(uuid.uuid4())
            db.execute("UPDATE targets SET state='running',token=?,deadline=? WHERE job=? AND ap=?",
                       (token, now + timeout, job, ap))
            return token

    def finish(self, job, ap, token, outcome, now=None):
        if outcome not in ('verified', 'failed', 'rolled_back'):
            raise ValueError('Unknown outcome')
        now = int(time.time() if now is None else now)
        with self.tx() as db:
            changed = db.execute('''UPDATE targets SET state=?,token=NULL
                WHERE job=? AND ap=? AND state='running' AND token=? AND deadline>?''',
                (outcome, ident(job), ident(ap), ident(token), now)).rowcount
            if changed != 1:
                raise ValueError('Stale or expired completion')

    def status(self, job):
        with self.tx() as db:
            return [dict(row) for row in db.execute(
                'SELECT ap,ordinal,state,deadline FROM targets WHERE job=? ORDER BY ordinal', (ident(job),))]

    def recent(self, archived=False):
        return [{key: job[key] for key in ('id', 'kind', 'created')}
                for job in self.page(archived=archived)['jobs']]

    def page(self, archived=False, terminal='all', limit=20, cursor=None):
        if type(archived) is not bool:
            raise ValueError('Expected archived boolean')
        if type(terminal) is not str or terminal not in ('all', 'terminal', 'unresolved'):
            raise ValueError('Expected terminal filter: all, terminal or unresolved')
        if type(limit) is not int or not 1 <= limit <= self.PAGE_LIMIT:
            raise ValueError('Expected limit 1..100')
        if cursor is not None and (type(cursor) is not str or not 1 <= len(cursor) <= 256):
            raise ValueError('Invalid fleet cursor')
        with self.tx() as db:
            maximum = db.execute('SELECT COALESCE(MAX(rowid),0) FROM jobs').fetchone()[0]
            ceiling, before = maximum, maximum + 1
            if cursor is not None:
                try:
                    value = json.loads(base64.b64decode(cursor, altchars=b'-_', validate=True))
                    if (type(value) is not list or len(value) != 5
                            or type(value[0]) is not int or value[0] != 1
                            or type(value[1]) is not bool or value[1] != archived
                            or value[2] != terminal
                            or type(value[3]) is not int or type(value[4]) is not int
                            or not 0 <= value[3] <= maximum
                            or not 1 <= value[4] <= value[3] + 1):
                        raise ValueError()
                    ceiling, before = value[3:]
                except (ValueError, TypeError, UnicodeError):
                    raise ValueError('Invalid fleet cursor') from None
            clause = ''
            if terminal != 'all':
                clause = '''AND (EXISTS (SELECT 1 FROM targets WHERE job=j.id)
                    AND NOT EXISTS (SELECT 1 FROM targets WHERE job=j.id AND
                    state NOT IN ('verified','failed','rolled_back','cancelled','abandoned'))) = ?'''
            params = [ceiling, before, int(archived)]
            if clause:
                params.append(int(terminal == 'terminal'))
            rows = list(db.execute('''SELECT j.rowid AS sequence,j.id,j.kind,j.created,
                a.archived,r.resolved,r.reason FROM jobs j
                LEFT JOIN archives a ON a.job=j.id LEFT JOIN resolutions r ON r.job=j.id
                WHERE j.rowid<=? AND j.rowid<? AND (a.job IS NOT NULL)=? ''' + clause +
                ' ORDER BY j.rowid DESC LIMIT ?', (*params, limit + 1)))
            more = len(rows) > limit
            rows = rows[:limit]
            jobs = []
            for row in rows:
                job = dict(row)
                del job['sequence']
                job['targets'] = [dict(t) for t in db.execute(
                    'SELECT ap,ordinal,state,deadline FROM targets WHERE job=? ORDER BY ordinal',
                    (job['id'],))]
                jobs.append(job)
            next_cursor = None
            if more:
                next_cursor = base64.urlsafe_b64encode(json.dumps(
                    [1, archived, terminal, ceiling, rows[-1]['sequence']],
                    separators=(',', ':')).encode()).decode()
            current_cursor = base64.urlsafe_b64encode(json.dumps(
                [1, archived, terminal, ceiling, before], separators=(',', ':')).encode()).decode()
            return dict(jobs=jobs, cursor=current_cursor, next_cursor=next_cursor, limit=limit,
                        archived=archived, terminal=terminal)

    def capacity(self):
        """Read-only maintenance preflight; never expire, archive or delete work.

        Counts are journal-wide, not filtered by the visible history page.
        Eligibility is informational, not authorization to discard evidence.
        """
        with self.tx() as db:
            row = db.execute("""SELECT COUNT(*) AS total,
                COALESCE(SUM(a.job IS NOT NULL),0) AS archived,
                COALESCE(SUM(EXISTS(SELECT 1 FROM targets WHERE job=j.id)
                    AND NOT EXISTS(SELECT 1 FROM targets WHERE job=j.id AND
                    state NOT IN ('verified','failed','rolled_back','cancelled','abandoned'))),0) AS terminal,
                COALESCE(SUM(a.job IS NOT NULL AND j.kind='diagnostic'
                    AND EXISTS(SELECT 1 FROM targets WHERE job=j.id)
                    AND NOT EXISTS(SELECT 1 FROM targets WHERE job=j.id AND
                    state NOT IN ('verified','failed','rolled_back','cancelled','abandoned'))),0) AS maintenance_candidates
                FROM jobs j LEFT JOIN archives a ON a.job=j.id""").fetchone()
            result = dict(row)
            result['active'] = result['total'] - result['archived']
            result['unresolved'] = result['total'] - result['terminal']
            result['active_limit'] = self.ACTIVE_LIMIT
            result['total_limit'] = self.TOTAL_LIMIT
            result['new_jobs_remaining'] = max(0, min(
                self.ACTIVE_LIMIT - result['active'], self.TOTAL_LIMIT - result['total']))
            result['blocked_by'] = ('total' if result['total'] >= self.TOTAL_LIMIT else
                                    'active' if result['active'] >= self.ACTIVE_LIMIT else None)
            result['near_limit'] = (result['active'] * 10 >= self.ACTIVE_LIMIT * 9 or
                                    result['total'] * 10 >= self.TOTAL_LIMIT * 9)
            return result

    def cancel_queued(self, job):
        # Running work is not cancelled or reported as stopped.
        with self.tx() as db:
            return db.execute("UPDATE targets SET state='cancelled' WHERE job=? AND state='queued'",
                              (ident(job),)).rowcount

    def kind(self, job):
        with self.tx() as db:
            row = db.execute('SELECT kind FROM jobs WHERE id=?', (ident(job),)).fetchone()
            if not row:
                raise ValueError('Unknown fleet job')
            return row[0]

    def abandon_diagnostic(self, job, now=None):
        """Close uncertain read-only work, never attest success or replay it.

        Caller must hold the worker lock and all affected AP leases.
        Mutation kinds must never use this resolution path.
        """
        job = ident(job)
        with self.tx() as db:
            row = db.execute('SELECT kind FROM jobs WHERE id=?', (job,)).fetchone()
            if not row or row['kind'] != 'diagnostic':
                raise ValueError('Only diagnostic collections can be closed')
            if db.execute('SELECT 1 FROM resolutions WHERE job=?', (job,)).fetchone():
                return  # Idempotent, including after an uncertain HTTP response.
            states = [r[0] for r in db.execute('SELECT state FROM targets WHERE job=?', (job,))]
            if 'running' in states or 'interrupted' not in states:
                raise ValueError('Expected interrupted collection with no running targets')
            db.execute("UPDATE targets SET state='abandoned' WHERE job=? AND state='interrupted'", (job,))
            db.execute("UPDATE targets SET state='cancelled' WHERE job=? AND state='queued'", (job,))
            db.execute('INSERT INTO resolutions VALUES(?,?,?)',
                       (job, int(time.time() if now is None else now), 'read_only_collection_abandoned'))

    def archive(self, job, now=None):
        """Hide terminal history, retaining evidence and request deduplication."""
        job = ident(job)
        with self.tx() as db:
            if not db.execute('SELECT 1 FROM jobs WHERE id=?', (job,)).fetchone():
                raise ValueError('Unknown fleet job')
            states = [r[0] for r in db.execute('SELECT state FROM targets WHERE job=?', (job,))]
            if not states or not set(states) <= set(self.TERMINAL):
                raise ValueError('Unresolved work cannot be archived')
            db.execute('INSERT OR IGNORE INTO archives VALUES(?,?)',
                       (job, int(time.time() if now is None else now)))
