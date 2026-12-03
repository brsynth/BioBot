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

    def test_reset_generated_artifact_does_not_restore_stale_memory_cache_or_change_protocol(self):
        protocol=self.protocol(50)
        self.payload.update(protocol=protocol,start=False)
        self.env['_exports'][(1,'digest')]={'state':'done','code':'Old generated file'}
        reply=self.env['export_protocol']()
        self.assertEqual(reply['state'],'none')
        self.assertNotIn((1,'digest'),self.env['_exports'])
        self.assertEqual(self.payload['protocol'],protocol)
        self.context.assert_not_called()


class ExportReviewTests(unittest.TestCase):
    def run_export(self,chunks):
        tree=ast.parse((ROOT/'biobot/app.py').read_text())
        function=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=='_run_export')
        saved=Mock()
        env={'process_user_query':Mock(return_value=iter(chunks)),'model_for':lambda _:'test-model',
             '_save_export':saved,'_exports':{},'_exports_lock':threading.Lock(),'app':Mock(),'json':json}
        constants=types.SimpleNamespace(RAG_STATUS_PREFIX='__RAG_STATUS__:',FAILED_CODE_MARKER='__FAILED_CODE__:',FORMAT_MARKER='__FORMAT__:')
        with patch.dict(sys.modules,{'engine':constants}):
            exec(compile(ast.Module(body=[function],type_ignores=[]),'<export-job>','exec'),env)
            env['_run_export']((1,'digest'),{'chat_id':'test-chat'},'source protocol','test-key',[])
        return env['_exports'][(1,'digest')],saved

    def test_partial_artifact_keeps_multiline_warning_separate_from_download_content(self):
        warning='Partial CSV export.\nAdd mixing after each transfer pair.\nConfigure fresh tips.'
        result,saved=self.run_export(['__RAG_STATUS__:__WARNING__:'+json.dumps(warning),
            '__FORMAT__:csv\nSource;Destination;Volume\nA1;A5;70'])
        self.assertEqual(result['state'],'done')
        self.assertEqual(result['warning'],warning)
        self.assertNotIn(warning,result['code'])
        self.assertEqual(result['format'],'csv')
        saved.assert_called_once()

    def test_refusal_prose_is_never_saved_as_generated_device_code(self):
        result,saved=self.run_export(['__FORMAT__:csv\nI cannot produce a native application.'])
        self.assertEqual(result['state'],'error')
        saved.assert_not_called()

    def test_only_an_exact_pass_is_accepted_not_feedback_containing_the_word_pass(self):
        tree=ast.parse((ROOT/'biobot/main_rag.py').read_text())
        function=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=='validate_llm_review')
        client=Mock();client.with_options.return_value=client
        env={'get_openai_client':lambda _:client,'user_api_key':'test-key','model_for':lambda _:'test-model'}
        exec(compile(ast.Module(body=[function],type_ignores=[]),'<review>','exec'),env)
        for reply,expected in [('PASS',True),('Cannot PASS: proprietary serialization is unavailable.',False),('FAIL: unsupported file.',False)]:
            client.responses.create.return_value.output_text=reply
            result,_=env['validate_llm_review']('candidate',{'name':'Robot XYZ'},[],'Requested file')
            self.assertEqual(result,expected)
