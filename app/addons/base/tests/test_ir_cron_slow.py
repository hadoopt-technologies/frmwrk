import tempfile

from app.addons.base.models import ir_cron
from app.tests.common import BaseCase, tagged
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
            self.assertTrue(first)
            with ir_cron._slow_job_slot('db2', 7) as second:
                self.assertFalse(second)
            with ir_cron._slow_job_slot('db2', 8) as quick:
                self.assertTrue(quick)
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
