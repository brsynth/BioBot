"""Exercise the private workspace route without external services."""
import ast
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'biobot'))
from workspace_context import validate_workspace_snapshot


class WorkspacePersistenceTests(unittest.TestCase):
    def setUp(self):
        tree = ast.parse((ROOT / 'biobot/app.py').read_text())
        route = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'chat_workspace')
        route.decorator_list = []
        self.rows = {('chat', 1): {'device_name':'Robot XYZ', 'workspace_state':None}}
        self.conn = Mock()
        self.request = types.SimpleNamespace(method='GET', get_json=lambda **_: self.body)
        self.session = {'user':1}
        self.sql = []
        self.body = {'code':None, 'layout':{'platform':'Robot XYZ','positions':[{'id':'2','visual':{'color':'red'}}]}, 'changes':[]}
        def read(conn, sql, args):
            self.sql.append(sql)
            self.assertIn('user_id=%s', sql)
            return self.rows.get(args)
        def write(conn, sql, args, **kwargs):
            self.sql.append(sql)
            self.assertIn('user_id=%s', sql)
            self.rows[(args[1],args[2])]['workspace_state'] = args[0]
        namespace = dict(session=self.session, request=self.request, json=json, jsonify=lambda value:value,
                         get_db_connection=lambda:self.conn, fetchone_dict=read, execute=write,
                         encrypt_message=lambda text:'sealed:'+text, decrypt_message=lambda text:text.removeprefix('sealed:'))
        exec(compile(ast.Module(body=[route], type_ignores=[]), '<workspace-route>', 'exec'), namespace)
        self.route = namespace['chat_workspace']

    def test_chat_deck_edit_is_private_and_does_not_call_protocol_generation(self):
        from unittest.mock import MagicMock
        tree = ast.parse((ROOT / 'biobot/app.py').read_text())
        helper = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == '_apply_chat_deck_edit')
        snapshot = {'code':None,'layout':{'platform':'Robot XYZ','positions':[{'id':'1','labware':'res','type':'reservoir'},{'id':'2','type':'empty'}]},'changes':[]}
        writes=[]
        namespace = dict(json=json, get_db_connection=MagicMock(), decrypt_message=lambda value:value,
                         encrypt_message=lambda value:'sealed:'+value,
                         fetchone_dict=lambda conn,sql,args: self.rows.get(args),
                         execute=lambda conn,sql,args: writes.append((sql,args)))
        exec(compile(ast.Module(body=[helper],type_ignores=[]),'<apply-deck-edit>','exec'),namespace)
        changed=namespace['_apply_chat_deck_edit']('chat',1,snapshot,[{'type':'move_labware','from_slot':'1','to_slot':'2'}],'key')
        self.assertEqual(changed['layout']['positions'][1]['labware'],'res')
        self.assertIsNone(changed['code'])
        self.assertEqual(writes[0][1][1:],('chat',1))
        self.assertIn('user_id=%s',writes[0][0])
        self.assertTrue(writes[0][1][0].startswith('sealed:'))
        with self.assertRaisesRegex(ValueError,'Chat not found'):
            namespace['_apply_chat_deck_edit']('chat',2,snapshot,[], 'key')

    def test_roundtrip_is_encrypted_and_does_not_change_shared_templates(self):
        self.request.method='PUT'
        self.assertEqual(self.route('chat'), {'saved':True})
        self.assertTrue(self.rows[('chat',1)]['workspace_state'].startswith('sealed:'))
        self.request.method='GET'
        self.assertEqual(self.route('chat'), self.body)
        self.assertTrue(all('deck_templates' not in sql for sql in self.sql))

    def test_other_users_cannot_read_or_overwrite_a_private_deck(self):
        self.session['user']=2
        for method in ('GET','PUT'):
            self.request.method=method
            self.assertEqual(self.route('chat')[1],404)
        self.assertIsNone(self.rows[('chat',1)]['workspace_state'])

    def test_requires_login_and_matching_device(self):
        self.session.clear()
        self.assertEqual(self.route('chat')[1],403)
        self.session['user']=1
        self.request.method='PUT'
        self.body['layout']['platform']='Other model'
        self.assertEqual(self.route('chat')[1],400)

    def test_rejects_invalid_snapshots_and_preserves_visual_details(self):
        self.assertEqual(json.loads(validate_workspace_snapshot(self.body)),self.body)
        for snapshot in (None, {}, {'layout':{},'changes':'bad'}, {'layout':{},'code':15}, {'layout':{},'originalLayout':15}):
            with self.assertRaises(ValueError):
                validate_workspace_snapshot(snapshot)


if __name__ == '__main__':
    unittest.main()
