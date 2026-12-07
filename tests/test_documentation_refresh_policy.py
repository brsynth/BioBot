"""Ordinary chats reuse local docs; maintenance explicitly requests online checks."""
import ast
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


class DocumentationRefreshPolicyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        docs = self.root / 'docs/robot'
        docs.mkdir(parents=True)
        (docs / 'index.pkl').write_bytes(b'existing-index')
        self.config = {'name': 'Robot XYZ', 'docs_path': 'docs/robot', 'store_path': 'index.pkl'}
        handlers = types.SimpleNamespace(load_handlers_config=lambda: {'robot': self.config}, detect_handler=Mock())
        modules = patch.dict(sys.modules, {'handlers': handlers})
        modules.start()
        self.addCleanup(modules.stop)
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.addCleanup(self.pool.shutdown)
        self.env = dict(re=re, SCRIPT_DIR=self.root, _pending_lock=threading.Lock(), _pending={},
                        _executor=self.pool, load_or_build_index=Mock(return_value=(['manual'], ['source'], object())),
                        refresh_index=Mock())
        tree = ast.parse((ROOT / 'biobot/documentation_index.py').read_text())
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                        and node.name == 'preload_documentation')
        function.decorator_list = []
        exec(compile(ast.Module(body=[function], type_ignores=[]), '<preload>', 'exec'), self.env)

    def test_repeated_ready_device_preloads_do_not_search_online_by_default(self):
        for _ in range(2):
            self.assertTrue(self.env['preload_documentation']('Robot XYZ', 'test-key').result(timeout=3))
        self.env['load_or_build_index'].assert_called()
        self.env['refresh_index'].assert_not_called()

    def test_explicit_maintenance_refreshes_an_existing_index(self):
        self.assertTrue(self.env['preload_documentation']('Robot XYZ', 'test-key', check_updates=True).result(timeout=3))
        self.env['refresh_index'].assert_called_once_with(self.config, api_key='test-key')

    def test_missing_index_still_builds_without_an_extra_refresh(self):
        (self.root / 'docs/robot/index.pkl').unlink()
        self.assertTrue(self.env['preload_documentation']('Robot XYZ', 'test-key', check_updates=True).result(timeout=3))
        self.env['load_or_build_index'].assert_called_once()
        self.env['refresh_index'].assert_not_called()

    def test_chat_preparation_explicitly_disables_online_refresh(self):
        tree = ast.parse((ROOT / 'biobot/app.py').read_text())
        block = next(node for node in ast.walk(tree) if isinstance(node, ast.If)
                     and ast.unparse(node.test) == 'device and (not preparing_device_job)')
        preload = Mock()
        with patch.dict(sys.modules, {'documentation_index': types.SimpleNamespace(preload_documentation=preload)}):
            exec(compile(ast.Module(body=[block], type_ignores=[]), '<chat preload>', 'exec'),
                 {'device': 'Robot XYZ', 'preparing_device_job': None, 'user_api_key': 'test-key'})
        preload.assert_called_once_with('Robot XYZ', 'test-key', check_updates=False)

    def test_catalog_integration_forwards_the_profile_refresh_flag(self):
        tree = ast.parse((ROOT / 'biobot/device_catalog.py').read_text())
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == '_integrate')
        statement = next(node for node in ast.walk(function) if isinstance(node, ast.Expr)
                         and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Attribute)
                         and isinstance(node.value.func.value, ast.Call)
                         and isinstance(node.value.func.value.func, ast.Name)
                         and node.value.func.value.func.id == 'preload_documentation')
        for refresh in (False, True):
            preload = Mock()
            exec(compile(ast.Module(body=[statement], type_ignores=[]), '<catalog preload>', 'exec'),
                 {'preload_documentation': preload, 'profile': {'name': 'Robot XYZ'},
                  'api_key': 'test-key', 'check_updates': refresh})
            preload.assert_called_once_with('Robot XYZ', 'test-key', check_updates=refresh)
            preload.return_value.result.assert_called_once()


if __name__ == '__main__':
    unittest.main()
