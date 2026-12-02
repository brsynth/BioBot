"""Reject invalid structured protocols before an export job or API call starts."""
import ast
import json
from pathlib import Path
import sys
import threading
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'biobot'))


class ExportValidationTests(unittest.TestCase):
    def setUp(self):
        tree = ast.parse((ROOT / 'biobot/app.py').read_text())
        route = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'export_protocol')
        route.decorator_list = []
        self.payload = {'start': True}
        self.context = Mock(return_value=('test-key', []))
        self.saved = Mock(return_value=None)
        self.env = dict(session={'user':1}, request=types.SimpleNamespace(get_json=lambda **_:self.payload),
                        jsonify=lambda value:value, _user_is_admin=lambda _:False,
                        _protocol_hash=lambda _: 'digest', _exports_lock=threading.Lock(), _exports={},
                        _saved_export=self.saved, _deck_request_context=self.context,
                        copy_context=Mock(), _run_export=Mock(), _chat_device=Mock(return_value='Robot XYZ'))
        exec(compile(ast.Module(body=[route],type_ignores=[]),'<export>','exec'),self.env)

    def protocol(self, volume):
        return json.dumps({'device':'Robot XYZ','labware':[{'id':'plate','position':'site'}],
                           'liquids':[{'name':'water','at':'plate:A1','volume_ul':100},
                                      {'name':'water','at':'plate:B1','volume_ul':0}],
                           'program':[{'transfer':{'from':'plate:A1','to':'plate:B1','volume':volume}}]})

    def test_invalid_export_never_reads_cache_or_starts_a_job(self):
        for start in (False,True):
            self.payload.update(protocol=self.protocol(0),start=start)
            with patch('threading.Thread') as thread:
                reply,status=self.env['export_protocol']()
            self.assertEqual(status,400)
            self.assertIn('Correct the protocol',reply['error'])
            self.context.assert_not_called()
            self.saved.assert_not_called()
            thread.assert_not_called()

    def test_valid_transfer_with_empty_destination_can_start_export(self):
        self.payload['protocol']=self.protocol(50)
        with patch('threading.Thread') as thread:
            reply=self.env['export_protocol']()
        self.assertEqual(reply['state'],'running')
        thread.return_value.start.assert_called_once()
