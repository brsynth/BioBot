"""Exercise the survey route with inert uploads, without external services."""
import ast
import io
import json
from pathlib import Path
import secrets
import sys
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'biobot'))
from surveys import GENERATED, FAILED


class Fields(dict):
    def get(self, key, default=None, type=None):
        value = super().get(key, default)
        return type(value) if type else value

    def getlist(self, key):
        value = self.get(key, '')
        return value if isinstance(value, list) else [value]


class SurveyUploadTests(unittest.TestCase):
    def setUp(self):
        tree = ast.parse((ROOT / 'biobot/app.py').read_text())
        route = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'survey')
        route.decorator_list = []
        self.answers = {}
        self.task = dict(id='task', user_id=1, assigned_at='assigned', submitted_at=None)
        self.request = types.SimpleNamespace(method='GET', path='/survey', args=Fields(), form=Fields(), files={})
        self.conn = Mock()
        self.submit = Mock()
        self.record = Mock()
        self.flashes = []
        self.tasks = types.SimpleNamespace(lock_user=Mock(), assign=lambda *_:self.task,
                                          submit=self.submit, TaskUnavailable=RuntimeError)
        self.results = types.SimpleNamespace(record_submission=self.record)
        self.seal = lambda value:'encrypted:' + value
        self.open = lambda value:value.removeprefix('encrypted:')
        def execute(conn, query, args):
            user, kind, key, answer = args
            self.assertEqual((user, kind), (1, 'student'))
            self.answers[key] = answer
        self.namespace = dict(request=self.request, session={'user':1, 'survey_csrf':'csrf'}, secrets=secrets,
            json=json, _survey_form=lambda _:json.loads((ROOT/'biobot/survey_task.json').read_text()),
            get_db_connection=lambda:self.conn, _survey_runs=lambda *_:{},
            fetchall_dict=lambda *_:[{'question_id':key,'answer':value} for key,value in self.answers.items()],
            fetchone_dict=Mock(side_effect=AssertionError('Uploads must not be looked up as verified exports')),
            execute=execute, redirect=lambda url:url, render_template=lambda _,**context:context,
            flash=lambda message,*_:self.flashes.append(message), encrypt_message=self.seal, decrypt_message=self.open)
        exec(compile(ast.Module(body=[route], type_ignores=[]), '<survey-route>', 'exec'), self.namespace)

    def route(self, page=1, fields=None, data=None):
        self.request.args = Fields(page=page)
        self.request.method = 'POST' if fields is not None else 'GET'
        self.request.form = Fields(csrf_token='csrf', task_id='task', **(fields or {}))
        self.request.files = {}
        if data is not None:
            uploaded = io.BytesIO(data)
            uploaded.filename = 'robot.py'
            self.request.files['protocol_file'] = uploaded
        with patch.dict(sys.modules, survey_tasks=self.tasks, survey_results=self.results):
            return self.namespace['survey']()

    def upload(self):
        return self.route(fields={'task_request':'Transfer water', 'attempt_outcome':GENERATED}, data=b'print("script")\n')

    def test_attachment_survives_navigation_and_is_retained_in_final_snapshot(self):
        self.assertEqual(self.upload(), '/survey?page=2')
        self.assertTrue(self.answers['protocol_upload'].startswith('encrypted:'))
        selected = self.answers['protocol_run']
        self.assertTrue(selected.startswith('upload:'))
        view = self.route()
        self.assertEqual(view['run_choices'][selected], 'Uploaded file: robot.py')
        self.route(2, {'checks':'Checked volumes', 'revisions':'None'})
        self.route(3, {'ease':'4', 'manual_coding_time':'More time', 'trust':'3', 'features':['Chat','Code export']})
        self.assertEqual(self.route(4, {'code_tested':'No'}), '/survey?done=1')
        self.assertNotIn('protocol_upload', self.submit.call_args.args[2])
        self.assertNotIn('uploaded_run', self.submit.call_args.args[2])
        run = self.submit.call_args.args[3]
        self.assertEqual(self.open(run['code']), 'print("script")\n')
        self.assertEqual(run['format'], 'uploaded text')
        self.assertNotIn('finished', run)
        self.assertNotIn('chat_id', run)
        self.assertEqual(self.record.call_args.args[3], run)

    def test_forged_upload_identifier_is_rejected(self):
        self.assertEqual(self.route(fields={'task_request':'Transfer', 'attempt_outcome':GENERATED,
                                            'protocol_run':'upload:other-user'}), '/survey?page=1')
        self.assertEqual(self.answers['protocol_run'], '')
        self.submit.assert_not_called()

    def test_binary_upload_does_not_unlock_next_page(self):
        result = self.route(fields={'task_request':'Transfer', 'attempt_outcome':GENERATED}, data=b'\x00binary')
        self.assertEqual(result, '/survey?page=1')
        self.assertFalse(self.answers['protocol_upload'])
        self.assertTrue(any('binary' in message for message in self.flashes))

    def test_switching_to_failed_attempt_clears_the_attachment(self):
        self.upload()
        self.assertEqual(self.route(fields={'task_request':'Transfer', 'attempt_outcome':FAILED}), '/survey?page=2')
        self.assertEqual(self.answers['protocol_upload'], '')
        self.assertEqual(self.answers['uploaded_run'], '')
        self.assertEqual(self.answers['protocol_run'], '')
        self.route(2, {'failure_details':'No credits'})
        self.route(3, {'ease':'3', 'manual_coding_time':'I do not have the skills to write it myself', 'features':'Chat'})
        self.route(4, {})
        self.assertIsNone(self.submit.call_args.args[3])
