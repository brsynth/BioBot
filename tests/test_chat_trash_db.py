"""Trash/restore integration checks; BIOBOT_TEST_DB=1 uses isolated temporary schemas."""
import os
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch, Mock
import uuid


@unittest.skipUnless(os.environ.get('BIOBOT_TEST_DB') == '1', 'requires isolated PostgreSQL integration environment')
class ChatTrashTests(unittest.TestCase):
    def test_stop_finishes_replay_while_ai_is_silent_and_old_task_cannot_overwrite_a_new_answer(self):
        from threading import Event
        from concurrent.futures import ThreadPoolExecutor
        import time
        entered,release,finished=Event(),Event(),Event()
        signals=[]
        with self.connection() as conn,conn.cursor() as cursor:
            cursor.execute("UPDATE users SET api_key='test-placeholder' WHERE id=1")
        def prepare(message,*args,**kwargs):
            if message == 'First slow request':
                signals.append(kwargs['stop_event'])
                entered.set()
                try:
                    if not release.wait(5): raise RuntimeError('Test release timed out')
                finally:
                    finished.set()
                return iter(['Late answer that must never appear'])
            return iter(['New answer'])
        requester=self.server.app.test_client()
        with requester.session_transaction() as session:
            session['user']=1;session['encryption_key']='test-key'
        with patch.object(self.server,'decrypt_text',return_value='sk-test'), \
             patch.object(self.server,'process_user_query',side_effect=prepare),ThreadPoolExecutor(max_workers=1) as pool:
            initial=pool.submit(requester.post,'/chat/one/stream',json={'message':'First slow request'},buffered=True)
            try:
                self.assertTrue(entered.wait(2))
                run=next(chat for chat in self.client.get('/chats').json if chat['chat_id']=='one')['run']
                response=self.client.post('/chat/one/stop',json={'run_id':run['id']})
                self.assertTrue(response.json['stopped'])
                self.assertTrue(signals[0].is_set())
                self.assertIn(b'Stopped by the user',initial.result(timeout=2).data)
                self.assertFalse(finished.is_set())  # The provider has not returned yet.
                self.assertEqual(self.client.get('/chat/one').json[-1]['content'],'Stopped by the user.')
                newer=self.client.post('/chat/one/stream',json={'message':'Second request'},buffered=True)
                self.assertIn(b'New answer',newer.data)
                self.assertFalse(self.client.post('/chat/one/stop',json={'run_id':run['id']}).json['stopped'])
            finally:
                release.set()
            self.assertTrue(finished.wait(2))
            deadline=time.monotonic()+2
            while run['id'] in self.server._chat_stops and time.monotonic()<deadline:
                time.sleep(.01)
            self.assertNotIn(run['id'],self.server._chat_stops)
        answers=[message['content'] for message in self.client.get('/chat/one').json]
        self.assertNotIn('Late answer that must never appear',answers)
        self.assertEqual(answers.count('Stopped by the user.'),1)
        self.assertEqual(answers[-1],'New answer')
        current=next(chat for chat in self.client.get('/chats').json if chat['chat_id']=='one')['run']
        self.assertNotEqual(current['id'],run['id'])
        self.assertEqual(current['status'],'done')

    def test_stop_is_owner_only_and_old_run_requests_do_not_cancel_the_current_run(self):
        from threading import Event
        run_id=str(uuid.uuid4());stop=Event()
        with self.connection() as conn,conn.cursor() as cursor:
            cursor.execute("INSERT INTO chat_runs(chat_id,id,user_id) VALUES('one',%s,1)",(run_id,))
        self.server._chat_stops[run_id]=stop
        self.addCleanup(self.server._chat_stops.pop,run_id,None)
        self.assertFalse(self.client.post('/chat/one/stop',json={'run_id':str(uuid.uuid4())}).json['stopped'])
        self.assertFalse(stop.is_set())
        with self.client.session_transaction() as session: session['user']=2
        self.assertEqual(self.client.post('/chat/one/stop',json={'run_id':run_id}).status_code,404)
        self.assertFalse(stop.is_set())
        with self.client.session_transaction() as session: session.clear()
        self.assertEqual(self.client.post('/chat/one/stop').status_code,403)

    def regeneration_fixture(self):
        import json
        question = '__QUESTIONS__:' + json.dumps({'questions': [{'id': 'reservoir', 'question': 'Which reservoir?'}]})
        answer = "[PROTOCOL_PARAMS]\nWhich reservoir? Don't know — choose a documented default."
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("UPDATE users SET api_key='test-placeholder' WHERE id=1")
            cursor.execute("SELECT id FROM chat_history WHERE chat_id='one' AND role='user' ORDER BY id LIMIT 1")
            original = cursor.fetchone()[0]
            for role, content in [('assistant', question), ('user', answer), ('assistant', 'Previous failed response'),
                                  ('user', 'An unrelated later request'), ('assistant', question),
                                  ('user', '[PROTOCOL_PARAMS] A different reservoir for the unrelated request')]:
                cursor.execute("INSERT INTO chat_history(chat_id,user_id,role,content) VALUES('one',1,%s,%s)",
                               (role,self.server.encrypt_message(content)))
        return original, answer

    def test_regeneration_of_unchanged_prompt_discards_its_answers_and_later_requests(self):
        original, answer = self.regeneration_fixture()
        with patch.object(self.server,'decrypt_text',return_value='sk-test'), \
             patch.object(self.server,'process_user_query',return_value=iter(['Regenerated from the original request.'])) as generate:
            response = self.client.post('/chat/one/stream',json={'message':'Original request','message_id':original},buffered=True)
        self.assertEqual(response.status_code,200)
        self.assertNotIn('Using your saved questionnaire answers',response.get_data(as_text=True))
        self.assertEqual(generate.call_args.args[0],'Original request')
        contents = [message['content'] for message in generate.call_args.args[1]]
        self.assertIn('Original request',contents)
        self.assertNotIn(answer,contents)
        self.assertFalse(any(content.startswith('[PROTOCOL_PARAMS]') or content.startswith('__QUESTIONS__:') for content in contents))
        self.assertNotIn('An unrelated later request',contents)
        self.assertNotIn('Previous failed response',contents)
        saved = [message['content'] for message in self.client.get('/chat/one').json]
        self.assertNotIn(answer,saved)
        self.assertEqual(saved[-1],'Regenerated from the original request.')

    def test_changing_the_prompt_discards_answers_to_the_previous_request(self):
        original, answer = self.regeneration_fixture()
        with patch.object(self.server,'decrypt_text',return_value='sk-test'), \
             patch.object(self.server,'process_user_query',return_value=iter(['Response to changed request.'])) as generate:
            response = self.client.post('/chat/one/stream',json={'message':'Different experimental request','message_id':original},buffered=True)
        self.assertEqual(response.status_code,200)
        self.assertEqual(generate.call_args.args[0],'Different experimental request')
        self.assertNotIn(answer,[message['content'] for message in generate.call_args.args[1]])
        self.assertNotIn(answer,[message['content'] for message in self.client.get('/chat/one').json])

    def setUp(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'biobot'))
        import config
        import app as server
        import deck_library as library
        import device_catalog
        self.library = library
        self.config, self.server = config, server
        self.connect = config.get_db_connection
        self.schema = 'test_trash_' + uuid.uuid4().hex
        conn = self.connect()
        with conn, conn.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{self.schema}"')
        conn.close()
        self.addCleanup(self.drop_schema)
        for module in (config, server, library, device_catalog):
            patcher = patch.object(module, 'get_db_connection', side_effect=self.connection)
            patcher.start()
            self.addCleanup(patcher.stop)
        config.init_db()
        conn = self.connection()
        with conn, conn.cursor() as cursor:
            cursor.execute("UPDATE device_catalog_build SET status='complete',discovery_done=TRUE WHERE id=1")
            cursor.execute("INSERT INTO users (id, first_name) VALUES (1, 'First'), (2, 'Second')")
            cursor.executemany('INSERT INTO chat_names (chat_id, user_id, name) VALUES (%s, %s, %s)', [
                ('one', 1, server.encrypt_message('First chat')),
                ('two', 1, server.encrypt_message('Second chat')),
                ('foreign', 2, server.encrypt_message('Other user')),
            ])
            cursor.executemany('INSERT INTO chat_history (chat_id, user_id, role, content) VALUES (%s, 1, %s, %s)', [
                ('one', 'user', server.encrypt_message('Original request')),
                ('one', 'assistant', server.encrypt_message('Original response')),
            ])
        conn.close()
        self.client = server.app.test_client()
        with self.client.session_transaction() as session:
            session['user'] = 1
            session['encryption_key'] = 'test-key'

    def connection(self):
        conn = self.connect()
        with conn.cursor() as cursor:
            cursor.execute(f'SET search_path TO "{self.schema}"')
        return conn

    def drop_schema(self):
        conn = self.connect()
        with conn, conn.cursor() as cursor:
            cursor.execute(f'DROP SCHEMA "{self.schema}" CASCADE')
        conn.close()

    def ids(self, path):
        return {item['chat_id'] for item in self.client.get(path).get_json()}

    def test_restart_recovery_preserves_live_tasks_and_reports_only_interrupted_ones(self):
        run_id = str(uuid.uuid4())
        conn = self.connection()
        with conn, conn.cursor() as cursor:
            cursor.execute("INSERT INTO chat_history(user_id,chat_id,role,content) VALUES(1,'one','user',%s) RETURNING id",
                           (self.server.encrypt_message('Generate a demo'),))
            message_id = cursor.fetchone()[0]
            cursor.execute("INSERT INTO chat_runs(chat_id,id,user_id,message_id) VALUES('one',%s,1,%s)", (run_id,message_id))
        conn.close()
        self.server.recover_interrupted_chat_runs(1)
        def status():
            conn=self.connection()
            with conn,conn.cursor() as cursor:
                cursor.execute("SELECT status FROM chat_runs WHERE chat_id='one'")
                value=cursor.fetchone()[0]
            conn.close();return value
        self.assertEqual(status(),'running')
        owner = self.connection()
        try:
            with owner,owner.cursor() as cursor:
                cursor.execute('SELECT pg_advisory_lock(hashtextextended(%s,0))',('chat-run:'+run_id,))
                cursor.execute("UPDATE chat_runs SET updated_at=NOW()-INTERVAL '1 hour' WHERE chat_id='one'")
            self.server.recover_interrupted_chat_runs(1)
            self.assertEqual(status(),'running')
        finally:
            owner.close()
        self.server.recover_interrupted_chat_runs(2)
        self.assertEqual(status(),'running')
        self.server.recover_interrupted_chat_runs(1)
        self.assertEqual(status(),'error')
        messages=self.client.get('/chat/one').json
        self.assertIn('server restart',messages[-1]['content'])
        wire=self.client.get('/chat/one/stream',buffered=True).data
        self.assertIn(b'__FAILED_CODE__:',wire)
        self.assertIn(b'server restart',wire)

    def test_move_to_trash_preserves_messages_and_restore_returns_original_chat(self):
        page = self.client.get('/')
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'id="trash-list"', page.data)
        self.assertNotIn(b'id="delete-modal"', page.data)
        before = self.client.get('/chat/one').get_json()
        self.assertEqual(self.client.delete('/chat/one').status_code, 200)
        self.assertEqual(self.ids('/chats'), {'two'})
        self.assertEqual(self.ids('/chats?trashed=1'), {'one'})
        self.assertEqual(self.client.get('/chat/one').status_code, 404)
        self.assertEqual(self.client.post('/chat/one/stream', json={'message': 'New request'}).status_code, 404)
        self.assertEqual(self.client.post('/chat/one', json={'message': 'New request'}).status_code, 404)
        self.assertEqual(self.client.post('/chat/one/restore').status_code, 200)
        self.assertEqual(self.ids('/chats'), {'one', 'two'})
        self.assertEqual(self.ids('/chats?trashed=1'), set())
        self.assertEqual(self.client.get('/chat/one').get_json(), before)

    def test_user_cannot_trash_restore_or_read_another_users_chat(self):
        self.assertEqual(self.client.delete('/chat/foreign').status_code, 404)
        self.assertEqual(self.client.post('/chat/foreign/restore').status_code, 404)
        self.assertEqual(self.client.get('/chat/foreign').status_code, 404)
        self.assertEqual(self.ids('/chats?trashed=1'), set())
        with self.client.session_transaction() as session:
            session.clear()
        self.assertEqual(self.client.delete('/chat/one').status_code, 403)
        self.assertEqual(self.client.post('/chat/one/restore').status_code, 403)
        self.assertEqual(self.client.get('/chats?trashed=1').status_code, 403)

    def test_repeated_trash_and_schema_migration_keep_messages_restorable(self):
        self.assertEqual(self.client.delete('/chat/one').status_code, 200)
        self.assertEqual(self.client.delete('/chat/one').status_code, 200)
        self.config.init_db()
        self.assertEqual(self.ids('/chats?trashed=1'), {'one'})
        self.assertEqual(self.client.post('/chat/one/restore').status_code, 200)
        self.assertEqual(len(self.client.get('/chat/one').get_json()), 2)

    def test_response_finishing_after_trashing_is_not_appended(self):
        conn = self.connection()
        with conn, conn.cursor() as cursor:
            cursor.execute("UPDATE users SET api_key = 'test-placeholder' WHERE id = 1")
        conn.close()

        def response(*args, **kwargs):
            conn = self.connection()
            with conn, conn.cursor() as cursor:
                cursor.execute("UPDATE chat_names SET deleted_at = NOW() WHERE chat_id = 'one'")
            conn.close()
            yield 'Late assistant response'

        with patch.object(self.server, 'decrypt_text', return_value='sk-test'), patch.object(self.server, 'process_user_query', side_effect=response):
            result = self.client.post('/chat/one/stream', json={'message': 'Generate a protocol'}, buffered=True)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.ids('/chats?trashed=1'), {'one'})
        self.client.post('/chat/one/restore')
        messages = self.client.get('/chat/one').get_json()
        self.assertNotIn('Late assistant response', [message['content'] for message in messages])
        self.assertEqual(len(messages), 3)

    def test_feasibility_explanation_preserves_text_format_in_stream_and_history(self):
        conn = self.connection()
        with conn, conn.cursor() as cursor:
            cursor.execute("UPDATE users SET api_key = 'test-placeholder' WHERE id = 1")
        conn.close()
        for output_format in ('text', 'python'):
            content = 'Specify compatible plates.' if output_format == 'text' else 'print("demo")'
            def response(*args, **kwargs):
                yield '__RAG_STATUS__:Checking feasibility...'
                yield '__FORMAT__:' + output_format + '\n' + content
            with patch.object(self.server, 'decrypt_text', return_value='sk-test'), patch.object(self.server, 'process_user_query', side_effect=response), patch.object(self.library, 'get_deck', return_value={}):
                result = self.client.post('/chat/one/stream', json={'message': 'Make a demo'}, buffered=True)
            self.assertIn(('__STATUS__:__FORMAT__:' + output_format + '\n').encode(), result.data)
            self.assertIn(content.encode(), result.data)
            messages = self.client.get('/chat/one').get_json()
            expected = content if output_format == 'text' else 'Your protocol, deck and playback are ready.\n\n```python\n' + content + '\n```'
            self.assertEqual(messages[-1]['content'], expected)

    def test_feasibility_notice_is_visible_but_excluded_from_deck_input(self):
        conn = self.connection()
        with conn, conn.cursor() as cursor:
            cursor.execute("UPDATE users SET api_key='test-placeholder' WHERE id=1")
        conn.close()
        notice = 'Protocol feasibility notice\nUsing a documented default.'
        code = json.dumps({'device': 'Robot', 'program': []})
        with patch.object(self.server, 'decrypt_text', return_value='sk-test'), \
             patch.object(self.server, 'process_user_query', return_value=iter([
                 '__RAG_STATUS__:__NOTICE__:' + json.dumps(notice), '__FORMAT__:json\n' + code])), \
             patch.object(self.library, 'get_deck', return_value={}) as deck:
            result = self.client.post('/chat/one/stream', json={'message': 'Generate a protocol'}, buffered=True)
        self.assertEqual(json.loads(deck.call_args.args[0]), json.loads(code))
        self.assertIn(b'__STATUS__:__NOTICE__:', result.data)
        self.assertNotIn(b'reconnecting', result.data)
        saved = self.client.get('/chat/one').json[-1]['content']
        self.assertIn(notice, saved)
        self.assertIn('Your protocol, deck and playback are ready.', saved)
        self.assertIn('```json\n' + code + '\n```', saved)

    def test_feasibility_rejection_is_not_marked_as_a_completed_protocol(self):
        conn = self.connection()
        with conn, conn.cursor() as cursor:
            cursor.execute("UPDATE users SET api_key='test-placeholder' WHERE id=1")
        conn.close()
        with patch.object(self.server,'decrypt_text',return_value='sk-test'), \
             patch.object(self.server,'process_user_query',return_value=iter([
                 '__FORMAT__:text\n__FAILED_CODE__:A documented constraint prevents this operation.'])), \
             patch.object(self.library,'get_deck') as deck:
            result = self.client.post('/chat/one/stream',json={'message':'Generate a protocol'},buffered=True)
        self.assertIn(b'__FAILED_CODE__:',result.data)
        deck.assert_not_called()
        chat = next(chat for chat in self.client.get('/chats').json if chat['chat_id']=='one')
        self.assertEqual(chat['run']['status'],'error')
        self.assertEqual(self.client.get('/chat/one').json[-1]['content'],'A documented constraint prevents this operation.')

    def test_persistent_timeout_retries_then_reports_service_failure(self):
        conn = self.connection()
        with conn, conn.cursor() as cursor:
            cursor.execute("UPDATE users SET api_key = 'test-placeholder' WHERE id = 1")
        conn.close()

        def timeout(*args, **kwargs):
            yield '__RAG_STATUS__:Indexing documentation...'
            raise RuntimeError('Protocol preparation timed out. Please retry your request.')

        with patch.object(self.server, 'decrypt_text', return_value='sk-test'), patch.object(self.server, 'process_user_query', side_effect=timeout) as prepare:
            result = self.client.post('/chat/one/stream', json={'message': 'Generate a protocol'}, buffered=True)
        self.assertIn(b'__FAILED_CODE__:', result.data)
        self.assertIn(b'AI service did not respond', result.data)
        self.assertEqual(prepare.call_count,3)
        messages = self.client.get('/chat/one').get_json()
        self.assertEqual(messages[-1]['role'], 'assistant')
        self.assertIn('AI service did not respond', messages[-1]['content'])
        self.assertNotIn('```', messages[-1]['content'])

    def test_retry_does_not_repeat_a_partial_answer_or_budget_rejection_and_remains_cancellable(self):
        stop=Mock();stop.is_set.return_value=False;stop.wait.return_value=False
        def partial():
            yield 'Part of an answer'
            raise TimeoutError('Request timed out')
        operation=Mock(side_effect=partial)
        reply=self.server._retry_preparation(operation,stop,streaming=True)
        self.assertEqual(next(reply),'Part of an answer')
        with self.assertRaises(TimeoutError):next(reply)
        operation.assert_called_once();stop.wait.assert_not_called()
        operation=Mock(side_effect=self.server.BudgetError('Daily allowance used'))
        with self.assertRaises(self.server.BudgetError):list(self.server._retry_preparation(operation,stop))
        operation.assert_called_once()
        operation=Mock(side_effect=TimeoutError('Request timed out'));stop.wait.return_value=True
        reply=self.server._retry_preparation(operation,stop)
        self.assertTrue(next(reply).startswith('__RAG_STATUS__:'))
        with self.assertRaisesRegex(RuntimeError,'Stopped by the user'):next(reply)
        operation.assert_called_once()

    def test_transient_generation_timeout_retries_without_an_error_answer(self):
        with self.connection() as conn,conn.cursor() as cursor:
            cursor.execute("UPDATE users SET api_key='test-placeholder' WHERE id=1")
        attempts=0
        def prepare(*args,**kwargs):
            nonlocal attempts
            attempts+=1
            if attempts==1:
                yield '__RAG_STATUS__:Preparing documentation'
                raise TimeoutError('Request timed out')
            yield '__FORMAT__:python\nprint("demo")'
        with patch.object(self.server,'decrypt_text',return_value='sk-test'), \
             patch.object(self.server,'process_user_query',side_effect=prepare), \
             patch.object(self.library,'get_deck',return_value={'platform':'Device'}) as deck:
            result=self.client.post('/chat/one/stream',json={'message':'Make a demo'},buffered=True)
        self.assertEqual(attempts,2);deck.assert_called_once()
        self.assertNotIn(b'__FAILED_CODE__:',result.data)
        self.assertIn(b'reconnecting to the AI service',result.data)
        self.assertIn(b'print("demo")',result.data)
        answer=self.client.get('/chat/one').json[-1]['content']
        self.assertIn('print("demo")',answer)
        self.assertNotIn('reconnecting',answer)
        self.assertNotIn('timed out',answer)
        chat=next(chat for chat in self.client.get('/chats').json if chat['chat_id']=='one')
        self.assertEqual(chat['run']['status'],'done')

    def test_deck_timeout_retries_the_deck_without_regenerating_protocol(self):
        with self.connection() as conn,conn.cursor() as cursor:
            cursor.execute("UPDATE users SET api_key='test-placeholder' WHERE id=1")
        with patch.object(self.server,'decrypt_text',return_value='sk-test'), \
             patch.object(self.server,'process_user_query',return_value=iter(['__FORMAT__:python\nprint("demo")'])) as prepare, \
             patch.object(self.library,'get_deck',side_effect=[TimeoutError('Request timed out'),{'platform':'Device'}]) as deck:
            result=self.client.post('/chat/one/stream',json={'message':'Make a demo'},buffered=True)
        prepare.assert_called_once();self.assertEqual(deck.call_count,2)
        self.assertNotIn(b'__FAILED_CODE__:',result.data)
        self.assertIn('print("demo")',self.client.get('/chat/one').json[-1]['content'])

    def test_refresh_reconnects_without_restarting_generation_or_losing_the_answer(self):
        from threading import Event
        release = Event()
        conn = self.connection()
        with conn, conn.cursor() as cursor:
            cursor.execute("UPDATE users SET api_key = 'test-placeholder' WHERE id = 1")
        conn.close()

        def response(*args, **kwargs):
            yield '__RAG_STATUS__:Preparing protocol...'
            if not release.wait(5):
                raise RuntimeError('Test release timed out')
            yield 'complete protocol'

        with patch.object(self.server, 'decrypt_text', return_value='sk-test'), patch.object(self.server, 'process_user_query', side_effect=response) as generate:
            initial = self.client.post('/chat/one/stream', json={'message': 'Generate a protocol'}, buffered=False)
            self.assertIn(b'Preparing protocol', next(iter(initial.response)))
            initial.close()  # The browser disappears while generation is still working.
            running = next(chat for chat in self.client.get('/chats').get_json() if chat['chat_id'] == 'one')
            self.assertEqual(running['run']['status'], 'running')
            self.assertEqual(self.client.post('/chat/one/stream', json={'message':'Duplicate'}).status_code, 409)
            with self.client.session_transaction() as session:
                session["user"] = 2
            self.assertEqual(self.client.get('/chat/one/stream').status_code, 404)
            with self.client.session_transaction() as session:
                session["user"] = 1
            release.set()
            replay = self.client.get('/chat/one/stream', buffered=True)
            self.assertIn(b'Preparing protocol', replay.data)
            self.assertIn(b'complete protocol', replay.data)
            self.assertEqual(generate.call_count, 1)
        messages = self.client.get('/chat/one').get_json()
        self.assertEqual(sum('complete protocol' in message['content'] for message in messages), 1)
        completed = next(chat for chat in self.client.get('/chats').get_json() if chat['chat_id'] == 'one')
        self.assertEqual(completed['run']['status'], 'done')
        self.assertFalse(completed['run']['seen'])
        self.client.post('/chat/one/read')
        completed = next(chat for chat in self.client.get('/chats').get_json() if chat['chat_id'] == 'one')
        self.assertTrue(completed['run']['seen'])

    def test_applied_deck_code_survives_reload_and_reopening(self):
        original = 'load original plate'
        updated = 'load original plate\nload added plate'
        content = 'Protocol:\n```text\n' + original + '\n```\nNotes:\n```text\nkeep this block\n```'
        conn = self.connection()
        with conn, conn.cursor() as cursor:
            cursor.execute("UPDATE chat_history SET content = %s WHERE chat_id = 'one' AND role = 'assistant'", (self.server.encrypt_message(content),))
        conn.close()
        state = {'positions': [{'id': 'new', 'labware': 'added plate'}]}
        with patch('deck_visualizer.update_code_from_changes', return_value=updated), \
             patch.object(self.library, 'get_deck', return_value=state) as deck:
            result = self.client.post('/deck/update', json={'chat_id': 'one', 'code': original,
                'changes': [{'type': 'add_labware', 'slot': 'new', 'new': 'added plate'}]})
            self.assertEqual(result.status_code, 200)
            saved = self.client.get('/chat/one').get_json()[-1]['content']
            self.assertEqual(saved, content.replace(original, updated))
            reopened = self.client.post('/deck/visualize', json={'chat_id': 'one', 'code': updated})
            self.assertEqual(reopened.get_json(), state)
            self.assertEqual(deck.call_args.args[0], updated)

    def test_legacy_unsaved_deck_edits_are_saved_as_a_new_version(self):
        self.server._save_deck_protocol('one', 1, 'unsaved previous version', 'updated file')
        messages = self.client.get('/chat/one').get_json()
        self.assertEqual(messages[-2]['content'], 'Original response')
        self.assertEqual(messages[-1]['content'], '```\nupdated file\n```')

    def test_deck_changes_are_not_saved_if_rendering_the_updated_file_fails(self):
        with patch('deck_visualizer.update_code_from_changes', return_value='updated file'), \
             patch.object(self.library, 'get_deck', side_effect=ValueError('invalid layout')):
            result = self.client.post('/deck/update', json={'chat_id': 'one', 'code': 'original', 'changes': [{}]})
        self.assertEqual(result.status_code, 400)
        self.assertEqual(self.client.get('/chat/one').get_json()[-1]['content'], 'Original response')

    def test_deck_edits_cannot_be_saved_to_another_users_chat_or_trash(self):
        for chat_id in ('foreign', 'missing'):
            with self.assertRaisesRegex(ValueError, 'Chat not found'):
                self.server._save_deck_protocol(chat_id, 1, 'old', 'new')
        self.client.delete('/chat/one')
        with self.assertRaisesRegex(ValueError, 'Chat not found'):
            self.server._save_deck_protocol('one', 1, 'old', 'new')

    def test_hardware_catalog_is_persisted_and_reused_per_robot_and_hardware_type(self):
        catalog = {'categories': [{'name': 'Plates', 'items': [{'id': 'plate_api', 'name': 'Plate'}]}]}
        with patch('deck_visualizer.get_catalog', return_value=catalog) as generate:
            self.assertEqual(self.library.get_hardware_catalog('Robot XYZ', api_key='test'), catalog)
            self.assertEqual(self.library.get_hardware_catalog('robot-xyz', api_key='another'), catalog)
            self.assertEqual(generate.call_count, 1)
            self.library.get_hardware_catalog('Robot XYZ', 'instrument', api_key='test')
            self.assertEqual(generate.call_count, 2)

    def test_failed_catalog_lookup_does_not_poison_the_persistent_cache(self):
        catalog = {'categories': [{'name': 'Plates', 'items': []}]}
        with patch('deck_visualizer.get_catalog', side_effect=[RuntimeError('timeout'), catalog]) as generate:
            with self.assertRaisesRegex(RuntimeError, 'timeout'):
                self.library.get_hardware_catalog('Robot XYZ', api_key='test')
            self.assertEqual(self.library.get_hardware_catalog('Robot XYZ', api_key='test'), catalog)
            self.assertEqual(generate.call_count, 2)

    def test_legacy_catalog_gets_well_geometry_once_then_reuses_it(self):
        import json
        legacy = {'categories': [{'name': 'Plates', 'items': [{'id': 'plate_api', 'name': 'Plate'}]}]}
        conn = self.connection()
        with conn, conn.cursor() as cursor:
            cursor.execute("INSERT INTO deck_catalogs (platform_key,position_type,catalog) VALUES (%s,%s,%s::jsonb)",
                           ('robotxyz', 'labware', json.dumps(legacy)))
        conn.close()
        updated = {'categories': [{'name': 'Plates', 'items': [{'id': 'plate_api', 'name': 'Plate', 'type': 'plate', 'well_count': 96, 'well_rows': 8, 'well_columns': 12}]}]}
        with patch('deck_visualizer.get_catalog', return_value=updated) as generate:
            catalog = self.library.get_hardware_catalog('Robot XYZ', api_key='test')
            self.assertEqual(catalog['categories'][0]['items'][0]['well_rows'], 8)
            self.assertEqual(self.library.get_hardware_catalog('Robot XYZ', api_key='test'), catalog)
            generate.assert_called_once()


    def test_deck_preparation_failure_is_not_a_completed_task(self):
        conn = self.connection()
        with conn, conn.cursor() as cursor:
            cursor.execute("UPDATE users SET api_key = 'test-placeholder' WHERE id = 1")
        conn.close()
        with patch.object(self.server, 'decrypt_text', return_value='sk-test'), \
             patch.object(self.server, 'process_user_query', return_value=iter(['__FORMAT__:json\n{}'])), \
             patch.object(self.library, 'get_deck', side_effect=RuntimeError('Deck preparation failed.')):
            response=self.client.post('/chat/one/stream',json={'message':'Demo'},buffered=True)
        self.assertIn(b'__FAILED_CODE__:',response.data)
        chat=next(chat for chat in self.client.get('/chats').get_json() if chat['chat_id']=='one')
        self.assertEqual(chat['run']['status'],'error')
        saved=self.client.get('/chat/one').get_json()[-1]['content']
        self.assertIn('Deck preparation failed',saved)
        self.assertNotIn('playback are ready',saved)

    def test_protocol_prompt_is_saved_while_its_device_prepares(self):
        from threading import Event
        release=Event()
        conn=self.connection()
        with conn,conn.cursor() as cursor:
            cursor.execute("UPDATE users SET api_key='test-placeholder' WHERE id=1")
            cursor.execute("INSERT INTO device_catalog_jobs(lookup_key,requested_name,status) VALUES ('new-device','Maker Model7','building')")
            cursor.execute("UPDATE chat_names SET device_name='Maker Model7',device_job='new-device' WHERE chat_id='one'")
        conn.close()
        def ready(key):
            if not release.wait(5):raise RuntimeError('Test release timed out')
            return {'catalog_job':key,'status':'ready','name':'Maker Model7','device_id':'model7'}
        with patch.object(self.server,'decrypt_text',return_value='sk-test'), \
             patch('device_catalog.request_device',return_value={'catalog_job':'new-device','status':'building','message':'Preparing the selected device…'}), \
             patch('device_catalog.job_status',side_effect=ready), \
             patch.object(self.server,'process_user_query',return_value=iter(['Protocol answer'])) as generate:
            try:
                response=self.client.post('/chat/one/stream',json={'message':'Prepare a dilution'},buffered=False)
                self.assertIn('Prepare a dilution',[item['content'] for item in self.client.get('/chat/one').get_json()])
                generate.assert_not_called()
            finally:
                release.set()
            self.assertIn('Protocol answer',response.get_data(as_text=True))
            generate.assert_called_once()

    def test_task_stays_running_until_deck_and_playback_are_ready(self):
        from threading import Event
        preparing, release = Event(), Event()
        conn = self.connection()
        with conn, conn.cursor() as cursor:
            cursor.execute("UPDATE users SET api_key = 'test-placeholder' WHERE id = 1")
        conn.close()
        def prepare(*args, **kwargs):
            preparing.set()
            if not release.wait(5):
                raise RuntimeError('Test release timed out')
            return {'steps':[], '_parameters_pending':False, '_playback_pending':False}
        with patch.object(self.server, 'decrypt_text', return_value='sk-test'), \
             patch.object(self.server, 'process_user_query', return_value=iter(['__FORMAT__:python\nprint("demo")'])), \
             patch.object(self.library, 'get_deck', side_effect=prepare) as deck:
            try:
                response=self.client.post('/chat/one/stream', json={'message':'Make a demo'}, buffered=False)
                self.assertTrue(preparing.wait(3))
                chat=next(chat for chat in self.client.get('/chats').get_json() if chat['chat_id']=='one')
                self.assertEqual(chat['run']['status'],'running')
                self.assertFalse(chat['run']['seen'])
            finally:
                release.set()
            wire=response.get_data(as_text=True)
            self.assertIn('Preparing deck and playback',wire)
            self.assertIn('print("demo")',wire)
            self.assertTrue(deck.call_args.kwargs['refresh_parameters'])
        chat=next(chat for chat in self.client.get('/chats').get_json() if chat['chat_id']=='one')
        self.assertEqual(chat['run']['status'],'done')

if __name__ == '__main__':
    unittest.main()
