"""Missing setup is clarified; delegated defaults produce actual operations."""
import ast
import contextlib
import copy
import io
import json
import os
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'biobot'))
import protocol_lang
from protocol_setup import QUESTION_SCHEMA, SetupClarification, setup_questions, is_setup_problem, require_executable_design
from workspace_context import WORKSPACE_GUIDANCE

PROTOCOL = {'device': 'Test instrument', 'labware': [
    {'id': 'source', 'position': '1', 'rows': 1, 'columns': 12},
    {'id': 'plate', 'position': '2', 'rows': 8, 'columns': 12}],
    'liquids': [{'name': 'water', 'at': 'source:A6', 'volume_ul': 100}],
    'parameters': {'adopted_defaults': 'Documented compatible source and destination holders'},
    'program': [{'transfer': {'from': 'source:A6', 'to': 'plate:F4..F11', 'volume': 5}}]}
QUESTIONS = {'message': 'Which source holder is available?', 'questions': [
    {'id': 'source_holder', 'question': 'Which source holder do you have?',
     'type': 'single', 'options': [], 'allow_other': True}], 'constraints': []}


class ProtocolSetupTests(unittest.TestCase):
    def setUp(self):
        self.tree = ast.parse((ROOT / 'biobot/main_rag.py').read_text())
        function = next(node for node in self.tree.body if isinstance(node, ast.FunctionDef) and node.name == 'design_protocol')
        self.model, self.ask = Mock(), Mock(return_value=QUESTIONS)
        self.env = dict(json=json, os=os, np=types.SimpleNamespace(array=lambda value: value),
                        get_text_embedding_with_retry=lambda _: [], protocol_lang=protocol_lang,
                        QUESTION_SCHEMA=QUESTION_SCHEMA, WORKSPACE_GUIDANCE=WORKSPACE_GUIDANCE,
                        SetupClarification=SetupClarification, setup_questions=setup_questions,
                        is_setup_problem=is_setup_problem, require_executable_design=require_executable_design,
                        run_gpt=self.model, strip_code_fences=lambda text: text, log=Mock(),
                        _expected_end_state=Mock(return_value=[]), _json_answer=self.ask)
        exec(compile(ast.Module(body=[function], type_ignores=[]), '<design>', 'exec'), self.env)
        self.index = Mock()
        self.index.search.return_value = (None, types.SimpleNamespace(tolist=lambda: [[0]]))

    def design(self, *replies, request='Make a demo; choose all compatible labware for me', history=None, user_query=None, positions=None):
        self.model.side_effect = [json.dumps(reply) for reply in replies]
        with patch.dict(os.environ, {'BIOBOT_DEVICE': 'Test instrument'}), contextlib.redirect_stdout(io.StringIO()):
            return self.env['design_protocol'](request, ['Official compatible hardware documentation'],
                                               self.index, {'name': 'Test instrument'},
                                               max_attempts=len(replies), positions=positions or ['1', '2'], history=history, user_query=user_query)

    def test_empty_deck_demo_uses_declared_defaults_and_keeps_requested_transfers(self):
        text, problems = self.design(PROTOCOL)
        self.assertEqual(problems, [])
        result = protocol_lang.expand(json.loads(text))
        self.assertEqual(len([step for step in result['steps'] if step['action'] == 'transfer']), 8)
        self.ask.assert_not_called()
        prompt = self.model.call_args.args[0]
        self.assertIn('choose compatible documented defaults yourself', prompt)
        self.assertIn('An empty configurable deck is a setup to complete', prompt)

    def test_indispensable_setup_question_is_returned_instead_of_failed_code(self):
        with self.assertRaises(SetupClarification) as caught:
            self.design(QUESTIONS, request='Use my source holder to fill the plate')
        self.assertEqual(caught.exception.questions, QUESTIONS)
        self.env['_expected_end_state'].assert_not_called()

    def test_blocked_empty_draft_is_repaired_before_it_can_be_accepted(self):
        placeholder = {'labware': [], 'program': [], 'parameters': {'status': 'blocked', 'planned_transfer': 'Fill F4..F11'}}
        text, problems = self.design(placeholder, PROTOCOL)
        self.assertEqual(problems, [])
        self.assertTrue(json.loads(text)['program'])
        self.assertIn('No executable operations', self.model.call_args.args[0])

    def test_exhausted_empty_draft_becomes_setup_clarification(self):
        with self.assertRaises(SetupClarification):
            self.design({'labware': [], 'program': [], 'parameters': {'status': 'blocked'}})
        self.ask.assert_called_once()

    def test_missing_labware_becomes_setup_clarification_after_corrections(self):
        invalid = copy.deepcopy(PROTOCOL)
        invalid['labware'] = []
        with self.assertRaises(SetupClarification):
            self.design(invalid)

    def test_real_capacity_violation_still_fails_validation(self):
        invalid = copy.deepcopy(PROTOCOL)
        invalid['labware'][1]['max_volume_ul'] = 1
        _, problems = self.design(invalid)
        self.assertTrue(problems)
        self.ask.assert_not_called()

    def test_malformed_clarification_falls_back_to_a_plain_setup_question(self):
        self.ask.side_effect = ValueError('Malformed JSON')
        with self.assertRaises(SetupClarification) as caught:
            self.design({'labware': [], 'program': []})
        self.assertIsNotNone(setup_questions(caught.exception.questions))

    def test_clarification_is_sent_to_the_chat_without_a_protocol_format_or_failure(self):
        route = next(node for node in self.tree.body if isinstance(node, ast.If)
                     and isinstance(node.test, ast.UnaryOp)
                     and isinstance(node.test.operand, ast.Name) and node.test.operand.id == 'export_mode')
        env = dict(export_mode=False, design_protocol=Mock(side_effect=SetupClarification(QUESTIONS)),
                   consolidated_query='Request', user_query='Request', chunks=[], index=self.index, handler_config={},
                   deck_positions=lambda _: [], chat_history=[], SetupClarification=SetupClarification,
                   json=json, sys=sys)
        output = io.StringIO()
        with contextlib.redirect_stdout(output), self.assertRaises(SystemExit):
            exec(compile(ast.Module(body=[route], type_ignores=[]), '<route>', 'exec'), env)
        self.assertTrue(output.getvalue().startswith('QUESTIONS:'))
        self.assertNotIn('FORMAT:', output.getvalue())
        self.assertNotIn('FAILED_CODE:', output.getvalue())

    def test_answered_setup_questions_are_corrected_into_a_protocol_instead_of_repeated(self):
        text, problems = self.design(QUESTIONS, PROTOCOL,
                                    user_query="[PROTOCOL_PARAMS] Which source holder? Don't know, choose a documented default.")
        self.assertEqual(problems, [])
        self.assertEqual(len(protocol_lang.expand(json.loads(text))['steps']), 8)
        self.assertIn('already completed', self.model.call_args.args[0])

    def test_unresolved_setup_does_not_loop_or_return_a_questionnaire_as_protocol_code(self):
        text, problems = self.design(QUESTIONS, QUESTIONS,
                                    user_query='[PROTOCOL_PARAMS] Use documented defaults.')
        self.assertEqual(text, '')
        self.assertTrue(problems)
        self.assertEqual(self.model.call_count, 2)
        self.ask.assert_not_called()

    def test_consolidation_retains_the_original_task_and_all_questionnaire_answers(self):
        function = next(node for node in self.tree.body if isinstance(node, ast.FunctionDef) and node.name == 'consolidate_request')
        client = Mock(); client.responses.create.return_value.output_text = 'Consolidated request'
        env = {'get_openai_client': lambda _: client, 'model_for': lambda _: 'test-light'}
        exec(compile(ast.Module(body=[function], type_ignores=[]), '<consolidate>', 'exec'), env)
        history = [{'role': 'user', 'content': 'Original task: 300 nL water into E4..E8.'},
                   {'role': 'user', 'content': '[PROTOCOL_PARAMS] Use the documented compatible source plate.'}]
        history += [{'role': 'assistant', 'content': 'More recent context'}] * 12
        env['consolidate_request']('[PROTOCOL_PARAMS] Keep all other answers.', history, 'key')
        content = client.responses.create.call_args.kwargs['input'][1]['content']
        self.assertIn('300 nL water into E4..E8', content)
        self.assertIn('documented compatible source plate', content)

    def test_documentation_refusal_is_a_clear_blocker_and_never_a_protocol_file(self):
        refusal = {'message': 'Compatibility of the requested 12-channel reservoir has not been verified.',
                   'missing_documentation': ['Compatible reservoir model and required adapter for epMotion 5073l.'],
                   'required_next_step': 'Obtain authoritative compatibility documentation.'}
        text, problems = self.design(refusal, refusal, user_query='[PROTOCOL_PARAMS] Use the supplied reservoir.')
        self.assertEqual(text, '')
        self.assertIn('12-channel reservoir', problems[0])
        self.assertIn('required adapter', problems[0])
        self.assertNotIn('Not a BioBot protocol', problems[0])
        self.ask.assert_not_called()
        self.assertEqual(self.model.call_count, 1)
        self.assertTrue(all(call.kwargs.get('web_search') for call in self.model.call_args_list))
        self.assertTrue(any('— DRAFT' in call.args[0] for call in self.env['log'].call_args_list))
        self.assertTrue(any('— BLOCKED' in call.args[0] for call in self.env['log'].call_args_list))

    def test_recorded_documentation_gap_refusal_keeps_its_reason_without_schema_retries(self):
        refusal = {'message': 'The required 12-channel reservoir setup is still unverified.',
                   'documentation_gap': {'component': '12-channel source reservoir',
                       'requirements_not_verified': ['Compatible reservoir model.', 'Required adapter and aspiration geometry.']},
                   'required_resolution': 'Manufacturer-confirmed compatibility documentation is needed.'}
        text, problems = self.design(refusal, user_query='[PROTOCOL_PARAMS] Use the supplied reservoir.')
        self.assertEqual(text, '')
        self.assertIn('reservoir setup is still unverified', problems[0])
        self.assertIn('Required adapter and aspiration geometry.', problems[0])
        self.assertIn('Manufacturer-confirmed compatibility documentation', problems[0])
        self.assertEqual(self.model.call_count, 1)
        self.ask.assert_not_called()

    def test_message_only_refusal_is_also_a_blocker_not_a_protocol_file(self):
        text, problems = self.design({'message': 'No compatible reservoir could be verified.'})
        self.assertEqual(text, '')
        self.assertEqual(problems, ['No compatible reservoir could be verified.'])

    def test_dont_know_recovers_with_a_documented_alternative_source_arrangement(self):
        refusal = {'message': 'The example 12-channel reservoir could not be verified.',
                   'documentation_gap': {'not_verified': ['Compatible 12-channel reservoir.']}}
        protocol = {'device': 'Test instrument', 'labware': [
            {'id': 'water_source', 'position': '1', 'rows': 1, 'columns': 1},
            {'id': 'dye_source', 'position': '2', 'rows': 1, 'columns': 1},
            {'id': 'plate', 'position': '3', 'rows': 8, 'columns': 12, 'max_volume_ul': 200}],
            'liquids': [{'name': 'water', 'at': 'water_source:A1', 'volume_ul': 5000},
                        {'name': 'coloured water', 'at': 'dye_source:A1', 'volume_ul': 5000}],
            'parameters': {'adopted_defaults': 'Documented compatible source vessels. Original reservoir A1 maps to water_source:A1; original A12 maps to dye_source:A1.'},
            'program': [{'transfer': {'from': 'water_source:A1', 'to': 'plate:A5..A9', 'volume': 70}},
                        {'transfer': {'from': 'dye_source:A1', 'to': 'plate:A5..A9', 'volume': 50}},
                        {'mix': {'at': 'plate:A5..A9', 'volume': 60, 'repeats': 3}}]}
        text, problems = self.design(refusal, protocol, request='Use a 12-channel reservoir; 5 mL water in A1 and 5 mL dye in A12. Dispense 70 and 50 µL to A5..A9; mix three times at 60 µL.',
            user_query="[PROTOCOL_PARAMS] Which reservoir model? Don't know — suggest a suitable default if possible.",
            positions=['1', '2', '3'])
        self.assertEqual(problems, [])
        result = protocol_lang.expand(json.loads(text))
        for column in range(5, 10):
            self.assertEqual(result['final_wells'][f'plate:A{column}']['volume_ul'], 120)
        self.assertEqual(result['final_wells']['water_source:A1']['volume_ul'], 4650)
        self.assertEqual(result['final_wells']['dye_source:A1']['volume_ul'], 4750)
        mixing = [step for step in result['steps'] if step['action'] == 'mix']
        self.assertEqual(len(mixing), 1)
        self.assertEqual(mixing[0]['source']['wells'], ['A5', 'A6', 'A7', 'A8', 'A9'])
        self.assertEqual(json.loads(text)['program'][-1]['mix']['volume'], 60)
        self.assertEqual(json.loads(text)['program'][-1]['mix']['repeats'], 3)
        self.assertIn('different source-container arrangement', self.model.call_args.args[0])
        self.assertIn('Original reservoir A1 maps', text)
        self.ask.assert_not_called()

    def test_default_recovery_is_bounded_when_no_documented_option_can_be_found(self):
        refusal = {'message': 'No compatible source arrangement could be verified.'}
        text, problems = self.design(refusal, refusal, refusal,
            user_query="[PROTOCOL_PARAMS] Which reservoir? Don't know.")
        self.assertEqual(text, '')
        self.assertEqual(problems, [refusal['message']])
        self.assertEqual(self.model.call_count, 2)
        self.ask.assert_not_called()

    def test_protocol_generation_has_real_web_search_access_for_missing_documentation(self):
        function = next(node for node in self.tree.body if isinstance(node, ast.FunctionDef) and node.name == 'run_gpt')
        client = Mock(); client.responses.create.return_value.output_text = '{}'
        env = {'get_openai_client': lambda _: client, 'model_for': lambda _: 'test-model', 'user_api_key': 'test-key'}
        exec(compile(ast.Module(body=[function], type_ignores=[]), '<generation>', 'exec'), env)
        env['run_gpt']('Prepare the protocol', web_search=True)
        options = client.responses.create.call_args.kwargs
        self.assertEqual(options['tools'], [{'type': 'web_search'}])
        self.assertIn('official manufacturer documentation', options['input'][0]['content'])
        env['run_gpt']('Consolidate existing information')
        self.assertNotIn('tools', client.responses.create.call_args.kwargs)


if __name__ == '__main__':
    unittest.main()
