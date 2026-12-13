"""Read-only fleet diagnostic dispatcher. Never executes package/config changes."""
from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import subprocess

from ap_jobs import JobStore, ident
from ap_operation import ap_lease


class FleetJobs:
    def __init__(self, manager):
        self.manager = manager
        self.store = JobStore(manager.store.root / 'fleet-jobs' / 'journal.sqlite')

    def listing(self, archived=False, terminal='all', limit=20, cursor=None, export=False):
        if type(export) is not bool:
            raise ValueError('Expected export boolean')
        # Validate the complete request before recovery changes the journal.
        self.store.page(archived, terminal, limit, cursor)
        self.store.recover_expired(self.manager.clock())
        page = self.store.page(archived, terminal, limit, cursor)
        if not export:
            page['capacity'] = self.store.capacity()
        if export:
            def timestamp(value):
                return value if type(value) is int and 0 <= value <= 253402300799 else None
            states = set(self.store.TERMINAL) | {'queued', 'running', 'interrupted'}
            evidence = []
            for i, job in enumerate(page.pop('jobs')):
                evidence.append(dict(
                    collection='collection-' + str(i + 1),
                    kind=job['kind'] if job['kind'] in ('diagnostic', 'package_plan') else 'unknown',
                    created=timestamp(job['created']), archived=timestamp(job['archived']),
                    resolution=None if job['resolved'] is None else dict(
                        resolved=timestamp(job['resolved']),
                        reason='read_only_collection_abandoned' if
                        job['reason'] == 'read_only_collection_abandoned' else 'unknown'),
                    targets=[dict(ap='ap-' + str(t['ordinal'] + 1),
                                  state=t['state'] if t['state'] in states else 'unknown',
                                  deadline=timestamp(t['deadline'])) for t in job['targets']]))
            report = dict(schema=1, collections=evidence)
            if len(json.dumps(report).encode()) > 1048576:
                raise ValueError('Fleet export exceeds 1 MiB; request a smaller page')
            page['report'] = report
        return dict(status='ok', **page)

    def start(self, group_id, request_id):
        group = self.manager.store.get(ident(group_id), 'group')
        members = [m['router_uuid'] for m in group['members']]
        inventory = {r['router_uuid'] for r in self.manager.remote.inventory()}
        if not members or not set(members) <= inventory:
            raise ValueError('Select a group with inventory members')
        job = self.store.create(request_id, 'diagnostic', members, now=self.manager.clock())
        self.launch(job)
        return dict(status='ok', job_id=job)

    def launch(self, job):
        # A validated ID is the only CLI argument. No request data in shell code.
        if self.store.kind(job) != 'diagnostic':
            raise ValueError('Only diagnostic jobs can execute')
        script = Path(__file__).with_name('ap_policy.py')
        subprocess.run(['/usr/sbin/daemon', '-f', '/usr/local/bin/python3', str(script),
                        'fleet-worker', ident(job)], check=True, timeout=10)

    def resume(self, job):
        rows = self.store.status(ident(job))
        if not rows:
            raise ValueError('Unknown fleet job')
        self.launch(job)
        return dict(status='ok', job_id=job)

    def close_interrupted(self, job):
        """Explicit acknowledgement only, not mutation recovery or health verification."""
        job = ident(job)
        if self.store.kind(job) != 'diagnostic':
            raise ValueError('Only diagnostic collections can be closed')
        fd = os.open(self.store.path.parent / (job + '.lock'),
                     os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            # A deadline alone is not evidence the old worker stopped.
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with ExitStack() as leases:
                from ap_policy import DATA
                for row in self.store.status(job):
                    leases.enter_context(ap_lease(row['ap'], root=self.manager.store.root/'ap-locks'
                                                  if self.manager.store.root != DATA else None))
                self.store.recover_expired(self.manager.clock())
                self.store.abandon_diagnostic(job, now=self.manager.clock())
        finally:
            os.close(fd)
        return self.listing()

    def worker(self, job):
        from ap_diagnostic_store import History, SCRIPT, parse_observation
        job = ident(job)
        if self.store.kind(job) != 'diagnostic':
            raise ValueError('Only diagnostic jobs can execute')
        # Duplicate browser requests/workers never claim multiple targets in parallel.
        path = self.store.path.parent / (job + '.lock')
        fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        deployment_fd = os.open(self.manager.store.root/'apply.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                # Deployment/config applies take an exclusive lock on this file.
                fcntl.flock(deployment_fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return
            self.store.recover_expired(self.manager.clock())
            for row in self.store.status(job):
                if row['state'] == 'verified':
                    continue
                if row['state'] != 'queued':
                    return
                try:
                    token = self.store.claim(job, row['ap'], timeout=90, now=self.manager.clock())
                except ValueError:
                    return  # Busy/uncertain AP, keep queued; operator can resume later.
                outcome = 'failed'
                try:
                    mid = row['ap']
                    inventory = {r['router_uuid'] for r in self.manager.remote.inventory()}
                    if mid not in inventory:
                        raise ValueError('AP removed from inventory')
                    from ap_policy import DATA
                    with ap_lease(mid, root=self.manager.store.root/'ap-locks'
                                  if self.manager.store.root != DATA else None):
                        observation = parse_observation(self.manager.remote.ssh(mid, SCRIPT),
                                                        mid, self.manager.clock())
                        history = History(self.manager.store.root/'diagnostics', clock=self.manager.clock)
                        with history.locked():
                            history.append([observation])
                    outcome = 'verified'  # Valid observation persisted, NOT AP health success.
                except Exception:
                    pass  # Never persist arbitrary SSH output, exception text or credentials.
                try:
                    self.store.finish(job, row['ap'], token, outcome, now=self.manager.clock())
                except ValueError:
                    self.store.recover_expired(self.manager.clock())
                    return
                if outcome != 'verified':
                    return
        finally:
            os.close(deployment_fd)
            os.close(fd)
