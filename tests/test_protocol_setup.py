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

    def design(self, *replies, request='Make a demo; choose all compatible labware for me'):
        self.model.side_effect = [json.dumps(reply) for reply in replies]
        with patch.dict(os.environ, {'BIOBOT_DEVICE': 'Test instrument'}), contextlib.redirect_stdout(io.StringIO()):
            return self.env['design_protocol'](request, ['Official compatible hardware documentation'],
                                               self.index, {'name': 'Test instrument'},
                                               max_attempts=len(replies), positions=['1', '2'])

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
                   consolidated_query='Request', chunks=[], index=self.index, handler_config={},
                   deck_positions=lambda _: [], chat_history=[], SetupClarification=SetupClarification,
                   json=json, sys=sys)
        output = io.StringIO()
        with contextlib.redirect_stdout(output), self.assertRaises(SystemExit):
            exec(compile(ast.Module(body=[route], type_ignores=[]), '<route>', 'exec'), env)
        self.assertTrue(output.getvalue().startswith('QUESTIONS:'))
        self.assertNotIn('FORMAT:', output.getvalue())
        self.assertNotIn('FAILED_CODE:', output.getvalue())


if __name__ == '__main__':
    unittest.main()
