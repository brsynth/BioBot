"""Scheduled rechecks cover verified devices; new-model discovery remains liquid-handler scoped."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import MagicMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'biobot'))


class DailyCatalogUpdateTests(unittest.TestCase):
    def setUp(self):
        self.conn, self.cursor, self.start = MagicMock(), MagicMock(), Mock()
        self.record_attempt = Mock()
        self.conn.cursor.return_value.__enter__.return_value = self.cursor
        self.cursor.fetchone.return_value = {'locked': True}
        self.cursor.fetchall.return_value = [
            {'lookup_key': 'pipettor', 'status': 'ready', 'profile': {'name':'Opentrons OT-2', 'categories': ['Liquid handling'], 'programmable': True, 'is_liquid_handling_robot': True, 'robot_evidence': [{'url':'https://maker.example/manual', 'claim':'Programmable well transfers'}]}},
            {'lookup_key': 'reader', 'status': 'ready', 'profile': {'categories': ['Analysis & detection']}},
            {'lookup_key': 'imager', 'status': 'ready', 'profile': {'categories':['Imaging & microscopy'], 'name':'Maker Imager 2', 'identity':{'manufacturer':'Maker','model':'Imager 2'}, 'programmable':True, 'is_liquid_handling_robot':False, 'output_type':'Method file', 'programming_interface':'Documented method API', 'sources':[{'url':'https://maker.example/imager/manual','claim':'Official programming manual'}], 'programmability_evidence':[{'url':'https://maker.example/imager/manual','claim':'Programmable methods'}], 'code_generation_evidence':[{'url':'https://maker.example/imager/api','claim':'Method file format'}], 'code_verification_evidence':[{'url':'https://maker.example/imager/validator','claim':'Official method validator'}]}},
            {'lookup_key': 'candidate', 'status': 'excluded', 'profile': {}},
        ]
        spec = importlib.util.spec_from_file_location('tested_admin_daily', ROOT / 'biobot/admin_console.py')
        self.admin = importlib.util.module_from_spec(spec)
        self.modules = patch.dict(sys.modules, {
            'config': types.SimpleNamespace(get_db_connection=lambda: self.conn, get_api_key=lambda: 'test-only'),
            'crypt': types.SimpleNamespace(generate_salt=Mock()),
            'psycopg2': types.ModuleType('psycopg2'),
            'psycopg2.extras': types.SimpleNamespace(Json=lambda value: value, RealDictCursor=object),
            'werkzeug.security': types.SimpleNamespace(generate_password_hash=Mock()),
            'device_catalog': types.SimpleNamespace(start_catalog=self.start),
            'daily_tasks': types.SimpleNamespace(record_attempt=self.record_attempt),
        })
        self.modules.start()
        self.addCleanup(self.modules.stop)
        spec.loader.exec_module(self.admin)

    def queued_keys(self):
        return next(call.args[1][0] for call in self.cursor.execute.call_args_list
                    if 'SET refresh_profile=TRUE' in call.args[0])

    def test_scheduled_profile_update_queues_all_verified_devices_and_starts_discovery(self):
        with patch.dict('os.environ', {'BIOBOT_CATALOG_INITIAL_LIMIT': '5'}):
            count = self.admin.update_device_database(None, 'test-only', liquid_handlers_only=True)
        self.assertEqual(count, 2)
        self.assertEqual(self.queued_keys(), ['pipettor', 'imager'])
        self.start.assert_called_once_with('test-only', force=True)
        target = next(call.args[1][0] for call in self.cursor.execute.call_args_list
                      if 'target_count=%s' in call.args[0])
        self.assertIsNone(target)
        audit = next(call for call in self.cursor.execute.call_args_list if 'INSERT INTO admin_audit' in call.args[0])
        self.assertIsNone(audit.args[1][0])
        self.assertIn('liquid_handlers_only', audit.args[1][3])
        self.assertEqual([call.args[1] for call in self.record_attempt.call_args_list],
                         ['liquid-handler-discovery', 'liquid-handler-catalog'])

    def test_manual_update_still_queues_all_instruments(self):
        self.assertEqual(self.admin.update_device_database(1, 'test-only'), 4)
        self.assertEqual(self.queued_keys(), ['pipettor', 'reader', 'imager', 'candidate'])
        self.record_attempt.assert_any_call(self.cursor, 'liquid-handler-discovery', source='manual update')
        self.record_attempt.assert_any_call(self.cursor, 'liquid-handler-catalog', source='manual update')

    def test_daily_discovery_never_queues_existing_profiles_for_rechecks(self):
        with patch.dict('os.environ', {'BIOBOT_CATALOG_INITIAL_LIMIT': '5'}):
            count = self.admin.update_device_database(None, 'test-only',
                                                      liquid_handlers_only=True, recheck_existing=False)
        self.assertEqual(count, 0)
        queries = [call.args[0] for call in self.cursor.execute.call_args_list]
        self.assertFalse(any('SET refresh_profile=TRUE' in query for query in queries))
        target = next(call.args[1][0] for call in self.cursor.execute.call_args_list
                      if 'target_count=%s' in call.args[0])
        self.assertIsNone(target)
        audit = next(call for call in self.cursor.execute.call_args_list if 'INSERT INTO admin_audit' in call.args[0])
        self.assertNotIn('online_checks', audit.args[1][3])
        self.start.assert_called_once_with('test-only', force=True)
        self.record_attempt.assert_called_once_with(self.cursor, 'liquid-handler-discovery', source='scheduled update')

    def test_empty_liquid_handler_catalog_can_start_fresh_discovery(self):
        self.cursor.fetchall.return_value = []
        self.assertEqual(self.admin.update_device_database(None, 'test-only', liquid_handlers_only=True), 0)
        self.assertEqual(self.queued_keys(), [])
        self.start.assert_called_once()


if __name__ == '__main__':
    unittest.main()
