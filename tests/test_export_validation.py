"""Reject invalid structured protocols before an export job or API call starts."""
import ast
import json
import io
import contextlib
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
        for protocol in (self.protocol(0), '```json\n' + self.protocol(0) + '\n```'):
            for start in (False,True):
                self.payload.update(protocol=protocol,start=start)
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
    def test_export_uses_the_current_workspace_instead_of_only_older_chat_details(self):
        tree = ast.parse((ROOT / 'biobot/main_rag.py').read_text())
        branch = next(node for node in tree.body if isinstance(node, ast.If)
                      and isinstance(node.test, ast.Name) and node.test.id == 'export_mode')
        protocol = {'device': 'Echo 525', 'parameters': {'water_nl': 300},
                    'labware': [{'id': 'source', 'identifier': 'documented source plate', 'position': 'source'}],
                    'liquids': [{'name': 'water', 'at': 'source:A5', 'volume_ul': 40}],
                    'program': [{'transfer': {'from': 'source:A5', 'to': 'destination:E4..E8', 'volume': 0.3}}]}
        env = {'export_mode': True, 'user_query': json.dumps(protocol), 'json': json,
               'protocol_lang': types.SimpleNamespace(parse=lambda _: protocol), 'chat_history': [],
               'consolidate_request': Mock(return_value='Older chat summary'), 'user_api_key': 'test-key'}
        exec(compile(ast.Module(body=[branch], type_ignores=[]), '<export-context>', 'exec'), env)
        self.assertIn(json.dumps(protocol, ensure_ascii=False), env['consolidated_query'])
        self.assertIn('current protocol takes precedence', env['consolidated_query'])

    def test_legacy_or_fenced_source_is_preserved_instead_of_becoming_an_empty_protocol(self):
        import protocol_lang
        tree = ast.parse((ROOT / 'biobot/main_rag.py').read_text())
        branch = next(node for node in tree.body if isinstance(node, ast.If)
                      and isinstance(node.test, ast.Name) and node.test.id == 'export_mode')
        structured = {'device': 'Echo 525', 'program': [{'wait': {'minutes': 1}}]}
        legacy = 'Source Well,Destination Well,Transfer Volume\nA5,E4,300\nA7,E4,425'
        for source in (legacy, '```json\n' + json.dumps(structured) + '\n```'):
            env = {'export_mode': True, 'user_query': source, 'json': json,
                   'protocol_lang': protocol_lang, 'chat_history': [], 'user_api_key': 'test-key',
                   'consolidate_request': Mock(return_value='Older chat summary')}
            exec(compile(ast.Module(body=[branch], type_ignores=[]), '<export-context>', 'exec'), env)
            query = env['consolidated_query']
            self.assertIn(legacy if source == legacy else json.dumps(structured), query)
            self.assertNotIn('output file):\n{}', query)

    def test_partial_fallback_receives_the_exact_source_even_for_legacy_protocols(self):
        import protocol_lang, partial_export
        tree = ast.parse((ROOT / 'biobot/main_rag.py').read_text())
        start = next(index for index, node in enumerate(tree.body) if isinstance(node, ast.Assign)
                     and any(isinstance(target, ast.Name) and target.id == 'source_protocol' for target in node.targets))
        end = next(index for index, node in enumerate(tree.body) if isinstance(node, ast.Expr)
                   and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name)
                   and node.value.func.id == 'log' and node.value.args and isinstance(node.value.args[0], ast.Constant)
                   and node.value.args[0].value == 'OUTCOME')
        legacy = 'Source Well,Destination Well,Transfer Volume\nA5,E4,300\nA7,E4,425'
        structured = {'device': 'Echo 525', 'program': [{'wait': {'minutes': 1}}]}
        for source in (legacy, '```json\n' + json.dumps(structured) + '\n```'):
            env = {'protocol_lang': protocol_lang, 'user_query': source, 'consolidated_query': 'Request',
                   'chunks': [], 'chunk_sources': [], 'index': None, 'handler_config': {'name': 'Echo 525'},
                   'search_query': None, 'json': json, 'log': Mock(),
                   'run_query_and_fix': Mock(return_value=(None, ['Documented import schema'], [], 1, 'Failed', 'Old file'))}
            with patch.object(partial_export, 'generate_partial_export', return_value={
                    'code': 'importable file', 'format': 'csv', 'warning': 'Complete plate setup.'}) as generate, \
                    contextlib.redirect_stdout(io.StringIO()):
                exec(compile(ast.Module(body=tree.body[start:end], type_ignores=[]), '<fallback>', 'exec'), env)
            self.assertEqual(generate.call_args.args[0], legacy if source == legacy else structured)
            self.assertEqual(env['final_code'], 'importable file')

    def test_export_corrections_keep_the_documented_import_schema(self):
        tree = ast.parse((ROOT / 'biobot/main_rag.py').read_text())
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'run_query_and_fix')
        reference = 'Documented worklist schema: Source;Destination;Volume (nL).'
        candidate = 'Source;Destination;Volume\nA5;E4;300\nA7;E4;425'
        generate = Mock(side_effect=[candidate, candidate])
        env = {'np': types.SimpleNamespace(array=lambda value: value), 'json': json,
               'get_text_embedding_with_retry': Mock(return_value=[0]), 'log': Mock(),
               'time': Mock(), 'run_gpt': generate, 'strip_code_fences': lambda text: text,
               'validate_code': Mock(side_effect=[(False, 'Fix documented header mapping'), (True, 'PASS')]),
               'export_mode': True}
        index = Mock()
        index.search.return_value = (None, types.SimpleNamespace(tolist=lambda: [[0]]))
        exec(compile(ast.Module(body=[function], type_ignores=[]), '<export-generation>', 'exec'), env)
        with contextlib.redirect_stdout(io.StringIO()):
            result = env['run_query_and_fix']('Produce a CSV picklist', [reference], ['manual'], index,
                                              {'name': 'Echo 525', 'output_type': 'CSV picklist'}, max_attempts=2)
        self.assertEqual(result[0], candidate)
        self.assertEqual(generate.call_count, 2)
        for call in generate.call_args_list:
            self.assertIn(reference, call.args[0])
            self.assertIn('need not serialize an entire native application', call.args[0])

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
        env={'get_openai_client':lambda _:client,'user_api_key':'test-key','model_for':lambda _:'test-model','json':json}
        exec(compile(ast.Module(body=[function],type_ignores=[]),'<review>','exec'),env)
        for reply,expected in [('PASS',True),('Cannot PASS: proprietary serialization is unavailable.',False),('FAIL: unsupported file.',False)]:
            client.responses.create.return_value.output_text=reply
            result,_=env['validate_llm_review']('candidate',{'name':'Robot XYZ'},[],'Requested file')
            self.assertEqual(result,expected)

    def test_file_reviewer_receives_the_retrieved_device_documentation(self):
        tree = ast.parse((ROOT / 'biobot/main_rag.py').read_text())
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'validate_llm_review')
        client = Mock(); client.with_options.return_value = client
        client.responses.create.return_value.output_text = 'PASS'
        env = {'get_openai_client': lambda _: client, 'user_api_key': 'test-key', 'model_for': lambda _: 'test-model', 'json': json}
        exec(compile(ast.Module(body=[function], type_ignores=[]), '<review>', 'exec'), env)
        reference = 'Documented CSV import columns and units from the downloaded device manual.'
        self.assertTrue(env['validate_llm_review']('Source;Destination;Volume\nA5;E4;300',
                        {'name': 'Echo 525'}, [reference], 'Generate the requested picklist')[0])
        sent = client.responses.create.call_args.kwargs['input']
        self.assertIn(reference, sent[1]['content'])
        self.assertIn('settings configured in the', sent[0]['content'])

    def test_file_reviewer_receives_the_device_code_verification_evidence(self):
        tree = ast.parse((ROOT / 'biobot/main_rag.py').read_text())
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'validate_llm_review')
        client = Mock();client.with_options.return_value=client
        client.responses.create.return_value.output_text='PASS'
        env={'get_openai_client':lambda _:client,'user_api_key':'test-key','model_for':lambda _:'test-model','json':json}
        exec(compile(ast.Module(body=[function],type_ignores=[]),'<review>','exec'),env)
        verification={'url':'https://maker.example/validate','claim':'Official method simulator checks generated code'}
        self.assertTrue(env['validate_llm_review']('code',{
            'name':'Maker Imager 2','code_verification_evidence':[verification]},[],'Make an imaging method')[0])
        sent=client.responses.create.call_args.kwargs['input'][0]['content']
        self.assertIn('Official method simulator checks generated code',sent)
