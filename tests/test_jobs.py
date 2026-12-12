import pathlib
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
