"""Current deck and protocol survive request consolidation, without external services."""
import ast
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'biobot'))
from workspace_context import DECK_MESSAGE, PROTOCOL_MESSAGE, WORKSPACE_GUIDANCE, current_workspace_context


class WorkspaceContextTests(unittest.TestCase):
    def test_latest_workspace_replaces_older_versions_without_losing_labware(self):
        plate = {'positions': [{'id': '2', 'labware': {'name': 'reservoir', 'wells': {'A1': {'volume_ul': 100}}}}]}
        latest = DECK_MESSAGE + ' ' + json.dumps(plate)
        protocol = PROTOCOL_MESSAGE + '\n' + json.dumps({'program': [], 'parameters': {'volume': 15}})
        history = [{'role': 'assistant', 'content': DECK_MESSAGE + ' old deck'},
                   {'role': 'assistant', 'content': PROTOCOL_MESSAGE + ' old code'},
                   {'role': 'assistant', 'content': protocol},
                   {'role': 'assistant', 'content': latest},
                   {'role': 'user', 'content': DECK_MESSAGE + ' unrelated user text'}]
        context = current_workspace_context(history)
        self.assertIn(latest, context)
        self.assertIn(protocol, context)
        self.assertNotIn('old deck', context)
        self.assertNotIn('old code', context)
        self.assertNotIn('unrelated user text', context)

    def test_request_design_receives_the_full_workspace_after_summarization(self):
        tree = ast.parse((ROOT / 'biobot/main_rag.py').read_text())
        # Execute the real consolidation block with its service calls replaced.
        block = next(node for node in tree.body if isinstance(node, ast.If)
                     and isinstance(node.test, ast.Name) and node.test.id == 'export_mode')
        deck = DECK_MESSAGE + ' ' + json.dumps({'positions': [{'id': '3', 'labware': 'reservoir'}]})
        code = PROTOCOL_MESSAGE + '\n' + '{"program":[],"parameters":{"volume":15}}'
        namespace = dict(export_mode=False, user_query='Move the reservoir',
                         chat_history=[{'role': 'assistant', 'content': item} for item in (deck, code)],
                         user_api_key='test', consolidate_request=Mock(return_value='Move reservoir to position 3'),
                         current_workspace_context=current_workspace_context, WORKSPACE_GUIDANCE=WORKSPACE_GUIDANCE,
                         check_feasibility=Mock(return_value=None), print=lambda *a, **k: None)
        exec(compile(ast.Module(body=[block], type_ignores=[]), '<consolidation>', 'exec'), namespace)
        request = namespace['check_feasibility'].call_args.args[0]
        self.assertIn(deck, request)
        self.assertIn(code, request)
        self.assertIn('Move reservoir to position 3', request)

    def test_absent_workspace_does_not_invent_one(self):
        self.assertEqual(current_workspace_context([{'role': 'user', 'content': 'Help me'}]), '')


if __name__ == '__main__':
    unittest.main()
