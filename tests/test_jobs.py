import pathlib
import base64
import json
import sys
import tempfile
import unittest
import uuid
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'src/opnsense/scripts/OPNsense/OpenWrtAdmin'))
from ap_jobs import JobStore


def uid():
    return str(uuid.uuid4())


class Jobs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = pathlib.Path(self.tmp.name) / 'jobs.sqlite'
        self.store = JobStore(self.path)
        self.aps = [uid(), uid()]
        self.request = uid()
        self.job = self.store.create(self.request, 'package_plan', self.aps, now=1)

    def tearDown(self):
        self.tmp.cleanup()

    def test_capacity_empty_and_unresolved(self):
        empty = JobStore(self.path.parent / 'empty.sqlite').capacity()
        self.assertEqual(empty['total'], 0)
        self.assertEqual(empty['new_jobs_remaining'], 1000)
        before = self.store.status(self.job)
        c = self.store.capacity()
        self.assertEqual((c['active'], c['unresolved'], c['terminal']), (1, 1, 0))
        self.assertEqual(self.store.status(self.job), before)

    def test_capacity_archive_does_not_free_total(self):
        self.store.TOTAL_LIMIT = 1
        self.store.cancel_queued(self.job)
        self.store.archive(self.job)
        c = self.store.capacity()
        self.assertEqual((c['active'], c['archived'], c['terminal']), (0, 1, 1))
        self.assertEqual(c['maintenance_candidates'], 0)  # Not a diagnostic job.
        self.assertEqual(c['blocked_by'], 'total')
        self.assertEqual(c['new_jobs_remaining'], 0)
        self.assertEqual(self.store.create(self.request, 'package_plan', self.aps), self.job)

    def test_capacity_active_limit_and_diagnostic_candidates(self):
        self.store.ACTIVE_LIMIT = 1
        self.assertEqual(self.store.capacity()['blocked_by'], 'active')
        self.store.cancel_queued(self.job)
        self.store.archive(self.job)
        job = self.store.create(uid(), 'diagnostic', self.aps)
        self.store.cancel_queued(job)
        self.assertEqual(self.store.capacity()['maintenance_candidates'], 0)
        self.store.archive(job)
        self.assertEqual(self.store.capacity()['maintenance_candidates'], 1)
        self.assertEqual(self.store.capacity()['new_jobs_remaining'], 1)

    def test_capacity_warning_threshold(self):
        self.store.ACTIVE_LIMIT = 2
        self.assertFalse(self.store.capacity()['near_limit'])
        self.store.create(uid(), 'diagnostic', self.aps)
        self.assertTrue(self.store.capacity()['near_limit'])

    def test_capacity_unknown_states_are_unresolved(self):
        with self.store.tx() as db:
            db.execute("UPDATE targets SET state='future_state' WHERE job=?", (self.job,))
        self.assertEqual(self.store.capacity()['unresolved'], 1)
        self.assertEqual(self.store.capacity()['terminal'], 0)

    def test_restart_and_idempotency(self):
        other = JobStore(self.path)
        self.assertEqual(other.create(self.request, 'package_plan', self.aps), self.job)
        self.assertEqual(len(other.status(self.job)), 2)
        with self.assertRaises(ValueError):
            other.create(self.request, 'diagnostic', self.aps)

    def test_canary(self):
        with self.assertRaises(ValueError):
            self.store.claim(self.job, self.aps[1], now=10)
        token = self.store.claim(self.job, self.aps[0], now=10)
        self.store.finish(self.job, self.aps[0], token, 'verified', now=11)
        self.store.claim(self.job, self.aps[1], now=12)

    def test_partial_failure(self):
        token = self.store.claim(self.job, self.aps[0], now=10)
        self.store.finish(self.job, self.aps[0], token, 'failed', now=11)
        with self.assertRaises(ValueError):
            self.store.claim(self.job, self.aps[1], now=12)

    def test_expiry_blocks_retry_and_late_result(self):
        token = self.store.claim(self.job, self.aps[0], timeout=2, now=10)
        with self.assertRaises(ValueError):
            self.store.finish(self.job, self.aps[0], token, 'verified', now=12)
        other = self.store.create(uid(), 'diagnostic', [self.aps[0]])
        with self.assertRaises(ValueError):
            self.store.claim(other, self.aps[0], now=13)
        self.assertEqual(self.store.status(self.job)[0]["state"], "interrupted")
        with self.assertRaises(ValueError):
            self.store.claim(self.job, self.aps[0], now=14)

    def test_duplicate_ap_claim(self):
        self.store.claim(self.job, self.aps[0], now=10)
        other = self.store.create(uid(), 'diagnostic', [self.aps[0]])
        with self.assertRaises(ValueError):
            self.store.claim(other, self.aps[0], now=11)

    def test_bad_inputs(self):
        for aps in ([], [self.aps[0]] * 2, ['bad']):
            with self.assertRaises(ValueError):
                self.store.create(uid(), 'diagnostic', aps)
        with self.assertRaises(ValueError):
            self.store.create(uid(), 'firmware_flash', self.aps)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_symlink_refused(self):
        link = pathlib.Path(self.tmp.name) / 'link'
        link.symlink_to(self.path)
        with self.assertRaises(ValueError):
            JobStore(link)

    def test_wrong_token(self):
        self.store.claim(self.job, self.aps[0], now=10)
        with self.assertRaises(ValueError):
            self.store.finish(self.job, self.aps[0], uid(), 'verified', now=11)

    def test_archive_retains_history_and_dedup_after_restart(self):
        self.store.cancel_queued(self.job)
        before = self.store.status(self.job)
        self.store.archive(self.job, now=20)
        self.store.archive(self.job, now=21)
        other = JobStore(self.path)
        self.assertEqual(other.recent(), [])
        self.assertEqual(other.recent(archived=True)[0]['id'], self.job)
        self.assertEqual(other.status(self.job), before)
        self.assertEqual(other.create(self.request, 'package_plan', self.aps), self.job)
        with self.assertRaises(ValueError):
            other.create(self.request, 'diagnostic', self.aps)

    def test_archive_refuses_queued_running_and_interrupted(self):
        for state in ('queued', 'running', 'interrupted', 'unknown'):
            with self.store.tx() as db:
                db.execute('UPDATE targets SET state=? WHERE job=?', (state, self.job))
            with self.assertRaises(ValueError):
                self.store.archive(self.job)
        with self.assertRaises(ValueError):
            self.store.archive(uid())
        self.assertEqual(self.store.recent(archived=True), [])

    def test_archive_capacity_active_and_retained_bounds(self):
        self.store.ACTIVE_LIMIT = 1
        self.store.TOTAL_LIMIT = 2
        with self.assertRaisesRegex(ValueError, 'Active journal'):
            self.store.create(uid(), 'diagnostic', self.aps)
        self.store.cancel_queued(self.job)
        self.store.archive(self.job)
        second = self.store.create(uid(), 'diagnostic', self.aps)
        self.store.cancel_queued(second)
        self.store.archive(second)
        with self.assertRaisesRegex(ValueError, 'Retained journal'):
            self.store.create(uid(), 'diagnostic', self.aps)
        self.assertEqual(self.store.create(self.request, 'package_plan', self.aps), self.job)

    def test_archive_terminal_outcomes_kept(self):
        for state in ('verified', 'failed', 'rolled_back', 'abandoned', 'cancelled'):
            job = self.store.create(uid(), 'diagnostic', [uid()])
            with self.store.tx() as db:
                db.execute('UPDATE targets SET state=? WHERE job=?', (state, job))
            self.store.archive(job)
            self.assertEqual(self.store.status(job)[0]['state'], state)

    def test_pages_reach_old_archives_with_stable_append_snapshot(self):
        expected = []
        for i in range(45):
            job = self.store.create(uid(), 'diagnostic', [uid()], now=100 - i)
            self.store.cancel_queued(job)
            self.store.archive(job, now=200)
            expected.insert(0, job)
        page = self.store.page(archived=True, terminal='terminal', limit=7)
        first = page
        found = [j['id'] for j in page['jobs']]
        other = JobStore(self.path)
        new = other.create(uid(), 'diagnostic', [uid()], now=0)
        other.cancel_queued(new)
        other.archive(new)
        while page['next_cursor']:
            page = self.store.page(True, 'terminal', 7, page['next_cursor'])
            found.extend(j['id'] for j in page['jobs'])
        self.assertEqual(found, expected)
        self.assertEqual(self.store.page(True, 'terminal', 7, first['cursor'])['jobs'],
                         first['jobs'])
        self.assertEqual(self.store.page(True)['jobs'][0]['id'], new)
        self.assertEqual(self.store.page(terminal='unresolved')['jobs'][0]['id'], self.job)
        self.assertEqual(self.store.page(terminal='terminal')['jobs'], [])
        active = [self.job]
        for i in range(25):
            active.insert(0, self.store.create(uid(), 'diagnostic', [uid()], now=1))
        page = self.store.page(limit=20, terminal='unresolved')
        found = [j['id'] for j in page['jobs']]
        other.create(uid(), 'diagnostic', [uid()], now=99999)
        page = self.store.page(limit=20, terminal='unresolved', cursor=page['next_cursor'])
        found.extend(j['id'] for j in page['jobs'])
        self.assertEqual(found, active)
        self.assertIsNone(page['next_cursor'])

    def test_paging_strict_inputs_and_cursor_filter_binding(self):
        for kwargs in ({'limit': 0}, {'limit': 101}, {'limit': True}, {'limit': '20'},
                       {'archived': 1}, {'terminal': 'failed'}, {'terminal': []},
                       {'cursor': ''}, {'cursor': '!'}, {'cursor': 'x' * 257},
                       {'cursor': 1}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.store.page(**kwargs)
        cursor = self.store.page()['cursor']
        for kwargs in ({'archived': True}, {'terminal': 'terminal'}):
            with self.assertRaisesRegex(ValueError, 'cursor'):
                self.store.page(cursor=cursor, **kwargs)
        for payload in ([1, False, 'all', 999999, 1], [1, False, 'all', 1, 0],
                        [1, False, 'all', 1, True], {}, None):
            cursor = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()
            with self.assertRaisesRegex(ValueError, 'cursor'):
                self.store.page(cursor=cursor)
        self.assertEqual(self.store.page(limit=100)['limit'], 100)
