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

    def test_only_final_valid_submission_records_completion_and_resubmission_keeps_first_time(self):
        self.login(2)
        self.assertEqual(self.client.post('/survey?page=2',data={'tested':'No'}).location,'/survey?page=1')
        self.client.post('/survey?page=1',data={'role':''})
        self.assertIsNone(self.milestones()[0])
        self.client.post('/survey?page=1',data={'role':'Scientist'})
        self.client.get('/survey?done=1')
        self.client.post('/survey?page=2',data={'tested':'Yes'})
        self.assertIsNone(self.milestones()[0])
        self.client.post('/survey?page=2',data={'tested':'No','go':'back'})
        self.assertIsNone(self.milestones()[0])
        before=datetime.now(timezone.utc)
        response=self.client.post('/survey?page=2',data={'tested':'No'})
        self.assertEqual(response.location,'/survey?done=1')
        first=self.milestones()[0]
        self.assertGreaterEqual(first,before)
        self.client.post('/survey?page=2',data={'tested':'No','comments':'Updated response'})
        self.assertEqual(self.milestones()[0],first)

    def test_results_are_admin_only_and_include_answers_without_credentials(self):
        self.login(2)
        self.client.post('/survey?page=1',data={'role':'Scientist'})
        self.client.post('/survey?page=2',data={'tested':'Yes','comments':'A draft comment'})
        self.assertEqual(self.client.get('/admin/survey').status_code,403)
        self.login(1)
        response=self.client.get('/admin/survey')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.headers['Cache-Control'],'no-store')
        self.assertEqual(len(response.json['users']),3)
        user=next(row for row in response.json['users'] if row['id']==2)
        self.assertEqual(user['answers'][0]['answer'],'Scientist')
        self.assertEqual([answer['question_id'] for answer in user['answers']],['role','tested','device','comments'])
        self.assertIsNone(user['survey_submitted_at'])
        self.assertIn('Your role?',str(response.json['questions']))
        for field in ('api_key','password','encryption_salt'):
            self.assertNotIn(field,user)
        with self.client.session_transaction() as session: session.clear()
        self.assertEqual(self.client.get('/admin/survey').status_code,403)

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
