import json
import unittest
import uuid
from unittest.mock import patch
import test_policy_engine as engine
import test_diagnostics
from ap_fleet_jobs import FleetJobs


class FleetTests(unittest.TestCase):
    def setUp(self):
        engine.EngineTests.setUp(self)
        self.group = self.manager.save_group(dict(name='Fleet',profiles=[],members=[dict(router_uuid=engine.AP),dict(router_uuid=engine.OTHER)]))['group']
        self.calls=[]
        def ssh(mid, script):
            self.calls.append(mid)
            return test_diagnostics.DiagnosticHistoryTests().raw()
        self.remote.ssh=ssh
        self.fleet=FleetJobs(self.manager)

    def start(self):
        with patch.object(FleetJobs,'launch'):
            return self.manager.dispatch('fleet_start',dict(group_id=self.group['id'],request_id=str(uuid.uuid4())))['job_id']

    def test_capacity_is_global_but_not_in_evidence_export(self):
        self.start()
        result = self.fleet.listing(archived=True)
        self.assertEqual(result['jobs'], [])
        self.assertEqual(result['capacity']['active'], 1)
        exported = self.fleet.listing(export=True)
        self.assertNotIn('capacity', exported)
        self.assertNotIn('capacity', exported['report'])

    def test_background_launch_uses_only_validated_id(self):
        job=self.start()
        with patch('ap_fleet_jobs.subprocess.run') as run:
            self.fleet.resume(job)
        args=run.call_args.args[0]
        self.assertEqual(args[-2:],['fleet-worker',job])
        self.assertEqual(args[0],'/usr/sbin/daemon')

    def test_worker_and_reload(self):
        job=self.start();self.fleet.worker(job)
        self.assertEqual(self.calls,[engine.AP,engine.OTHER])
        result=FleetJobs(self.manager).listing()
        self.assertEqual([r['state'] for r in result['jobs'][0]['targets']],['verified','verified'])
        self.assertNotIn('never-export',json.dumps(result))
        self.assertEqual(len(self.manager.diagnostics(self.group['id'])['report']['timeline']),2)
        self.fleet.worker(job);self.assertEqual(len(self.calls),2)
        self.assertEqual(self.remote.calls,[])  # No prepare/apply/rollback commands.

    def test_failure_stops_canary_and_omits_exception(self):
        job=self.start()
        self.remote.ssh=lambda *args: (_ for _ in ()).throw(RuntimeError('never-export-key'))
        self.fleet.worker(job)
        self.assertEqual([r['state'] for r in self.fleet.store.status(job)],['failed','queued'])
        self.assertNotIn('never-export',json.dumps(self.fleet.listing()))
        self.remote.ssh=lambda *args:self.fail('Failed canary must not replay')
        self.fleet.worker(job)

    def test_cancel_never_claims_running_stopped(self):
        job=self.start();token=self.fleet.store.claim(job,engine.AP,now=self.clock())
        result=self.manager.dispatch('fleet_cancel',dict(job_id=job))
        self.assertEqual([r['state'] for r in result['jobs'][0]['targets']],['running','cancelled'])
        self.fleet.store.finish(job,engine.AP,token,'verified',now=self.clock())
        self.fleet.worker(job);self.assertEqual(self.calls,[])

    def test_crash_expiry_no_retry(self):
        job=self.start();self.fleet.store.claim(job,engine.AP,timeout=1,now=self.clock())
        self.clock.now+=2
        rows=FleetJobs(self.manager).listing()['jobs'][0]['targets']
        self.assertEqual(rows[0]['state'],'interrupted')
        self.fleet.worker(job);self.assertEqual(self.calls,[])

    def test_other_kind_cannot_dispatch(self):
        job=self.fleet.store.create(str(uuid.uuid4()),'package_plan',[engine.AP])
        with self.assertRaises(ValueError):self.fleet.worker(job)
        with patch('ap_fleet_jobs.subprocess.run') as run:
            with self.assertRaises(ValueError):self.fleet.launch(job)
            run.assert_not_called()

    def test_duplicate_request_uses_existing_job(self):
        request=str(uuid.uuid4())
        with patch.object(FleetJobs,'launch'):
            a=self.fleet.start(self.group['id'],request)
            b=self.fleet.start(self.group['id'],request)
        self.assertEqual(a,b)
        self.assertEqual(len(self.fleet.listing()['jobs']),1)

    def test_removed_inventory_target_fails_without_ssh(self):
        job=self.start();self.remote.snapshots.clear();self.fleet.worker(job)
        self.assertEqual(self.calls,[])
        self.assertEqual(self.fleet.store.status(job)[0]['state'],'failed')

    def test_deployment_lock_keeps_target_queued(self):
        import fcntl
        job=self.start()
        with (self.store.root/'apply.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.fleet.worker(job)
        self.assertEqual(self.calls,[])
        self.assertEqual(self.fleet.store.status(job)[0]['state'],'queued')

    def interrupted(self):
        job=self.start()
        self.fleet.store.claim(job,engine.AP,timeout=1,now=self.clock())
        self.clock.now+=2
        self.fleet.listing()
        return job

    def test_close_interrupted_retains_failure_and_allows_fresh_job(self):
        job=self.interrupted()
        self.manager.dispatch('fleet_close_interrupted',dict(job_id=job))
        self.assertEqual([r['state'] for r in self.fleet.store.status(job)],['abandoned','cancelled'])
        self.fleet.close_interrupted(job)  # Idempotent.
        self.fleet.worker(job);self.assertEqual(self.calls,[])
        other=self.start();self.fleet.worker(other)
        self.assertEqual(self.calls,[engine.AP,engine.OTHER])
        with self.fleet.store.tx() as db:
            row=db.execute('SELECT reason FROM resolutions WHERE job=?',(job,)).fetchone()
            self.assertEqual(row[0],'read_only_collection_abandoned')

    def test_close_refuses_live_worker_even_after_expiry(self):
        import fcntl
        job=self.interrupted()
        with (self.fleet.store.path.parent/(job+'.lock')).open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):self.fleet.close_interrupted(job)
        self.assertEqual(self.fleet.store.status(job)[0]['state'],'interrupted')

    def test_close_refuses_active_ap_lease(self):
        from ap_operation import ap_lease
        job=self.interrupted()
        with ap_lease(engine.AP,root=self.store.root/'ap-locks'):
            with self.assertRaises(ValueError):self.fleet.close_interrupted(job)
        self.assertEqual(self.fleet.store.status(job)[0]['state'],'interrupted')

    def test_close_refuses_running_queued_and_other_kinds(self):
        job=self.start()
        with self.assertRaises(ValueError):self.fleet.close_interrupted(job)
        self.fleet.store.claim(job,engine.AP,now=self.clock())
        with self.assertRaises(ValueError):self.fleet.close_interrupted(job)
        other=self.fleet.store.create(str(uuid.uuid4()),'package_plan',[engine.OTHER])
        with self.assertRaises(ValueError):self.fleet.close_interrupted(other)

    def test_existing_journal_upgrade_preserves_idempotency_and_outcomes(self):
        from ap_jobs import JobStore
        job=self.interrupted()
        with self.fleet.store.tx() as db:
            db.execute('DROP TABLE resolutions')  # Prior deployed schema.
        reopened=JobStore(self.fleet.store.path)
        self.assertEqual(reopened.status(job)[0]['state'],'interrupted')
        self.fleet.close_interrupted(job)
        reopened=JobStore(self.fleet.store.path)
        self.assertEqual(reopened.status(job)[0]['state'],'abandoned')
        self.assertEqual(reopened.kind(job),'diagnostic')

    def test_archive_action_and_history_view(self):
        job=self.start()
        with self.assertRaises(ValueError):
            self.manager.dispatch('fleet_archive',dict(job_id=job))
        self.fleet.worker(job)
        self.assertEqual(self.manager.dispatch('fleet_archive',dict(job_id=job))['jobs'],[])
        result=self.manager.dispatch('fleet_list',dict(archived=True))
        self.assertEqual(result['jobs'][0]['id'],job)
        self.assertEqual([t['state'] for t in result['jobs'][0]['targets']],['verified','verified'])
        with self.assertRaises(ValueError):
            self.manager.dispatch('fleet_list',dict(archived='false'))
        self.assertEqual(self.calls,[engine.AP,engine.OTHER])

    def test_export_is_bounded_redacted_evidence_not_private_listing(self):
        job = self.interrupted()
        self.fleet.close_interrupted(job)
        self.fleet.store.archive(job, now=self.clock())
        query = dict(archived=True, terminal='terminal', limit=1)
        page = self.manager.dispatch('fleet_list', query)
        query.update(cursor=page['cursor'], export=True)
        result = self.manager.dispatch('fleet_list', query)
        self.assertNotIn('jobs', result)
        report = result['report']
        text = json.dumps(report)
        for private in (engine.AP, engine.OTHER, job, self.group['id'], 'Fleet',
                        'address', 'request', 'token', 'command', 'never-export'):
            self.assertNotIn(private, text)
        collection = report['collections'][0]
        self.assertEqual([t['ap'] for t in collection['targets']], ['ap-1', 'ap-2'])
        self.assertEqual([t['state'] for t in collection['targets']], ['abandoned', 'cancelled'])
        self.assertEqual(collection['resolution'],
                         dict(resolved=self.clock(), reason='read_only_collection_abandoned'))
        self.assertEqual(collection['archived'], self.clock())
        self.assertEqual(collection['targets'][0]['deadline'], self.clock() - 1)
        self.assertLessEqual(len(text.encode()), 1048576)
        self.assertEqual(self.fleet.store.status(job)[0]['state'], 'abandoned')
        self.assertEqual(self.calls, [])

    def test_export_maximum_page_and_unknown_metadata_fail_safe(self):
        for i in range(101):
            self.fleet.store.create(str(uuid.uuid4()), 'diagnostic',
                                    [str(uuid.uuid4()) for _ in range(64)], now=i)
        with self.fleet.store.tx() as db:
            db.execute("UPDATE jobs SET kind='private-kind',created='private-label'")
            db.execute("UPDATE targets SET state='private-output',deadline='192.0.2.1'")
        result = self.fleet.listing(limit=100, export=True)
        self.assertEqual(len(result['report']['collections']), 100)
        self.assertTrue(result['next_cursor'])
        text = json.dumps(result['report'])
        self.assertLessEqual(len(text.encode()), 1048576)
        for value in ('private-kind', 'private-label', 'private-output', '192.0.2.1'):
            self.assertNotIn(value, text)
        self.assertEqual(result['report']['collections'][0]['kind'], 'unknown')
        self.assertEqual(result['report']['collections'][0]['targets'][0]['state'], 'unknown')

    def test_listing_dispatch_rejects_unknown_or_invalid_fields(self):
        for data in ({'unknown': True}, {'export': 'true'}, {'limit': 101},
                     {'cursor': 'invalid'}, {'terminal': 'verified'}, {'archived': None}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.manager.dispatch('fleet_list', data)

    def test_export_and_close_do_not_free_capacity_or_break_dedup(self):
        job = self.interrupted()
        with self.fleet.store.tx() as db:
            request = db.execute('SELECT request FROM jobs WHERE id=?', (job,)).fetchone()[0]
        self.fleet.store.ACTIVE_LIMIT = 1
        self.fleet.store.TOTAL_LIMIT = 1
        self.fleet.close_interrupted(job)
        self.fleet.listing(export=True)
        self.fleet.store.archive(job)
        self.fleet.listing(archived=True, export=True)
        with self.assertRaisesRegex(ValueError, 'Retained journal'):
            self.fleet.store.create(str(uuid.uuid4()), 'diagnostic', [engine.AP])
        self.assertEqual(self.fleet.store.create(request, 'diagnostic', [engine.AP, engine.OTHER]), job)
