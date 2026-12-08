"""Survey completion, private downloads and first-use timestamps in isolated schemas."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_catalog_admin_db as fixtures


@unittest.skipUnless(os.environ.get('BIOBOT_TEST_DB') == '1', 'requires isolated PostgreSQL')
class SurveyResultsTests(unittest.TestCase):
    connection = fixtures.CatalogAdminTests.connection
    drop_schema = fixtures.CatalogAdminTests.drop_schema
    login = fixtures.CatalogAdminTests.login

    def setUp(self):
        fixtures.CatalogAdminTests.setUp(self)
        docs = patch('documentation_index.prepared_devices',return_value={'Opentrons OT-2','other'})
        self.prepared_devices = docs.start()
        self.addCleanup(docs.stop)
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute('''INSERT INTO device_catalog_jobs(lookup_key,requested_name,device_name,device_id,status,profile)
                VALUES('surveyhandler','Opentrons OT-2','Opentrons OT-2','survey_handler','ready',%s)''',
                (json.dumps({'programmable':True,'categories':['Liquid handling'],
                    'features':['Single-channel pipetting with disposable tips']}),))
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.form = {'title':'Test survey', 'pages':[
            {'title':'About you','questions':[{'id':'role','type':'text','text':'Your role?'}]},
            {'title':'Experience','questions':[
                {'id':'tested','type':'choice','text':'Tested code?','options':['Yes','No']},
                {'id':'device','type':'text','text':'Which device?','unless':{'tested':'No'}},
                {'id':'comments','type':'text','text':'Comments?','optional':True}]}]}
        path = Path(temporary.name)/'survey.json'
        path.write_text(json.dumps(self.form))
        p = patch.object(self.server,'SURVEY_PATH',path)
        p.start(); self.addCleanup(p.stop)
        self.server._exports.clear()

    def milestones(self, user=2):
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute('''SELECT survey_submitted_at, first_protocol_generated_at,
                first_protocol_downloaded_at, first_protocol_saved_at
                FROM user_survey_milestones WHERE user_id=%s''',(user,))
            row=cursor.fetchone()
        return row or (None,None,None,None)

    def export(self, user=2):
        protocol='test source protocol'
        digest=self.server._protocol_hash(protocol)
        self.server._save_export(user,digest,{'protocol':protocol,'code':"print('exported')",'format':'python'})
        return digest

    def save(self):
        response=self.client.post('/protocols',json={'name':'Study protocol','code':"print('saved')",'device':'Maker Model7'})
        self.assertEqual(response.status_code,201)
        return response.json['id']

    def task(self):
        page = self.client.get('/survey')
        self.assertEqual(page.status_code, 200)
        import re
        return re.search(rb'name="task_id" value="([^"]+)"', page.data)[1].decode()

    def survey_post(self, page, data=None, task_id=None):
        task_id = task_id or self.task()
        with self.client.session_transaction() as session:
            token = session['survey_csrf']
        return self.client.post(f'/survey?page={page}', data={**(data or {}), 'task_id':task_id, 'csrf_token':token})

    def submit_survey(self, digest=None, failed=False):
        from surveys import GENERATED, FAILED
        first=self.survey_post(1, {'task_request':'I checked final well volumes and both source totals.',
            'attempt_outcome':FAILED if failed else GENERATED, 'protocol_run':digest or ''})
        self.assertEqual(first.location,'/survey?page=2')
        self.assertEqual(self.survey_post(2, {'checks':'I checked final volumes.',
            'revisions':'None','failure_details':'The service timed out.'}).location,'/survey?page=3')
        self.assertEqual(self.survey_post(3, {'ease':'4','manual_coding_time':'More time','trust':'3','features':'Chat'}).location,'/survey?page=4')
        final=self.survey_post(4, {'code_tested':'No','comments':'My feedback'})
        self.assertEqual(final.location,'/survey?done=1')

    def restart(self, task_id):
        with self.client.session_transaction() as session:
            token = session['survey_csrf']
        return self.client.post('/survey/new', data={'task_id':task_id,'csrf_token':token})

    def test_tasks_require_login_are_unique_and_persist_across_visits(self):
        self.login(2)
        first=self.task()
        self.assertEqual(self.task(),first)
        self.login(3)
        other=self.task()
        self.assertNotEqual(first,other)
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute('SELECT task_key,task_text FROM survey_tasks ORDER BY user_id')
            rows=cursor.fetchall()
        self.assertNotEqual(rows[0][0],rows[1][0])
        self.assertNotEqual(rows[0][1],rows[1][1])
        self.login(2)
        self.assertEqual(self.task(),first)
        for path in ('/survey/student','/survey/regular'):
            self.assertEqual(self.client.get(path).location,'/survey')
        page=self.client.get('/survey').data.decode().lower()
        import re
        for word in ('student','teacher','course','oral'):
            self.assertIsNone(re.search(r'\b' + word + r'\b',page))
        self.assertEqual(self.client.get('/survey/unknown').status_code,404)
        with self.client.session_transaction() as session: session.clear()
        from urllib.parse import urlparse, parse_qs
        login=self.client.get('/survey?page=2').location
        self.assertEqual(parse_qs(urlparse(login).query)['next'],['/survey?page=2'])
        self.assertEqual(self.client.get('/survey/runs').status_code,403)

    def test_only_own_scripts_generated_after_assignment_are_accepted_and_snapshot_is_stable(self):
        from surveys import GENERATED
        self.login(2)
        digest=self.export()
        task=self.task()
        self.assertNotIn(digest.encode(),self.client.get('/survey').data)
        reply=self.survey_post(1,{'task_request':'My result','attempt_outcome':GENERATED,'protocol_run':digest})
        self.assertEqual(reply.location,'/survey?page=1')
        self.export(user=1)
        self.assertNotIn(digest.encode(),self.client.get('/survey').data)
        self.export(user=2)
        runs=self.client.get('/survey/runs').json
        self.assertEqual(runs['task_id'],task)
        self.assertIn(digest,runs['runs'])
        self.submit_survey(digest)
        self.assertEqual(self.client.get('/admin/survey/2/run').status_code,403)
        self.server._save_export(2,digest,{'protocol':'test source protocol','code':"print('later version')",'format':'python'})
        self.login(1)
        run=self.client.get('/admin/survey/2/run')
        self.assertEqual(run.json['code'],"print('exported')")
        self.assertEqual(run.headers['Cache-Control'],'no-store')
        user=next(row for row in self.client.get('/admin/survey').json['users'] if row['id']==2)
        self.assertEqual(user['linked_run']['protocol_hash'],digest)
        self.assertEqual(user['tasks'][0]['id'],task)
        self.assertEqual(user['tasks'][0]['answers']['comments'],'My feedback')
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("SELECT code FROM survey_tasks WHERE user_id=2")
            self.assertTrue(cursor.fetchone()[0].startswith('gAAAA'))

    def test_header_link_stays_after_submission_and_reset_preserves_history(self):
        self.login(1)
        old_task=self.task()
        self.assertIn(b'id="header-survey-link"', self.client.get('/admin').data)
        self.survey_post(1,{'task_request':'My result','attempt_outcome':'Tried, but could not generate a device script'})
        self.assertIn(b'id="header-survey-link"',self.client.get('/admin').data)
        self.assertEqual(self.restart(old_task).location,'/survey')
        self.assertEqual(self.task(),old_task)  # Cannot discard an unfinished assignment.
        self.submit_survey(failed=True)
        self.assertIn(b'id="header-survey-link"',self.client.get('/admin').data)
        summary=self.client.get('/survey').data
        self.assertIn(b'Start a new task',summary)
        self.assertIn(b'Edit my answers',summary)
        self.assertIn(b'Start a new task',self.client.get('/survey?done=1').data)
        self.assertEqual(self.client.post('/survey/new',data={'task_id':old_task}).status_code,403)
        self.restart(old_task)
        new_task=self.task()
        self.assertNotEqual(new_task,old_task)
        self.assertIn(b'id="header-survey-link"',self.client.get('/admin').data)
        self.assertNotIn(b'My feedback',self.client.get('/survey?page=4').data)
        user=next(row for row in self.client.get('/admin/survey').json['users'] if row['id']==1)
        self.assertEqual(len(user['tasks']),2)
        previous=next(task for task in user['tasks'] if not task['active'])
        self.assertEqual(previous['answers']['comments'],'My feedback')
        self.assertIsNotNone(previous['submitted_at'])
        stale=self.survey_post(1,{'task_request':'Stale answer'},task_id=old_task)
        self.assertEqual(stale.location,'/survey')
        self.restart(old_task)  # A duplicate restart from another tab does not replace the new task.
        self.assertEqual(self.task(),new_task)

    def test_editing_a_submitted_survey_records_every_version(self):
        self.login(2)
        task=self.task()
        self.submit_survey(failed=True)
        editing=self.client.get('/survey?page=4').data
        self.assertIn(b'editing a survey you already submitted',editing)
        self.assertIn(b'My feedback',editing)
        final=self.survey_post(4,{'code_tested':'No','comments':'Edited feedback'})
        self.assertEqual(final.location,'/survey?done=1')
        self.assertEqual(self.task(),task)
        self.restart(task)
        self.submit_survey(failed=True)
        self.assertEqual(self.client.get('/admin/survey').status_code,403)
        self.login(1)
        user=next(row for row in self.client.get('/admin/survey').json['users'] if row['id']==2)
        history=user['submissions']
        self.assertEqual(len(history),3)
        self.assertEqual([entry['version'] for entry in history],[1,2,1])
        self.assertEqual(history[1]['answers']['comments'],'Edited feedback')
        self.assertEqual(history[2]['answers']['comments'],'My feedback')
        self.assertEqual({entry['task_id'] for entry in history[1:]},{task})

    def test_unfinished_task_gets_generate_code_instructions_without_reassignment(self):
        task = self.task()
        legacy = 'Transfer 20 µL from A1 to B1. Review the deck and generate device code. Use simulation if available; a physical run is not required.'
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute('UPDATE survey_tasks SET task_text=%s WHERE id=%s', (legacy,task))
            cursor.execute('SELECT id,task_key,device_name,assigned_at FROM survey_tasks WHERE id=%s', (task,))
            before = cursor.fetchone()
        self.assertEqual(self.client.get('/survey').status_code,200)
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute('SELECT id,task_key,device_name,assigned_at,task_text FROM survey_tasks WHERE id=%s', (task,))
            after = cursor.fetchone()
        self.assertEqual(after[:4],before)
        self.assertTrue(after[4].startswith('Transfer 20 µL from A1 to B1.'))
        self.assertIn('click "Generate code"',after[4])
        self.assertNotIn('Use simulation if available',after[4])

    def test_new_attempt_keeps_previous_script_snapshot_and_rejects_old_scripts(self):
        self.login(2)
        old_task=self.task()
        digest=self.export()
        self.submit_survey(digest)
        self.restart(old_task)
        self.assertNotIn(digest,self.client.get('/survey/runs').json['runs'])
        self.login(1)
        old=self.client.get(f'/admin/survey/2/run?task={old_task}')
        self.assertEqual(old.json['code'],"print('exported')")
        self.assertEqual(self.client.get(f'/admin/survey/3/run?task={old_task}').status_code,404)
        self.assertEqual(self.client.get('/admin/survey/2/run?task=bad').status_code,404)

    def test_failed_attempts_submit_without_success_and_store_exact_assigned_task(self):
        self.login(2)
        task=self.task()
        self.submit_survey(failed=True)
        self.assertEqual(self.milestones(),(None,None,None,None))
        self.login(1)
        user=next(row for row in self.client.get('/admin/survey').json['users'] if row['id']==2)
        self.assertIsNotNone(user['survey_submitted_at'])
        self.assertIsNone(user['linked_run'])
        stored=user['tasks'][0]
        self.assertEqual(stored['id'],task)
        self.assertIn('96-well plate',stored['text'])
        self.assertIn('Opentrons OT-2',stored['text'])
        self.assertEqual(stored['device'],'Opentrons OT-2')
        self.assertIsNotNone(stored['assigned_at'])
        self.assertIsNotNone(stored['submitted_at'])
        self.assertEqual(stored['answers']['protocol_run'],'')
        self.assertEqual(stored['answers']['checks'],'')
        self.assertNotIn('code_tested',stored['answers'])
        self.assertEqual(self.client.get('/admin/survey/2/run').status_code,404)

    def test_legacy_answers_and_regular_submission_timestamps_survive_migration(self):
        from survey_results import init_tables, record
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute('ALTER TABLE survey_responses DROP COLUMN survey_kind CASCADE')
            cursor.execute('ALTER TABLE survey_responses ADD PRIMARY KEY(user_id,question_id)')
            cursor.execute("INSERT INTO survey_responses(user_id,question_id,answer) VALUES(2,'comments','Legacy feedback')")
            record(conn,2,'survey_submitted_at')
            init_tables(cursor)
            cursor.execute("SELECT survey_kind,answer FROM survey_responses WHERE user_id=2")
            self.assertEqual(cursor.fetchone(),('regular','Legacy feedback'))
        self.login(1)
        regular=next(row for row in self.client.get('/admin/survey?kind=regular').json['users'] if row['id']==2)
        current=next(row for row in self.client.get('/admin/survey').json['users'] if row['id']==2)
        self.assertIsNotNone(regular['survey_submitted_at'])
        self.assertIsNone(current['survey_submitted_at'])
        self.assertEqual(regular['answers'][0]['answer'],'Legacy feedback')

    def test_only_final_valid_submission_counts_and_resubmission_keeps_first_time(self):
        self.login(2)
        self.assertEqual(self.survey_post(4,{'comments':'Skipped pages'}).location,'/survey?page=1')
        self.assertIsNone(self.milestones()[0])
        self.submit_survey(failed=True)
        self.login(1)
        def submitted():
            return next(row for row in self.client.get('/admin/survey').json['users'] if row['id']==2)['survey_submitted_at']
        first=submitted()
        self.login(2)
        self.survey_post(4,{'comments':'Updated response'})
        self.login(1)
        self.assertEqual(submitted(),first)

    def test_results_are_admin_only_and_include_answers_and_tasks_without_credentials(self):
        self.login(2)
        self.survey_post(1,{'task_request':'Expected result','attempt_outcome':'Tried, but could not generate a device script'})
        self.assertEqual(self.client.get('/admin/survey').status_code,403)
        self.login(1)
        response=self.client.get('/admin/survey')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.headers['Cache-Control'],'no-store')
        self.assertEqual(len(response.json['users']),3)
        user=next(row for row in response.json['users'] if row['id']==2)
        self.assertEqual(user['answers'][0]['answer'],'Expected result')
        self.assertEqual(len(user['tasks']),1)
        self.assertIsNone(user['survey_submitted_at'])
        for field in ('api_key','password','encryption_salt'):
            self.assertNotIn(field,user)
        with self.client.session_transaction() as session: session.clear()
        self.assertEqual(self.client.get('/admin/survey').status_code,403)

    def test_concurrent_assignment_and_duplicate_task_specs_do_not_replace_tasks(self):
        from survey_tasks import lock_user, assign
        def start(_):
            with self.connection() as conn:
                lock_user(conn,2)
                return str(assign(conn,2)['id'])
        with ThreadPoolExecutor(max_workers=4) as pool:
            identifiers=list(pool.map(start,range(8)))
        self.assertEqual(len(set(identifiers)),1)
        with self.connection() as conn:
            lock_user(conn,3)
            from survey_tasks import exercise
            with patch('survey_tasks.exercise',side_effect=[('collision','First task'),('different','Different task')]):
                with conn.cursor() as cursor:
                    cursor.execute("UPDATE survey_tasks SET task_key='collision' WHERE user_id=2")
                other=assign(conn,3)
                self.assertEqual(other['task_key'],'different')

    def test_device_selection_only_uses_ready_documented_shortlisted_models(self):
        from survey_tasks import liquid_handlers
        profiles = [
            ('reader','ready',{'programmable':True,'categories':['Analysis & detection'],'features':['Single-channel pipetting']}),
            ('bulk','ready',{'programmable':True,'categories':['Liquid handling'],'features':['Bulk dispensing']}),
            ('acoustic','ready',{'programmable':True,'categories':['Liquid handling'],'features':['Any-well acoustic transfer']}),
            ('queued','queued',{'programmable':True,'categories':['Liquid handling'],'features':['Single-channel pipetting']}),
            ('manual','ready',{'programmable':False,'categories':['Liquid handling'],'features':['Single-channel pipetting']}),
            ('Opentrons Flex','ready',{'programmable':True,'categories':['Liquid handling'],'features':['Individual-well pipetting']}),
            ('Beckman Coulter Life Sciences Echo 525 Acoustic Liquid Handler','ready',{'programmable':True,'categories':['Liquid handling'],'features':['Acoustic transfer']}),
            ('Tecan Fluent 780','queued',{'programmable':True,'categories':['Liquid handling']}),
            ('Beckman Coulter Life Sciences Echo 655 Plus Acoustic Liquid Handler','ready',{'programmable':True,'categories':['Liquid handling']}),
            ('Beckman Coulter Life Sciences Echo 650T Plus Acoustic Liquid Handler','ready',{'programmable':False,'categories':['Liquid handling']}),
            ('missing-docs','ready',{'programmable':True,'categories':['Liquid handling'],'features':['Single-channel pipetting']}),
            ('other','ready',{'programmable':True,'categories':['Liquid handling'],'features':['Individual-well pipetting']}),
        ]
        with self.connection() as conn, conn.cursor() as cursor:
            for name,status,profile in profiles:
                cursor.execute('''INSERT INTO device_catalog_jobs(lookup_key,requested_name,device_name,status,profile)
                    VALUES(%s,%s,%s,%s,%s)''',(name,name,name,status,json.dumps(profile)))
            self.prepared_devices.return_value.update({'Opentrons Flex', 'Beckman Coulter Life Sciences Echo 525 Acoustic Liquid Handler', 'Tecan Fluent 780', 'Beckman Coulter Life Sciences Echo 650T Plus Acoustic Liquid Handler'})
            self.assertEqual(set(liquid_handlers(conn)), {'Opentrons OT-2', 'Opentrons Flex', 'Beckman Coulter Life Sciences Echo 525 Acoustic Liquid Handler'})
        self.login(2)
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("UPDATE device_catalog_jobs SET status='failed'")
        self.assertEqual(self.client.get('/survey').status_code,503)
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute('SELECT COUNT(*) FROM survey_tasks')
            self.assertEqual(cursor.fetchone()[0],0)

    def test_all_six_shortlisted_models_are_eligible_when_ready_and_documented(self):
        from survey_tasks import SURVEY_DEVICES, liquid_handlers
        self.prepared_devices.return_value.update(SURVEY_DEVICES)
        with self.connection() as conn, conn.cursor() as cursor:
            for name in SURVEY_DEVICES:
                if name == 'Opentrons OT-2':
                    continue
                cursor.execute('''INSERT INTO device_catalog_jobs(lookup_key,requested_name,device_name,status,profile)
                    VALUES(%s,%s,%s,'ready',%s)''', (self.catalog.lookup_key(name), name, name,
                    json.dumps({'programmable':True,'categories':['Liquid handling']})))
            self.assertEqual(set(liquid_handlers(conn)), set(SURVEY_DEVICES))

    def test_older_unfinished_task_gets_a_device_without_replacing_parameters_or_completed_history(self):
        from survey_tasks import GENERIC_INTRO, device_intro
        self.login(2)
        task_id=self.task()
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute('SELECT task_text,assigned_at FROM survey_tasks WHERE user_id=2')
            original,assigned=cursor.fetchone()
            legacy=original.replace(device_intro('Opentrons OT-2'),GENERIC_INTRO,1)
            cursor.execute('UPDATE survey_tasks SET device_name=NULL,task_text=%s WHERE user_id=2',(legacy,))
        self.assertEqual(self.task(),task_id)
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute('SELECT task_text,assigned_at FROM survey_tasks WHERE user_id=2')
            self.assertEqual(cursor.fetchone(),(original,assigned))
        self.submit_survey(failed=True)
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute('UPDATE survey_tasks SET device_name=NULL,task_text=%s WHERE user_id=2',(legacy,))
        self.task()
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute('SELECT task_text FROM survey_tasks WHERE user_id=2')
            self.assertEqual(cursor.fetchone()[0],legacy)

    def test_successful_export_records_generation_once_but_polling_and_head_are_not_downloads(self):
        self.login(2)
        digest=self.export()
        first=self.milestones()[1]
        self.assertIsNotNone(first)
        self.export()
        self.assertEqual(self.milestones()[1],first)
        reply=self.client.post('/protocol/export',json={'protocol':'test source protocol','start':False})
        self.assertEqual(reply.json['state'],'done')
        url=reply.json['download_url']
        self.assertEqual(self.client.head(url).status_code,200)
        self.assertIsNone(self.milestones()[2])
        self.login(1)
        self.assertEqual(self.client.get(url).status_code,404)
        self.assertIsNone(self.milestones(1)[2])
        self.login(2)
        response=self.client.get(url+'?filename=study.py')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.data,b"print('exported')")
        self.assertIn('attachment',response.headers['Content-Disposition'])
        self.assertIn('study.py',response.headers['Content-Disposition'])
        downloaded=self.milestones()[2]
        self.assertIsNotNone(downloaded)
        self.client.get(url)
        self.assertEqual(self.milestones()[2],downloaded)

    def test_saving_and_saved_protocol_downloads_record_separate_first_events(self):
        self.login(2)
        self.assertEqual(self.client.post('/protocols',json={'name':'Incomplete'}).status_code,400)
        self.assertIsNone(self.milestones()[3])
        identifier=self.save()
        first=self.milestones()[3]
        self.save()
        self.assertEqual(self.milestones()[3],first)
        self.assertIsNone(self.milestones()[1]) # Saving is independent of Generate code.
        url=f'/protocols/{identifier}/download'
        self.login(1)
        self.assertEqual(self.client.get(url).status_code,404)
        self.login(2)
        self.assertEqual(self.client.head(url).status_code,200)
        self.assertIsNone(self.milestones()[2])
        self.assertEqual(self.client.get(url).data,b"print('saved')")
        first_download=self.milestones()[2]
        self.client.delete(f'/protocols/{identifier}')
        self.assertEqual(self.client.get(url).status_code,404)
        self.assertEqual(self.milestones()[2],first_download)

    def test_failed_or_unauthorized_downloads_never_record_an_event(self):
        url='/protocol/exports/'+'a'*64+'/download'
        self.login(2)
        self.assertEqual(self.client.get(url).status_code,404)
        self.assertEqual(self.client.get('/protocol/exports/not-a-hash/download').status_code,404)
        self.assertIsNone(self.milestones()[2])
        with self.client.session_transaction() as session: session.clear()
        self.assertEqual(self.client.get(url).status_code,403)

    def test_migration_recovers_retained_records_without_inventing_submission_or_downloads(self):
        from survey_results import init_tables
        self.login(2)
        self.export(); self.save()
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute('DELETE FROM user_survey_milestones')
            cursor.execute("UPDATE protocol_exports SET finished='2020-01-02T03:04:05Z'")
            cursor.execute("UPDATE saved_protocols SET created_at='2019-01-02 03:04:05'")
            init_tables(cursor)
        first=self.milestones()
        self.assertEqual(first[1],datetime(2020,1,2,3,4,5,tzinfo=timezone.utc))
        self.assertEqual(first[3].year,2019)
        self.assertIsNone(first[0]); self.assertIsNone(first[2])
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("UPDATE protocol_exports SET finished=NOW()")
            init_tables(cursor)
        self.assertEqual(self.milestones(),first)

    def test_concurrent_events_preserve_the_first_timestamp_and_rollback_does_not_count(self):
        from survey_results import record
        def finish(_):
            with self.connection() as conn:
                record(conn,2,'first_protocol_downloaded_at')
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(finish,range(8)))
        first=self.milestones()[2]
        self.assertIsNotNone(first)
        finish(None)
        self.assertEqual(self.milestones()[2],first)
        conn=self.connection()
        try:
            record(conn,2,'survey_submitted_at'); conn.rollback()
        finally: conn.close()
        self.assertIsNone(self.milestones()[0])
