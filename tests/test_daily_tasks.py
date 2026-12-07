"""Daily scheduling never polls hourly or repeats paid work after a restart."""
import copy
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]


class DailyTasksTests(unittest.TestCase):
    def setUp(self):
        self.state = {}
        self.conn, self.cursor = MagicMock(), MagicMock()
        self.conn.cursor.return_value.__enter__.return_value = self.cursor
        self.cursor.fetchone.return_value = [True]
        spec = importlib.util.spec_from_file_location('tested_daily_tasks', ROOT / 'biobot/daily_tasks.py')
        self.tasks = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {
            'config': types.SimpleNamespace(get_db_connection=Mock(return_value=self.conn)),
            'model_settings': types.SimpleNamespace(
                _read=lambda _, key: copy.deepcopy(self.state.get(key)),
                _write=lambda _, key, value: self.state.__setitem__(key, copy.deepcopy(value))),
        }):
            spec.loader.exec_module(self.tasks)
        self.callback = Mock()
        self.key = Mock(return_value='test-only')

    def run_task(self, name='prices'):
        return self.tasks.run_daily(name, self.callback, self.key)

    def test_persisted_claim_prevents_duplicate_workers_and_restart_runs(self):
        self.assertEqual(self.run_task(), 86400)
        self.callback.assert_called_once_with('test-only')
        self.callback.reset_mock()
        delay = self.run_task()
        self.assertGreater(delay, 86390)
        self.callback.assert_not_called()
        self.state['daily_task:prices']['attempted_at'] = (
            datetime.now(timezone.utc) - timedelta(days=1, seconds=1)).isoformat()
        self.run_task()
        self.callback.assert_called_once()

    def test_failed_attempt_is_also_throttled_for_a_day(self):
        def fail(_):
            self.assertIn('daily_task:prices', self.state)
            self.conn.__exit__.assert_called()
            raise RuntimeError('API unavailable')
        self.callback.side_effect = fail
        with self.assertRaises(RuntimeError):
            self.run_task()
        self.callback.reset_mock()
        self.assertGreater(self.run_task(), 86390)
        self.callback.assert_not_called()

    def test_schedules_are_independent(self):
        self.run_task('prices')
        self.run_task('liquid-handlers')
        self.assertEqual(self.callback.call_count, 2)

    def test_manual_update_postpones_both_schedules_across_restart(self):
        for name in ('liquid-handler-discovery', 'liquid-handler-catalog'):
            self.tasks.record_attempt(self.cursor, name, source='manual update')
        # A fresh worker has no local state; only the persisted settings remain.
        self.tasks.run_daily('liquid-handler-discovery', self.callback, self.key)
        self.tasks.run_daily('liquid-handler-catalog', self.callback, self.key, every=timedelta(days=30))
        self.callback.assert_not_called()
        self.assertEqual(self.state['daily_task:liquid-handler-catalog']['source'], 'manual update')

    def test_legacy_history_is_seeded_once_without_moving_date_on_restart(self):
        old = datetime.now(timezone.utc) - timedelta(days=2)
        name = 'liquid-handler-discovery'
        self.tasks.record_attempt(self.cursor, name, source='existing catalog', when=old, only_if_missing=True)
        self.tasks.record_attempt(self.cursor, name, source='initial discovery', only_if_missing=True)
        self.assertEqual(self.state['daily_task:' + name]['attempted_at'], old.isoformat())
        self.tasks.run_daily(name, self.callback, self.key)
        self.callback.assert_called_once()

    def test_discovery_completion_starts_a_full_interval_after_a_long_run(self):
        name = 'liquid-handler-discovery'
        self.tasks.record_attempt(self.cursor, name, source='initial discovery',
                                  when=datetime.now(timezone.utc) - timedelta(days=2))
        self.tasks.record_completion(self.cursor, name)
        delay = self.tasks.run_daily(name, self.callback, self.key)
        self.assertGreater(delay, 86390)
        self.callback.assert_not_called()
        completed = self.state['daily_task:' + name]['completed_at']
        self.tasks.record_attempt(self.cursor, name, source='manual update')
        self.assertEqual(self.state['daily_task:' + name]['completed_at'], completed)

    def test_monthly_interval_reuses_existing_timestamp_and_waits_thirty_days(self):
        name = 'liquid-handler-catalog'
        self.state['daily_task:' + name] = {'attempted_at': (
            datetime.now(timezone.utc) - timedelta(days=2)).isoformat()}
        delay = self.tasks.run_daily(name, self.callback, self.key, every=timedelta(days=30))
        self.assertGreater(delay, timedelta(days=27).total_seconds())
        self.callback.assert_not_called()
        self.state['daily_task:' + name]['attempted_at'] = (
            datetime.now(timezone.utc) - timedelta(days=31)).isoformat()
        self.assertEqual(self.tasks.run_daily(name, self.callback, self.key, every=timedelta(days=30)),
                         timedelta(days=30).total_seconds())
        self.callback.assert_called_once()

    def test_monthly_failure_sleeps_thirty_days(self):
        thread = Mock()
        with patch.object(self.tasks, 'Thread', thread):
            self.tasks.start_daily_task('profiles', self.callback, self.key, every=timedelta(days=30))
        with patch.object(self.tasks, 'run_daily', side_effect=RuntimeError('offline')), \
             patch.object(self.tasks.time, 'sleep', side_effect=InterruptedError) as sleep, \
             patch.object(self.tasks._log, 'exception'):
            with self.assertRaises(InterruptedError):
                thread.call_args.kwargs['target']()
        sleep.assert_called_once_with(timedelta(days=30).total_seconds())

    def test_busy_monthly_task_retries_next_day_across_restarts(self):
        self.callback.side_effect = self.tasks.TaskDeferred('Discovery is running')
        delay = self.tasks.run_daily('profiles', self.callback, self.key, every=timedelta(days=30))
        self.assertEqual(delay, 86400)
        self.assertIn('retry_at', self.state['daily_task:profiles'])
        self.callback.reset_mock()
        delay = self.tasks.run_daily('profiles', self.callback, self.key, every=timedelta(days=30))
        self.assertGreater(delay, 86390)
        self.assertLessEqual(delay, 86400)
        self.callback.assert_not_called()
        self.state['daily_task:profiles']['retry_at'] = (
            datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
        self.callback.side_effect = None
        self.assertEqual(self.tasks.run_daily('profiles', self.callback, self.key, every=timedelta(days=30)),
                         timedelta(days=30).total_seconds())
        self.callback.assert_called_once()
        self.assertNotIn('retry_at', self.state['daily_task:profiles'])

    def test_no_key_or_another_worker_claim_does_not_run_or_record_work(self):
        self.key.return_value = None
        self.assertEqual(self.run_task(), 86400)
        self.tasks.get_db_connection.assert_not_called()
        self.key.return_value = 'test-only'
        self.cursor.fetchone.return_value = [False]
        self.assertEqual(self.run_task(), 86400)
        self.assertEqual(self.state, {})
        self.callback.assert_not_called()

    def test_background_failure_sleeps_a_day_without_hourly_retry(self):
        thread = Mock()
        with patch.object(self.tasks, 'Thread', thread):
            self.tasks.start_daily_task('prices', self.callback, self.key)
        loop = thread.call_args.kwargs['target']
        with patch.object(self.tasks, 'run_daily', side_effect=RuntimeError('offline')), \
             patch.object(self.tasks.time, 'sleep', side_effect=InterruptedError) as sleep, \
             patch.object(self.tasks._log, 'exception'):
            with self.assertRaises(InterruptedError):
                loop()
        sleep.assert_called_once_with(86400)


if __name__ == '__main__':
    unittest.main()
