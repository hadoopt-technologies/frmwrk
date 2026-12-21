import tempfile
from unittest.mock import patch

from app.addons.base.models import ir_cron
from app.tests.common import BaseCase, TransactionCase, tagged
from app.tools import config


@tagged('-at_install', 'post_install')
class TestSlowJobs(BaseCase):
    """Slow jobs of some databases never take every cron worker of the server."""

    def setUp(self):
        super().setUp()
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.patch(config, 'options', config.options.new_child(
            {'data_dir': self.dir.name, 'max_cron_threads': 3}) if hasattr(config.options, 'new_child')
            else dict(config.options, data_dir=self.dir.name, max_cron_threads=3))

    def test_quick_jobs_always_run(self):
        with ir_cron._slow_job_slot('db1', 1) as one, ir_cron._slow_job_slot('db2', 1) as two:
            self.assertTrue(one and two)

    def test_one_slow_job_at_a_time_of_three_workers(self):
        for db in ('db1', 'db2'):
            ir_cron._remember_slow_job(db, 7, 60)
        with ir_cron._slow_job_slot('db1', 7) as first:
            self.assertEqual(first, 2)
            with ir_cron._slow_job_slot('db2', 7) as second:
                self.assertFalse(second)
            with ir_cron._slow_job_slot('db2', 8) as quick:
                self.assertEqual(quick, 1)
        with ir_cron._slow_job_slot('db2', 7) as second:
            self.assertTrue(second)

    def test_quick_again(self):
        ir_cron._remember_slow_job('db1', 7, 60)
        ir_cron._remember_slow_job('db2', 7, 60)
        ir_cron._remember_slow_job('db2', 7, 1)
        with ir_cron._slow_job_slot('db1', 7), ir_cron._slow_job_slot('db2', 7) as free:
            self.assertTrue(free)

    def test_single_worker_runs_everything(self):
        config.options['max_cron_threads'] = 1
        ir_cron._remember_slow_job('db1', 7, 60)
        with ir_cron._slow_job_slot('db1', 7) as free:
            self.assertTrue(free)


@tagged('-at_install', 'post_install')
class TestJobTurn(TransactionCase):
    """A job with records left gives its worker back after JOB_TURN seconds."""

    def _turns(self, seconds, in_slot=False):
        cron = self.env['ir.cron'].create({
            'name': 'Long job', 'model_id': self.env['ir.model']._get_id('res.partner'), 'state': 'code', 'code': '',
            'interval_number': 1, 'interval_type': 'days'})
        self.env.flush_all()
        job = {'id': cron.id, 'user_id': self.env.uid, 'lastcall': False, 'cron_name': cron.cron_name,
               'ir_actions_server_id': cron.ir_actions_server_id.id, 'timed_out_counter': 0, 'active': True,
               'in_slot': in_slot}
        runs = []

        def callback(record, _name, _action):
            runs.append(1)
            record._notify_progress(done=1, remaining=5)

        self.registry.enter_test_mode(self.env.cr)
        self.addCleanup(self.registry.leave_test_mode)
        with patch.object(self.registry['ir.cron'], '_callback', callback), patch.object(ir_cron, 'JOB_TURN', seconds):
            return self.registry['ir.cron']._run_job(job), len(runs)

    def test_until_the_turn_is_over(self):
        self.assertEqual(self._turns(0), (ir_cron.CompletionStatus.PARTIALLY_DONE, 1))

    def test_quick_batches_go_on(self):
        self.assertEqual(self._turns(60), (ir_cron.CompletionStatus.PARTIALLY_DONE, ir_cron.MAX_BATCH_PER_CRON_JOB))

    def test_longer_in_a_slot_of_the_slow_jobs(self):
        with patch.object(ir_cron, 'SLOW_JOB_TURN', 3600):
            status, runs = self._turns(60, in_slot=True)
        self.assertEqual(status, ir_cron.CompletionStatus.PARTIALLY_DONE)
        self.assertGreater(runs, ir_cron.MAX_BATCH_PER_CRON_JOB)


@tagged('-at_install', 'post_install')
class TestCronWorkerLimits(BaseCase):
    def test_memory_of_its_own(self):
        from app.service import server      # noqa: PLC0415
        worker = object.__new__(server.WorkerCron)
        options = {'limit_memory_soft': 2000, 'limit_memory_hard': 2500}
        self.patch(config, 'options', config.options.new_child(options) if hasattr(config.options, 'new_child')
            else dict(config.options, **options))
        self.assertEqual(server.Worker.memory_limits(worker), (2000, 2500))
        self.assertEqual(worker.memory_limits(), (4000, 5000))
        config.options['limit_memory_soft_cron'] = '3000'
        self.assertEqual(worker.memory_limits(), (3000, 3750))
        config.options.update(limit_memory_soft=0, limit_memory_hard=0, limit_memory_soft_cron=False)
        self.assertEqual(worker.memory_limits(), (0, 0))
