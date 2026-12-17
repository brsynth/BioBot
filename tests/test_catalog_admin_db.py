"""Real PostgreSQL queue/concurrency and admin authorization tests in isolated schemas."""
from concurrent.futures import ThreadPoolExecutor
import copy
import os
from pathlib import Path
import sys
import threading
import tempfile
import json
import hashlib
import unittest
from unittest.mock import Mock, patch
import uuid

PROFILE = {'identity':{'manufacturer':'Maker','model':'Model7','variant':''}, 'aliases':[], 'programmable': True, 'name': 'Maker Model7', 'device_id': 'maker_model7',
           'is_liquid_handling_robot': True, 'robot_evidence': [{'url':'https://manufacturer.example/manual','claim':'Programmable transfers between source and destination wells with user-selected volumes'}],
           'output_type': 'Command file', 'output_format': 'commands', 'file_extension': '.cmd',
           'programming_interface': 'Documented method import', 'features': ['measurement'],
           'constraints': [{'description': 'Increment of 2.5 nL', 'unit': 'nL', 'multiple_of': 2.5}],
           'sources': [{'url': 'https://manufacturer.example/manual', 'claim': 'Documented programming interface'}]}
LAYOUT = {'platform': 'Maker Model7', 'layout_type': 'spatial', 'workspace': {'width': 100, 'height': 80},
          'positions': [{'id': 'stage', 'x': 10, 'y': 10, 'width': 20, 'height': 20}],
          'sources': [{'claim': 'geometry', 'source': 'manual'}]}


@unittest.skipUnless(os.environ.get('BIOBOT_TEST_DB') == '1', 'requires isolated PostgreSQL integration environment')
class CatalogAdminTests(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'biobot'))
        import config, device_catalog, admin_console, deck_library, app
        self.config, self.catalog, self.admin, self.library, self.server = config, device_catalog, admin_console, deck_library, app
        self.connect = config.get_db_connection
        import handlers, device_series
        from concurrent.futures import Future
        import documentation_index
        self.real_docs_preload=documentation_index.preload_documentation
        docs_ready=Future(); docs_ready.set_result(True)
        self.docs_prepared=patch('documentation_index.prepared_devices',return_value={PROFILE['name']}).start()
        def prepare_docs(name,*args,**kwargs):
            self.docs_prepared.return_value.add(name)
            return docs_ready
        self.docs_preload=patch('documentation_index.preload_documentation',side_effect=prepare_docs).start()
        runtime = tempfile.TemporaryDirectory()
        self.addCleanup(runtime.cleanup)
        self.runtime = Path(runtime.name)
        for module, field, filename in ((handlers,'HANDLERS_CONFIG_PATH','handlers.json'),
                                         (device_series,'CACHE_PATH','device_series.json')):
            p = patch.object(module,field,self.runtime/filename)
            p.start();self.addCleanup(p.stop)
        # Installation credentials must never influence or appear in test failures.
        for module in (config, device_catalog, app):
            p = patch.object(module, 'get_api_key', return_value='test-only')
            p.start(); self.addCleanup(p.stop)
        self.schema = 'test_catalog_' + uuid.uuid4().hex
        conn = self.connect()
        with conn, conn.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{self.schema}"')
            # Advisory locks are database-wide, so give each test schema its own key space.
            cursor.execute(f"""CREATE FUNCTION "{self.schema}".hashtextextended(text,bigint) RETURNS bigint
                LANGUAGE SQL IMMUTABLE AS $$ SELECT pg_catalog.hashtextextended('{self.schema}:' || $1,$2) $$""")
            cursor.execute(f"""CREATE FUNCTION "{self.schema}".hashtext(text) RETURNS integer
                LANGUAGE SQL IMMUTABLE AS $$ SELECT pg_catalog.hashtext('{self.schema}:' || $1) $$""")
        conn.close()
        self.addCleanup(self.drop_schema)
        for module in (config, device_catalog, admin_console, deck_library, app):
            p = patch.object(module, 'get_db_connection', side_effect=self.connection)
            p.start(); self.addCleanup(p.stop)
        config.init_db()
        self.catalog._running.clear()
        conn = self.connection()
        with conn, conn.cursor() as cursor:
            cursor.execute("""INSERT INTO users (id,email,first_name,admin_status) VALUES
                (1,'admin@example.test','Admin','approved'), (2,'user@example.test','User',NULL),
                (3,'owner@example.test','Owner','approved')""")
        conn.close()
        # Most integration tests use a synthetic device; matching the real shortlist is tested separately.
        self.automatic_policy = device_catalog.automatic_shortlisted
        self.catalog_auto = patch.object(device_catalog,'automatic_shortlisted',return_value=True).start()
        self.admin_auto = patch.object(admin_console,'automatic_shortlisted',return_value=True).start()
        self.cleanup_policy = patch.object(admin_console,'incomplete_outside_shortlist',return_value=False).start()
        self.discover_profile = device_catalog.discover_profile
        self.profile = patch.object(device_catalog, 'discover_profile', return_value=copy.deepcopy(PROFILE)).start()
        self.mirror = patch.object(device_catalog, '_save_profile').start()
        self.geometry = patch.object(deck_library, 'generate_device_layout', return_value=copy.deepcopy(LAYOUT)).start()
        self.addCleanup(patch.stopall)
        self.start_catalog = device_catalog.start_catalog
        patch.object(device_catalog, 'start_catalog').start()
        patch.dict(os.environ, {'BIOBOT_ADMINS': 'owner@example.test'}).start()
        self.client = app.app.test_client()
        self.login(1)
        self.headers = {'X-CSRF-Token': 'test-csrf'}

    def connection(self):
        conn = self.connect()
        with conn.cursor() as cursor:
            cursor.execute(f'SET search_path TO "{self.schema}", pg_catalog')
        return conn

    def drop_schema(self):
        conn = self.connect()
        with conn, conn.cursor() as cursor:
            cursor.execute(f'DROP SCHEMA "{self.schema}" CASCADE')
        conn.close()

    def login(self, user, client=None):
        with (client or self.client).session_transaction() as session:
            session['user'] = user; session['session_version'] = 0; session['admin_csrf'] = 'test-csrf'

    def queue(self, name='Maker Model7'):
        with patch.object(self.catalog, 'resume_device'):
            return self.catalog.request_device(name, 'test-key')['catalog_job']

    def ready(self):
        key = self.queue()
        self.catalog._integrate(key, 'test-key')
        self.assertEqual(self.catalog.job_status(key)['status'], 'ready')
        return key

    def test_maintenance_blocks_landing_until_discovery_completes_but_admin_is_accessible(self):
        for status, done in [('pending',False),('building',True),('failed',False)]:
            with self.connection() as conn, conn.cursor() as cursor:
                cursor.execute('UPDATE device_catalog_build SET status=%s,discovery_done=%s WHERE id=1',(status,done))
            response=self.client.get('/')
            self.assertIn(b'id="maintenance-page"',response.data)
            self.assertIn(b'href="/admin"',response.data)
            self.assertEqual(response.headers['Cache-Control'],'no-store')
            self.assertFalse(self.client.get('/devices/catalog').json['available'])
            self.assertEqual(self.client.get('/admin').status_code,200)
        self.login(2)
        self.assertNotIn(b'href="/admin"',self.client.get('/').data)
        self.assertEqual(self.client.get('/admin').status_code,403)
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("UPDATE device_catalog_build SET status='complete',discovery_done=TRUE WHERE id=1")
        self.assertNotIn(b'id="maintenance-page"',self.client.get('/').data)
        self.assertTrue(self.client.get('/devices/catalog').json['available'])
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute('UPDATE device_catalog_build SET reset_requested=TRUE WHERE id=1')
        self.assertIn(b'id="maintenance-page"',self.client.get('/').data)

    def test_ready_catalog_opens_without_a_discovery_completion_marker(self):
        self.ready()
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("DELETE FROM app_settings WHERE key LIKE 'daily_task:liquid-handler-%'")
        for status in ('pending','discovering','building','failed'):
            with self.connection() as conn, conn.cursor() as cursor:
                cursor.execute('UPDATE device_catalog_build SET status=%s,discovery_done=FALSE WHERE id=1',(status,))
            state=self.client.get('/devices/catalog').get_json()
            self.assertTrue(state['available'],state)
            self.assertEqual(state['counts']['ready'],1)
            self.assertEqual(state['history'],{})
            self.assertNotIn(b'id="maintenance-page"',self.client.get('/').data)
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute('UPDATE device_catalog_build SET reset_requested=TRUE WHERE id=1')
        self.assertFalse(self.client.get('/devices/catalog').json['available'])
        self.assertIn(b'id="maintenance-page"',self.client.get('/').data)

    def test_cli_grants_admin_by_email_without_changing_other_account_data(self):
        import admin
        with patch.object(admin,'get_db_connection',side_effect=self.connection):
            self.assertEqual(admin.grant_admin(' USER@example.test '),1)
            self.assertEqual(admin.grant_admin('missing@example.test'),0)
        conn=self.connection()
        with conn,conn.cursor() as cursor:
            cursor.execute('SELECT admin_status,session_version FROM users WHERE id=2')
            self.assertEqual(cursor.fetchone(),('approved',0))
            cursor.execute("SELECT actor_id,target FROM admin_audit WHERE action='grant_admin_cli'")
            self.assertEqual(cursor.fetchall(),[(None,'2')])
        conn.close()

    def test_device_discovery_logs_progress_without_credentials(self):
        with self.assertLogs(self.catalog._log,level='INFO') as captured:
            key=self.ready()
        output='\n'.join(captured.output)
        for stage in ('Device discovery queued','Device discovery started','Device profile verified',
                      'Preparing device workspace','Device ready'):
            self.assertIn(stage,output)
        self.assertIn(PROFILE['name'],output)
        self.assertIn('job='+key,output)
        self.assertIn('elapsed=',output)
        self.assertNotIn('test-key',output)

    def test_device_waits_for_documentation_before_ready_and_fetch_failure_is_not_ready(self):
        from concurrent.futures import Future
        from documentation_text import DocumentationUnavailable
        pending=Future()
        key=self.queue()
        self.docs_preload.side_effect=None
        self.docs_preload.return_value=pending
        with ThreadPoolExecutor(max_workers=1) as pool:
            work=pool.submit(self.catalog._integrate,key,'test-key')
            import time
            limit=time.monotonic()+3
            while not self.docs_preload.called and time.monotonic()<limit:
                time.sleep(.01)
            try:
                self.assertTrue(self.docs_preload.called)
                self.assertEqual(self.catalog.job_status(key)['status'],'building')
                pending.set_exception(DocumentationUnavailable('No usable device documentation is available yet.'))
            finally:
                if not pending.done(): pending.set_result(True)
            work.result(timeout=3)
        self.assertEqual(self.catalog.job_status(key)['status'],'documentation_unavailable')
        self.assertIn('No usable device documentation',self.catalog.job_status(key)['error'])

    def test_missing_manual_is_an_expected_state_and_explicit_retry_can_make_it_ready(self):
        from concurrent.futures import Future
        from documentation_text import DocumentationUnavailable
        failed=Future();failed.set_exception(DocumentationUnavailable('No usable device documentation is available yet.'))
        self.docs_prepared.return_value=set()
        self.docs_preload.side_effect=None;self.docs_preload.return_value=failed
        key=self.queue()
        with self.assertLogs(self.catalog._log,level='INFO') as logs:
            self.catalog._integrate(key,'test-key')
        self.assertFalse(any(record.exc_info or record.levelno>=40 for record in logs.records))
        status=self.client.get('/devices/discovery/'+key).json
        self.assertEqual(status['status'],'documentation_unavailable')
        self.assertIn('documentation is unavailable',status['message'])
        self.assertNotIn('integration_request_allowed',status)
        self.assertEqual(self.client.get('/devices/equipment').json,[])
        self.assertEqual(self.catalog.catalog_status()['counts']['documentation_unavailable'],1)
        complete=Future();complete.set_result(True)
        def recover(name,*args,**kwargs):
            self.docs_prepared.return_value.add(name)
            return complete
        self.docs_preload.side_effect=recover
        with patch.object(self.catalog,'resume_device'):
            self.assertEqual(self.catalog.request_device(PROFILE['name'],'test-key')['status'],'queued')
        self.catalog._integrate(key,'test-key')
        self.assertEqual(self.catalog.job_status(key)['status'],'ready')
        self.assertEqual(self.profile.call_count,1)

    def test_legacy_missing_documentation_error_is_reclassified_on_startup(self):
        key=self.queue()
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("UPDATE device_catalog_jobs SET status='failed',error='No usable device documentation was downloaded. Please retry.' WHERE lookup_key=%s",(key,))
            self.catalog.init_catalog_tables(cursor)
        self.assertEqual(self.catalog.find_device(key)['status'],'documentation_unavailable')

    def test_legacy_catalog_entry_without_index_is_identified_but_not_ready(self):
        key=self.ready()
        self.docs_prepared.return_value=set()
        with self.connection() as conn, conn.cursor(cursor_factory=self.catalog.RealDictCursor) as cursor:
            self.assertEqual(self.catalog.reconcile_documentation_readiness(cursor),1)
        self.assertEqual(self.catalog.job_status(key)['status'],'discovered')
        with patch.object(self.catalog,'resume_device') as resume:
            result=self.catalog.request_device(PROFILE['name'],'test-key')
        self.assertEqual(result['status'],'queued')
        resume.assert_called_once()

    def test_candidate_without_documentation_is_not_selectable_and_update_rechecks_it(self):
        from concurrent.futures import Future
        failed=Future();failed.set_exception(ValueError('Documentation unavailable'))
        self.docs_prepared.return_value=set()
        self.docs_preload.side_effect=None;self.docs_preload.return_value=failed
        key=self.queue();self.catalog._integrate(key,'test-key')
        self.assertEqual(self.catalog.job_status(key)['status'],'failed')
        self.assertEqual(self.client.get('/devices/equipment').json,[])
        with self.connection() as conn,conn.cursor() as cursor:
            cursor.execute("UPDATE device_catalog_build SET status='complete',discovery_done=TRUE")
        before=self.docs_preload.call_count
        with patch.object(self.catalog,'_submit') as submit:
            self.start_catalog('test-key')
        submit.assert_not_called()
        self.assertEqual(self.docs_preload.call_count,before)
        complete=Future();complete.set_result(True)
        def recover(name,*args,**kwargs):
            self.docs_prepared.return_value.add(name)
            return complete
        self.docs_preload.side_effect=recover
        with patch.object(self.catalog,'start_catalog'):
            self.admin.update_device_database(1,'test-key')
        self.assertEqual(self.catalog.job_status(key)['status'],'queued')
        with patch.object(self.catalog,'OpenAI'),patch.object(self.catalog,'_answer',return_value={'devices':[]}):
            self.catalog._bootstrap('test-key')
        self.assertEqual(self.catalog.job_status(key)['status'],'ready')
        self.assertEqual(len(self.client.get('/devices/equipment').json),1)

    def test_rejected_candidates_do_not_fill_the_ready_catalog_target(self):
        profile=copy.deepcopy(PROFILE);profile['features']=['Single-channel pipetting'];profile['categories']=['Liquid handling']
        self.profile.return_value=profile
        with self.connection() as conn,conn.cursor() as cursor:
            cursor.execute("INSERT INTO device_catalog_jobs(lookup_key,requested_name,status,profile) VALUES('rejected','Rejected candidate','failed',%s)",
                           (json.dumps({'categories':['Liquid handling']}),))
        with patch.dict(os.environ,{'BIOBOT_CATALOG_INITIAL_LIMIT':'1'}),patch.object(self.catalog,'OpenAI'), \
             patch.object(self.catalog,'_answer',side_effect=[{'devices':[{'name':PROFILE['name'],'source':'https://manufacturer.example/manual'}]},{'devices':[]}]) as search:
            self.catalog._bootstrap('test-key')
        self.assertEqual(search.call_count,2)
        self.assertEqual(self.catalog.catalog_status()['counts']['ready'],1)
        self.assertEqual(self.catalog.job_status('rejected')['status'],'failed')

    def test_fresh_device_accepts_explicit_mount_identifiers_in_objects(self):
        self.geometry.return_value['mounts']=[{'id':'attachment_1','description':'Documented interface'}]
        self.ready()
        saved=self.catalog._read('SELECT layout FROM deck_templates WHERE is_default',one=True)
        self.assertEqual(saved['layout']['mounts'],['attachment_1'])

    def test_fresh_device_accepts_no_applicable_mounts(self):
        self.geometry.return_value['mounts']=None
        self.ready()
        saved=self.catalog._read('SELECT layout FROM deck_templates WHERE is_default',one=True)
        self.assertEqual(saved['layout']['mounts'],[])

    def test_fresh_device_accepts_a_descriptive_workspace_label(self):
        description = 'Operator’s "loading & processing" area. ' + 'Documented loading interfaces. ' * 25
        self.geometry.return_value['workspace']['label'] = description
        self.ready()
        saved = self.catalog._read('SELECT layout FROM deck_templates WHERE is_default',one=True)
        self.assertEqual(saved['layout']['workspace']['label'],description.strip())
        self.geometry.assert_called_once()

    def test_concurrent_request_reuses_in_progress_entry(self):
        key = self.queue()
        entered, finish = threading.Event(), threading.Event()
        def discover(*args):
            entered.set()
            if not finish.wait(5):
                raise RuntimeError('test did not release the builder')
            return copy.deepcopy(PROFILE)
        self.profile.side_effect = discover
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.catalog._integrate, key, 'test-key')
            try:
                self.assertTrue(entered.wait(3))
                self.assertEqual(self.queue(), key)
                self.assertEqual(self.catalog.job_status(key)['status'], 'building')
                pool.submit(self.catalog._integrate, key, 'test-key').result(timeout=3)
                self.assertEqual(self.profile.call_count, 1)
            finally:
                finish.set()
            first.result(timeout=5)
        self.assertEqual(self.catalog.job_status(key)['status'], 'ready')
        self.assertEqual(self.geometry.call_count, 1)
        self.assertEqual(self.catalog.job_status(self.queue())['status'], 'ready')
        self.assertEqual(self.profile.call_count, 1)

    def test_interrupted_entry_resumes_from_persisted_profile(self):
        from psycopg2.extras import Json
        key = self.queue()
        conn = self.connection()
        with conn, conn.cursor() as cursor:
            cursor.execute("UPDATE device_catalog_jobs SET status='building',profile=%s WHERE lookup_key=%s", (Json(PROFILE),key))
        conn.close()
        self.catalog._integrate(key, 'test-key')
        self.profile.assert_not_called()
        self.assertEqual(self.catalog.job_status(key)['status'], 'ready')

    def test_layout_failure_is_retryable_without_rediscovering_language(self):
        key = self.queue()
        self.geometry.side_effect = RuntimeError('synthetic failure')
        self.catalog._integrate(key, 'test-key')
        self.assertEqual(self.catalog.job_status(key)['status'], 'failed')
        self.geometry.side_effect = None
        self.queue()
        self.catalog._integrate(key, 'test-key')
        self.assertEqual(self.catalog.job_status(key)['status'], 'ready')
        self.assertEqual(self.profile.call_count, 1)

    def test_automatic_non_liquid_candidate_is_excluded_before_workspace_preparation(self):
        self.profile.return_value['is_liquid_handling_robot'] = False
        conn=self.connection()
        with conn,conn.cursor() as cursor:
            cursor.execute("INSERT INTO device_catalog_jobs(lookup_key,requested_name) VALUES('legacycandidate','Maker Model7')")
        conn.close()
        with self.assertLogs(self.catalog._log,level='INFO') as captured:
            self.catalog._integrate('legacycandidate','test-key',automatic=True)
        row=self.catalog.find_device('legacycandidate')
        self.assertEqual(row['status'],'excluded')
        self.assertTrue(any('outside the discovery shortlist' in line or 'verified programming' in line for line in captured.output))
        self.geometry.assert_not_called();self.mirror.assert_not_called()
        self.assertEqual(self.admin.devices(),[])
        self.assertEqual(self.client.get('/devices/equipment').json,[])
        # A cached/user request cannot promote an out-of-scope instrument.
        with self.assertRaisesRegex(ValueError, 'not yet verified'):
            self.catalog.request_device('legacycandidate','test-key')

    def test_old_automatic_inventory_is_retired_but_requested_devices_remain(self):
        self.ready()
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("INSERT INTO device_catalog_jobs(lookup_key,requested_name,status,profile) VALUES(%s,%s,'ready',%s)",
                           ('oldreader','Old reader',json.dumps({**PROFILE,'is_liquid_handling_robot':False})))
            liquid = {**PROFILE, 'categories':['Liquid handling']}
            cursor.execute("INSERT INTO device_catalog_jobs(lookup_key,requested_name,status,profile) VALUES(%s,%s,'ready',%s)",
                           ('oldliquidhandler','Old liquid handler',json.dumps(liquid)))
        with self.connection() as conn, conn.cursor(cursor_factory=self.catalog.RealDictCursor) as cursor:
            self.assertEqual(self.catalog.exclude_automatic_non_liquid_devices(cursor),1)
            self.assertEqual(self.catalog.exclude_automatic_non_liquid_devices(cursor),0)
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("INSERT INTO device_catalog_jobs(lookup_key,requested_name) VALUES('unverified','Unverified candidate')")
        self.assertEqual(self.catalog.find_device('oldreader')['status'],'excluded')
        self.assertEqual(self.catalog.find_device('oldliquidhandler')['status'],'ready')
        names = {row['device_name'] for row in self.admin.devices()}
        self.assertNotIn('Old reader',names)
        self.assertNotIn('Unverified candidate',names)
        self.assertIn('Maker Model7',names)

    def real_automatic_scope(self):
        from contextlib import ExitStack
        from automatic_discovery import incomplete_outside_shortlist
        stack=ExitStack()
        stack.enter_context(patch.object(self.catalog,'automatic_shortlisted',self.automatic_policy))
        stack.enter_context(patch.object(self.admin,'automatic_shortlisted',self.automatic_policy))
        stack.enter_context(patch.object(self.admin,'incomplete_outside_shortlist',incomplete_outside_shortlist))
        return stack

    def test_automatic_search_ignores_outside_candidates_and_has_no_inventory_quota(self):
        profile={**copy.deepcopy(PROFILE),'name':'Opentrons OT-2','device_id':'opentrons_ot2',
                 'identity':{'manufacturer':'Opentrons','model':'OT-2','variant':''}}
        self.profile.return_value=profile
        answers=[{'devices':[{'name':'Agilent AssayMAP Bravo G5571AA','source':'https://manufacturer.example/other'},
                             {'name':'Opentrons OT-2','source':'https://manufacturer.example/manual'}]}, {'devices':[]}]
        with self.connection() as conn,conn.cursor() as cursor:
            cursor.execute('UPDATE device_catalog_build SET target_count=1 WHERE id=1')
        with self.real_automatic_scope(),patch.object(self.catalog,'OpenAI'),patch.object(self.catalog,'_answer',side_effect=answers) as search:
            self.catalog._bootstrap('test-key')
        self.assertIsNone(self.catalog.find_device('Agilent AssayMAP Bravo G5571AA'))
        self.assertEqual(self.catalog.find_device('Opentrons OT-2')['status'],'ready')
        self.assertEqual(search.call_count,2)
        self.assertIn('ASSIST PLUS',search.call_args.args[1])
        self.profile.assert_called_once()

    def test_outside_shortlist_is_prepared_only_on_explicit_user_request(self):
        name='Bio Molecular Systems Myra'
        key=self.catalog.lookup_key(name)
        self.profile.return_value={**copy.deepcopy(PROFILE),'name':name,'device_id':'bms_myra',
                                   'identity':{'manufacturer':'Bio Molecular Systems','model':'Myra','variant':''}}
        with self.connection() as conn,conn.cursor() as cursor:
            cursor.execute("INSERT INTO device_catalog_jobs(lookup_key,requested_name) VALUES(%s,%s)",(key,name))
        with self.real_automatic_scope():
            self.catalog._integrate(key,'test-key',automatic=True)
            self.profile.assert_not_called();self.geometry.assert_not_called()
            with patch.object(self.catalog,'resume_device'):
                self.catalog.request_device(name,'test-key')
            self.catalog._integrate(key,'test-key',automatic=True)
        self.assertEqual(self.catalog.find_device(name)['status'],'ready')
        self.assertTrue(self.catalog.find_device(name)['on_demand'])

    def test_startup_removes_only_incomplete_automatic_entries_outside_shortlist(self):
        profile={**copy.deepcopy(PROFILE),'name':'Other Robotics Model1','device_id':'outsiderobot',
                 'identity':{'manufacturer':'Other Robotics','model':'Model1','variant':''}}
        shared=str(uuid.uuid4())
        with self.connection() as conn,conn.cursor() as cursor:
            for key,name,status,demand,device in [('outside','Other Robotics Model1','documentation_unavailable',False,'outsiderobot'),
                                                    ('keptready','Other Robotics Model2','ready',False,'readyrobot'),
                                                    ('userrequest','Other Robotics Model3','queued',True,'requestedrobot')]:
                item={**profile,'name':name,'device_id':device,'identity':{**profile['identity'],'model':name.rsplit(' ',1)[-1]}}
                cursor.execute("""INSERT INTO device_catalog_jobs(lookup_key,requested_name,device_name,device_id,status,on_demand,profile)
                    VALUES(%s,%s,%s,%s,%s,%s,%s)""",(key,name,name,device,status,demand,json.dumps(item)))
            cursor.execute("INSERT INTO device_catalog_jobs(lookup_key,requested_name) VALUES('shortlisted','Opentrons Flex')")
            cursor.execute("INSERT INTO device_catalog_jobs(lookup_key,requested_name,canonical_key) VALUES('outsidealias','Other Robotics Model1 Alias','outside')")
            cursor.execute("INSERT INTO device_catalog_aliases(alias_key,lookup_key) VALUES('aliasofremoved','outside')")
            for identifier,device,name in [(shared,'outsiderobot','Other Robotics Model1'),(str(uuid.uuid4()),'readyrobot','Other Robotics Model2')]:
                cursor.execute("INSERT INTO deck_templates(id,device_id,device_name,name,is_default,layout) VALUES(%s,%s,%s,'Saved default',TRUE,%s)",(identifier,device,name,json.dumps(LAYOUT)))
            cursor.execute("INSERT INTO deck_protocols(user_id,code_hash,device_id,template_id,binding) VALUES(1,'olduserwork','outsiderobot',%s,'{}')",(shared,))
        self.docs_prepared.return_value.add('Other Robotics Model2')
        with self.real_automatic_scope(),self.connection() as conn,conn.cursor() as cursor:
            self.catalog.init_catalog_tables(cursor)
            self.catalog.init_catalog_tables(cursor)
        self.assertIsNone(self.catalog.find_device('outside'))
        self.assertIsNone(self.catalog.find_device('outsidealias'))
        self.assertIsNone(self.catalog.find_device('aliasofremoved'))
        self.assertEqual(self.catalog.find_device('keptready')['status'],'ready')
        self.assertIsNotNone(self.catalog.find_device('userrequest'))
        self.assertIsNotNone(self.catalog.find_device('shortlisted'))
        with self.connection() as conn,conn.cursor() as cursor:
            cursor.execute("SELECT t.owner_id,t.is_default FROM deck_protocols p JOIN deck_templates t ON p.template_id=t.id WHERE code_hash='olduserwork'")
            self.assertEqual(cursor.fetchone(),(1,False))
            cursor.execute('SELECT count(*) FROM deck_templates WHERE id=%s',(shared,))
            self.assertEqual(cursor.fetchone()[0],0)

    def test_sanitize_removes_incomplete_outside_robot_but_preserves_user_queue(self):
        profile={**copy.deepcopy(PROFILE),'name':'Bio Molecular Systems Myra','device_id':'bmsmyra',
                 'identity':{'manufacturer':'Bio Molecular Systems','model':'Myra','variant':''}}
        with self.connection() as conn,conn.cursor() as cursor:
            cursor.execute("""INSERT INTO device_catalog_jobs(lookup_key,requested_name,status,profile)
                VALUES('outside','Bio Molecular Systems Myra','documentation_unavailable',%s)""",(json.dumps(profile),))
            cursor.execute("INSERT INTO device_catalog_jobs(lookup_key,requested_name,on_demand) VALUES('requested','User supplied robot',TRUE)")
            cursor.execute("INSERT INTO device_catalog_jobs(lookup_key,requested_name,status) VALUES('legacyready','Older ready robot','ready')")
        with self.real_automatic_scope():
            self.assertEqual(self.admin.sanitize_device_database(1),1)
        self.assertIsNone(self.catalog.find_device('outside'))
        self.assertIsNotNone(self.catalog.find_device('requested'))
        self.assertEqual(self.catalog.find_device('legacyready')['status'],'ready')

    def test_new_automatic_liquid_handler_is_integrated(self):
        self.profile.return_value['features']=['Liquid handling']
        conn=self.connection()
        with conn,conn.cursor() as cursor:
            cursor.execute("INSERT INTO device_catalog_jobs(lookup_key,requested_name) VALUES('newliquidhandler','Maker Model7')")
        conn.close()
        self.catalog._integrate('newliquidhandler','test-key',automatic=True)
        self.assertEqual(self.catalog.job_status('newliquidhandler')['status'],'ready')
        self.geometry.assert_called_once()

    def test_automatic_discovery_searches_only_liquid_handlers(self):
        with patch.object(self.catalog,'OpenAI'),patch.object(self.catalog,'_answer',return_value={'devices':[]}) as search:
            self.catalog._bootstrap('test-key')
        instructions=search.call_args.args[1]
        self.assertIn('only programmable liquid handling robots',instructions)
        self.assertIn('native function',instructions)
        self.assertEqual(self.catalog.catalog_status()['status'],'complete')

    def test_on_demand_non_liquid_device_is_excluded_before_workspace_preparation(self):
        self.profile.return_value['is_liquid_handling_robot'] = False
        key = self.queue()
        self.catalog._integrate(key, 'test-key')
        self.assertEqual(self.catalog.find_device(key)['status'], 'excluded')
        self.geometry.assert_not_called()
        self.mirror.assert_not_called()
        self.assertEqual(self.admin.devices(), [])

    def integration_request(self, user=2, name='Maker Model7'):
        self.login(user)
        response=self.client.post('/devices/integration-requests',json={
            'device_name':name,'reason':'The official manual documents programmable source and destination well transfers.',
            'reference_url':'https://manufacturer.example/manual'},headers=self.headers)
        self.assertIn(response.status_code,(200,201),response.get_json())
        return response.get_json()['request']['id']

    def test_integration_request_is_private_deduplicated_and_does_not_prepare_device(self):
        identifier=self.integration_request()
        duplicate=self.integration_request()
        self.assertEqual(identifier,duplicate)
        self.assertEqual(self.client.get('/devices/integration-requests').json[0]['status'],'pending')
        self.assertIsNone(self.catalog.find_device(PROFILE['name']))
        self.profile.assert_not_called();self.geometry.assert_not_called()
        self.assertEqual(self.client.get('/admin/devices/integration-requests').status_code,403)
        self.login(3)
        self.assertEqual(self.client.get('/devices/integration-requests').json,[])
        self.login(1)
        row=self.client.get('/admin/devices/integration-requests').json[0]
        self.assertEqual(row['user_id'],2)
        self.assertEqual(row['email'],'user@example.test')

    def test_integration_request_validates_fields_and_requires_csrf(self):
        self.login(2)
        url='/devices/integration-requests'
        self.assertEqual(self.client.post(url,json={}).status_code,403)
        for data in ({}, {'device_name':'Maker 7','reason':'short'},
                     {'device_name':'Maker 7','reason':'Detailed explanation','reference_url':'javascript:alert(1)'},
                     {'device_name':'Maker 7','reason':'Detailed explanation','reference_url':'https://user:secret@example.com'},
                     {'device_name':'Maker 7','reason':'Detailed explanation','reference_url':'https://[broken'},
                     {'device_name':'x'*201,'reason':'Detailed explanation'}):
            response=self.client.post(url,json=data,headers=self.headers)
            self.assertEqual(response.status_code,400,response.json)
        self.login(None)
        self.assertEqual(self.client.get(url).status_code,403)

    def test_scope_rejections_offer_integration_but_provider_errors_do_not(self):
        from equipment_categories import DeviceScopeRejected
        with patch.object(self.server,'_deck_request_context',return_value=('test-only',[])), \
             patch.object(self.server,'dispatch_device',side_effect=DeviceScopeRejected('Maker Model7')):
            response=self.client.post('/devices/validate',json={'device':'Maker Model7'})
        self.assertEqual(response.status_code,400)
        self.assertTrue(response.json['integration_request_allowed'])
        self.assertEqual(response.json['integration_device'],'Maker Model7')
        with patch.object(self.server,'_deck_request_context',return_value=('test-only',[])), \
             patch.object(self.server,'dispatch_device',side_effect=ValueError('Provider returned malformed data')):
            response=self.client.post('/devices/validate',json={'device':'Maker Model7'})
        self.assertNotIn('integration_request_allowed',response.json)
        key=self.queue()
        self.profile.return_value['is_liquid_handling_robot']=False
        self.catalog._integrate(key,'test-key')
        progress=self.client.get('/devices/discovery/'+key)
        self.assertTrue(progress.json['integration_request_allowed'])
        with patch.object(self.server,'_deck_request_context',return_value=('test-only',[])):
            response=self.client.post('/devices/validate',json={'device':'Maker Model7'})
        self.assertTrue(response.json['integration_request_allowed'])

    def test_admin_rechecks_submitted_evidence_and_integrates_only_after_verification(self):
        identifier=self.integration_request()
        self.login(1)
        url=f'/admin/devices/integration-requests/{identifier}'
        self.assertEqual(self.client.post(url,json={'action':'recheck'}).status_code,403)
        with patch.object(self.server,'_deck_request_context',return_value=('test-only',[])), \
             patch.object(self.catalog,'resume_device') as resume:
            response=self.client.post(url,json={'action':'recheck','note':'Check the manual transfer controls.'},headers=self.headers)
        self.assertEqual(response.status_code,202,response.json)
        key=resume.call_args.args[0]
        self.assertEqual(self.client.get('/admin/devices/integration-requests').json[0]['status'],'reviewing')
        row=self.catalog.find_device(key)
        self.assertEqual(row['review_context']['request_id'],identifier)
        # Persisted context is consumed by the ordinary restart-safe preparation worker.
        self.catalog._integrate(key,'test-key')
        context=self.profile.call_args.kwargs['review_context']
        self.assertEqual(context['reference_url'],'https://manufacturer.example/manual')
        self.assertIn('source and destination',context['user_explanation'])
        self.assertEqual(self.catalog.find_device(key)['status'],'ready')
        self.assertIsNone(self.catalog.find_device(key)['review_context'])
        self.login(2)
        result=self.client.get('/devices/integration-requests').json[0]
        self.assertEqual(result['status'],'integrated')
        self.assertEqual(result['review_note'],'Check the manual transfer controls.')

    def test_admin_review_integrates_non_liquid_instrument_with_code_workflow_evidence(self):
        identifier=self.integration_request(name='Maker Imager 2')
        self.login(1)
        with patch.object(self.server,'_deck_request_context',return_value=('test-only',[])), \
             patch.object(self.catalog,'resume_device') as resume:
            self.client.post(f'/admin/devices/integration-requests/{identifier}',json={'action':'recheck','note':'Verify the official method interface.'},headers=self.headers)
        key=resume.call_args.args[0]
        profile=copy.deepcopy(PROFILE)
        evidence=[{'url':'https://maker.example/imager/manual','claim':'This exact model supports programmable imaging methods'}]
        profile.update({'name':'Maker Imager 2','identity':{'manufacturer':'Maker','model':'Imager 2','variant':''},
            'is_liquid_handling_robot':False,'robot_evidence':[],
            'sources':evidence,
            'programmability_evidence':evidence,
            'code_generation_evidence':[{'url':'https://maker.example/imager/api','claim':'Official method format and API'}],
            'code_verification_evidence':[{'url':'https://maker.example/imager/validator','claim':'Official simulator validates generated methods'}],
            'output_type':'Method file','programming_interface':'Documented method API','features':['Automated imaging'],
            'categories':['Imaging & microscopy']})
        self.profile.return_value=profile
        self.catalog._integrate(key,'test-key')
        self.assertEqual(self.catalog.find_device(key)['status'],'ready')
        self.assertIn('Maker Imager 2',[row['device_name'] for row in self.admin.devices()])
        self.geometry.assert_called_once()
        # A later scheduled profile/documentation refresh reuses the established evidence
        # and is not forced through a new integration request.
        self.catalog._integrate(key,'test-key',check_updates=True,automatic=True)
        self.assertEqual(self.catalog.find_device(key)['status'],'ready')
        self.login(2)
        self.assertEqual(self.client.get('/devices/integration-requests').json[0]['status'],'integrated')

    def test_rejected_device_review_survives_startup_and_uses_new_evidence(self):
        key=self.queue()
        self.profile.return_value['is_liquid_handling_robot']=False
        self.catalog._integrate(key,'test-key')
        identifier=self.integration_request()
        self.login(1)
        with patch.object(self.server,'_deck_request_context',return_value=('test-only',[])), patch.object(self.catalog,'resume_device'):
            self.client.post(f'/admin/devices/integration-requests/{identifier}',json={'action':'recheck'},headers=self.headers)
        with self.connection() as conn, conn.cursor() as cursor:
            self.catalog.init_catalog_tables(cursor)
        row=self.catalog.find_device(key)
        self.assertEqual(row['status'],'queued')
        self.assertTrue(row['refresh_profile'])
        self.assertEqual(row['review_context']['request_id'],identifier)
        self.profile.return_value['is_liquid_handling_robot']=True
        self.catalog._integrate(key,'test-key')
        self.assertEqual(self.catalog.find_device(key)['status'],'ready')
        self.login(2)
        self.assertEqual(self.client.get('/devices/integration-requests').json[0]['status'],'integrated')

    def test_catalog_cleanup_preserves_explicit_integration_reviews(self):
        identifier=self.integration_request()
        self.login(1)
        with patch.object(self.server,'_deck_request_context',return_value=('test-only',[])),patch.object(self.catalog,'resume_device'):
            self.client.post(f'/admin/devices/integration-requests/{identifier}',json={'action':'recheck'},headers=self.headers)
        self.admin.sanitize_device_database(1)
        self.login(2)
        row=self.client.get('/devices/integration-requests').json[0]
        self.assertEqual(row['status'],'reviewing')
        self.assertIsNotNone(row['device_job'])

    def test_admin_recheck_cannot_override_missing_robot_evidence(self):
        identifier=self.integration_request()
        self.login(1)
        with patch.object(self.server,'_deck_request_context',return_value=('test-only',[])), \
             patch.object(self.catalog,'resume_device') as resume:
            self.client.post(f'/admin/devices/integration-requests/{identifier}',json={'action':'recheck'},headers=self.headers)
        key=resume.call_args.args[0]
        self.profile.return_value['is_liquid_handling_robot']=False
        self.catalog._integrate(key,'test-key')
        self.geometry.assert_not_called()
        self.assertEqual(self.catalog.find_device(key)['status'],'excluded')
        self.login(2)
        row=self.client.get('/devices/integration-requests').json[0]
        self.assertEqual(row['status'],'not_verified')
        self.assertIn('Official documentation',row['review_note'])

    def test_admin_declines_with_explanation_and_requests_survive_sanitization(self):
        identifier=self.integration_request()
        self.login(2)
        url=f'/admin/devices/integration-requests/{identifier}'
        self.assertEqual(self.client.post(url,json={'action':'decline','note':'No robotic transfers'},headers=self.headers).status_code,403)
        self.login(1)
        self.assertEqual(self.client.post(url,json={'action':'decline'},headers=self.headers).status_code,400)
        with patch.object(self.catalog,'resume_device') as resume:
            response=self.client.post(url,json={'action':'decline','note':'The cited document covers a manual pipette.'},headers=self.headers)
        self.assertEqual(response.status_code,200)
        resume.assert_not_called()
        self.admin.sanitize_device_database(1)
        self.login(2)
        row=self.client.get('/devices/integration-requests').json[0]
        self.assertEqual(row['status'],'declined')
        self.assertEqual(row['review_note'],'The cited document covers a manual pipette.')

    def test_sanitize_keeps_verified_robots_and_preserves_saved_work(self):
        key = self.ready()
        unsupported = {**PROFILE, 'is_liquid_handling_robot': False}
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("""INSERT INTO device_catalog_jobs
                (lookup_key,requested_name,device_id,status,profile,on_demand)
                VALUES('mediajet','MEDIAJET','mediajet','ready',%s,TRUE),
                      ('unverified','Legacy unverified',NULL,'queued',NULL,FALSE)""", (json.dumps(unsupported),))
            cursor.execute("INSERT INTO device_catalog_jobs(lookup_key,requested_name,canonical_key) VALUES('mediajetalias','Media filler','mediajet')")
            cursor.execute("SELECT count(*) FROM deck_templates")
            decks_before = cursor.fetchone()[0]
            cursor.execute("SELECT count(*) FROM chat_names")
            chats_before = cursor.fetchone()[0]
        response = self.client.post('/admin/devices/sanitize',json={},headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['removed'], 2)
        self.assertIsNone(self.catalog.find_device('mediajet'))
        self.assertIsNone(self.catalog.find_device('mediajetalias'))
        self.assertEqual(self.catalog.find_device(key)['status'], 'ready')
        self.assertEqual(self.client.post('/admin/devices/sanitize',json={},headers=self.headers).json['removed'],0)
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM deck_templates")
            self.assertEqual(cursor.fetchone()[0], decks_before)
            cursor.execute("SELECT count(*) FROM chat_names")
            self.assertEqual(cursor.fetchone()[0], chats_before)
            cursor.execute("SELECT count(*) FROM admin_audit WHERE action='sanitize_device_database'")
            self.assertEqual(cursor.fetchone()[0], 2)

    def test_sanitize_deletes_related_db_records_and_snapshots_used_defaults(self):
        import handlers
        key = self.ready()
        shared, private = str(uuid.uuid4()), str(uuid.uuid4())
        rejected = {**PROFILE, 'name':'MEDIAJET', 'device_id':'mediajet', 'is_liquid_handling_robot':False}
        handlers._save_handlers({PROFILE['device_id']:PROFILE, 'mediajet':rejected,
                                 'mediajet_old':{'canonical_device_id':'mediajet'}})
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("""INSERT INTO device_catalog_jobs(lookup_key,requested_name,device_id,status,profile)
                VALUES('mediajet','MEDIAJET','mediajet','excluded',%s)""",(json.dumps(rejected),))
            cursor.execute("""INSERT INTO device_catalog_jobs(lookup_key,requested_name,device_id,canonical_key)
                VALUES('mediajetold','MEDIAJET old','mediajet_old','mediajet')""")
            cursor.execute("INSERT INTO device_catalog_aliases(alias_key,lookup_key) VALUES('filler','mediajet')")
            cursor.execute("INSERT INTO device_identity_merges(source_key,target_key,previous_record) VALUES('mediajetold','mediajet','{}')")
            cursor.execute("""INSERT INTO deck_templates(id,device_id,device_name,name,is_default,layout)
                VALUES(%s,'mediajet','MEDIAJET','Shared media filler',TRUE,%s)""",(shared,json.dumps(LAYOUT)))
            cursor.execute("""INSERT INTO deck_templates(id,device_id,device_name,name,owner_id,published,parent_id,layout)
                VALUES(%s,'mediajet','MEDIAJET','Personal media filler',1,TRUE,%s,%s)""",(private,shared,json.dumps(LAYOUT)))
            cursor.execute("INSERT INTO deck_protocols(user_id,code_hash,device_id,template_id,binding) VALUES(1,'savedhash','mediajet',%s,'{}')",(shared,))
            cursor.execute("INSERT INTO chat_names(chat_id,user_id,name,device_job) VALUES('oldwork',1,'Saved work','mediajet')")
            cursor.execute("""INSERT INTO deck_catalogs(platform_key,position_type,catalog)
                VALUES('mediajet','labware','{}'),('mediajet:position:abcd','labware','{}'),('makermodel7','labware','{}')""")
        self.assertEqual(self.admin.sanitize_device_database(1),1)
        self.assertEqual(set(handlers.load_handlers_config()),{PROFILE['device_id']})
        self.assertEqual(self.catalog.find_device(key)['status'],'ready')
        for name in ('mediajet','mediajetold','filler'):
            self.assertIsNone(self.catalog.find_device(name))
        with self.connection() as conn,conn.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM device_identity_merges")
            self.assertEqual(cursor.fetchone()[0],0)
            cursor.execute("SELECT count(*) FROM deck_templates WHERE id=%s",(shared,))
            self.assertEqual(cursor.fetchone()[0],0)
            cursor.execute("SELECT t.owner_id,t.is_default,t.layout FROM deck_protocols p JOIN deck_templates t ON t.id=p.template_id WHERE code_hash='savedhash'")
            owner,default,layout=cursor.fetchone()
            self.assertEqual((owner,default,layout),(1,False,LAYOUT))
            cursor.execute("SELECT published,parent_id FROM deck_templates WHERE id=%s",(private,))
            self.assertEqual(cursor.fetchone(),(False,None))
            cursor.execute("SELECT device_job FROM chat_names WHERE chat_id='oldwork'")
            self.assertIsNone(cursor.fetchone()[0])
            cursor.execute("SELECT platform_key FROM deck_catalogs")
            self.assertEqual(cursor.fetchall(),[('makermodel7',)])
        self.assertEqual(self.admin.sanitize_device_database(1),0)

    def check_integration_protected_cleanup(self, startup=False):
        import handlers
        statuses=['pending','reviewing','approved','integrated','not_verified','failed','declined']
        keys=[]
        profiles={}
        with self.connection() as conn,conn.cursor() as cursor:
            for index,status in enumerate(statuses):
                key='allowed'+str(index);keys.append(key)
                name='Integration Test '+key
                profile={**copy.deepcopy(PROFILE),'name':name,'device_id':key,'is_liquid_handling_robot':False,
                         'identity':{'manufacturer':'Integration Test','model':key,'variant':''}}
                profiles[key]=profile
                cursor.execute("""INSERT INTO device_catalog_jobs(lookup_key,requested_name,device_name,device_id,status,profile)
                    VALUES(%s,%s,%s,%s,'excluded',%s)""",(key,name,name,key,json.dumps(profile)))
                cursor.execute("""INSERT INTO device_integration_requests(user_id,device_key,device_name,reason,status,device_job,reviewed_by)
                    VALUES(2,%s,%s,'Official documentation supplied for review',%s,%s,%s)""",
                               (key,name,status,key,None if status=='pending' else 1))
            cursor.execute("""INSERT INTO device_catalog_jobs(lookup_key,requested_name,device_name,device_id,canonical_key)
                VALUES('allowedalias','Permitted legacy alias','Permitted legacy alias','allowed_old','allowed0')""")
            cursor.execute("INSERT INTO device_catalog_aliases(alias_key,lookup_key) VALUES('permittedlegacyalias','allowed0')")
            # This appeal was submitted under an alias before canonical linking was known.
            cursor.execute("UPDATE device_integration_requests SET device_job=NULL,device_key='permittedlegacyalias',device_name='Permitted legacy alias' WHERE device_key='allowed0'")
            for identifier,name in [('allowed0','Integration Test allowed0'),('allowed_old','Permitted legacy alias')]:
                cursor.execute("INSERT INTO deck_templates(id,device_id,device_name,name,is_default,layout) VALUES(%s,%s,%s,'Protected shared deck',TRUE,%s)",
                               (str(uuid.uuid4()),identifier,name,json.dumps(LAYOUT)))
            cursor.execute("INSERT INTO deck_catalogs(platform_key,position_type,catalog) VALUES('integrationtestallowed0','labware','{}')")
        profiles['allowed_old']={'name':'Permitted legacy alias','canonical_device_id':'allowed0'}
        handlers._save_handlers(profiles)
        with self.real_automatic_scope(),self.assertLogs(self.catalog._log,level='INFO') as captured:
            if startup:
                with self.connection() as conn,conn.cursor() as cursor:
                    self.catalog.init_catalog_tables(cursor)
            else:
                self.assertEqual(self.admin.sanitize_device_database(1),1)
        for key in keys[:-1]:
            self.assertIsNotNone(self.catalog.find_device(key),key)
        self.assertIsNone(self.catalog.find_device(keys[-1]))
        self.assertIsNotNone(self.catalog.find_device('allowedalias'))
        self.assertIsNotNone(self.catalog.find_device('Permitted legacy alias'))
        self.assertIn('allowed0',handlers.load_handlers_config())
        self.assertIn('allowed_old',handlers.load_handlers_config())
        with self.connection() as conn,conn.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM deck_templates WHERE device_id IN ('allowed0','allowed_old')")
            self.assertEqual(cursor.fetchone()[0],2)
            cursor.execute("SELECT count(*) FROM deck_catalogs WHERE platform_key='integrationtestallowed0'")
            self.assertEqual(cursor.fetchone()[0],1)
        messages='\n'.join(captured.output)
        self.assertIn('Sanitize started',messages)
        self.assertIn('Sanitize preserving permitted integration',messages)
        self.assertIn('Sanitize startup cleanup staged' if startup else 'Sanitize complete: removed 1',messages)
        if not startup:
            self.assertIn('Sanitize removed device: Integration Test allowed6',messages)

    def test_sanitize_preserves_permitted_integrations_and_pending_appeals_with_assets(self):
        self.check_integration_protected_cleanup()

    def test_startup_preserves_permitted_integrations_and_pending_appeals_with_assets(self):
        self.check_integration_protected_cleanup(startup=True)

    def test_sanitize_logs_zero_removals_and_busy_deferral(self):
        self.ready()
        with self.assertLogs(self.catalog._log,level='INFO') as captured:
            self.assertEqual(self.admin.sanitize_device_database(1),0)
        self.assertTrue(any('Sanitize complete: removed 0' in line for line in captured.output))
        conn=self.connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_lock(hashtextextended('catalog-bootstrap',0))")
            with self.assertLogs(self.catalog._log,level='INFO') as captured:
                with self.assertRaises(self.admin.Busy):
                    self.admin.sanitize_device_database(1)
            self.assertTrue(any('Sanitize deferred' in line for line in captured.output))
            self.assertFalse(any('Sanitize complete' in line for line in captured.output))
        finally:
            conn.close()

    def test_sanitize_rolls_back_db_when_profile_cleanup_fails(self):
        rejected={**PROFILE, 'is_liquid_handling_robot':False}
        with self.connection() as conn,conn.cursor() as cursor:
            cursor.execute("INSERT INTO device_catalog_jobs(lookup_key,requested_name,device_id,profile) VALUES('mediajet','MEDIAJET','mediajet',%s)",(json.dumps(rejected),))
        with patch('handlers.load_handlers_config',return_value={'mediajet':rejected}),patch('handlers._save_handlers',return_value=False),self.assertLogs(self.catalog._log,level='INFO') as captured:
            with self.assertRaisesRegex(ValueError,'sanitization was cancelled'):
                self.admin.sanitize_device_database(1)
        self.assertTrue(any('Sanitize failed; cleanup cancelled' in line for line in captured.output))
        self.assertFalse(any('Sanitize complete' in line for line in captured.output))
        self.assertIsNotNone(self.catalog.find_device('mediajet'))

    def test_sanitize_requires_admin_csrf_and_refuses_active_builds(self):
        url = '/admin/devices/sanitize'
        self.assertEqual(self.client.post(url,json={}).status_code,403)
        self.login(2)
        self.assertEqual(self.client.post(url,json={},headers=self.headers).status_code,403)
        self.login(1)
        conn = self.connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_lock(hashtextextended('catalog-bootstrap',0))")
            self.assertEqual(self.client.post(url,json={},headers=self.headers).status_code,409)
        finally:
            conn.close()

    def test_restart_preserves_prepared_legacy_status_and_completed_discovery(self):
        key = self.ready()
        before = self.catalog._read('SELECT id,layout FROM deck_templates ORDER BY id')
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("UPDATE device_catalog_jobs SET profile=profile-'is_liquid_handling_robot'-'robot_evidence' WHERE lookup_key=%s",(key,))
            cursor.execute("UPDATE device_catalog_build SET status='complete',discovery_done=TRUE WHERE id=1")
            self.catalog.init_catalog_tables(cursor)
            self.catalog.init_catalog_tables(cursor)
        row = self.catalog.find_device(key)
        self.assertEqual(row['status'], 'ready')
        self.assertTrue(row['refresh_profile'])
        state = self.catalog.catalog_status()
        self.assertEqual(state['counts']['ready'], 1)
        self.assertTrue(state['available'])
        self.assertEqual((state['status'],state['discovery_done']), ('complete',True))
        self.assertEqual(self.catalog._read('SELECT id,layout FROM deck_templates ORDER BY id'),before)

    def test_admin_lists_prepared_legacy_devices_as_pending_scope_without_admitting_them(self):
        key = self.ready()
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("UPDATE device_catalog_jobs SET profile=profile-'is_liquid_handling_robot'-'robot_evidence' WHERE lookup_key=%s",(key,))
        rows = self.client.get('/admin/devices').get_json()
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['status'],'ready')
        self.assertTrue(rows[0]['scope_pending'])
        self.assertEqual(self.client.get('/devices/equipment').get_json(),[])
        self.assertEqual(self.catalog.job_status(key)['status'],'queued')

    def test_restart_recovers_prepared_entries_requeued_by_previous_scope_migration(self):
        import daily_tasks
        key = self.ready()
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("UPDATE device_catalog_jobs SET status='queued',refresh_profile=TRUE,profile=profile-'is_liquid_handling_robot'-'robot_evidence' WHERE lookup_key=%s",(key,))
            cursor.execute("UPDATE device_catalog_build SET status='building',discovery_done=FALSE WHERE id=1")
            daily_tasks.record_completion(cursor,'liquid-handler-discovery')
            self.catalog.init_catalog_tables(cursor)
        state = self.catalog.catalog_status()
        self.assertEqual(self.catalog.find_device(key)['status'],'ready')
        self.assertEqual(state['counts']['ready'],1)
        self.assertNotIn('queued',state['counts'])
        self.assertTrue(state['available'])

    def test_scope_recovery_requires_prepared_assets_and_preserves_explicit_resets(self):
        key = self.ready()
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("UPDATE device_catalog_jobs SET status='queued',reset_layout=TRUE,profile=profile-'is_liquid_handling_robot'-'robot_evidence' WHERE lookup_key=%s",(key,))
            self.catalog.init_catalog_tables(cursor)
        self.assertEqual(self.catalog.find_device(key)['status'],'queued')
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("UPDATE device_catalog_jobs SET reset_layout=FALSE WHERE lookup_key=%s",(key,))
            with patch('documentation_index.prepared_devices',return_value=set()):
                self.catalog.init_catalog_tables(cursor)
        self.assertEqual(self.catalog.find_device(key)['status'],'queued')
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute('DELETE FROM deck_templates')
            self.catalog.init_catalog_tables(cursor)
        self.assertEqual(self.catalog.find_device(key)['status'],'queued')

    def test_scope_only_verification_reuses_prepared_workspace_and_documentation(self):
        key = self.ready()
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("UPDATE device_catalog_jobs SET profile=profile-'is_liquid_handling_robot'-'robot_evidence',refresh_profile=TRUE WHERE lookup_key=%s",(key,))
        self.profile.reset_mock(); self.geometry.reset_mock(); self.docs_preload.reset_mock()
        with patch.object(self.library,'get_device_deck') as workspace:
            self.catalog._integrate(key,'test-key',automatic=True)
        self.profile.assert_called_once()
        workspace.assert_not_called();self.geometry.assert_not_called();self.docs_preload.assert_not_called()
        row = self.catalog.find_device(key)
        self.assertEqual(row['status'],'ready')
        self.assertTrue(row['profile']['is_liquid_handling_robot'])
        self.assertFalse(row['refresh_profile'])

    def test_failed_scope_check_keeps_prepared_work_and_does_not_requeue_on_restart(self):
        key = self.ready()
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("UPDATE device_catalog_jobs SET profile=profile-'is_liquid_handling_robot'-'robot_evidence',refresh_profile=TRUE WHERE lookup_key=%s",(key,))
        self.profile.side_effect=ValueError('Scope evidence temporarily unavailable')
        self.catalog._integrate(key,'test-key',automatic=True)
        with self.connection() as conn, conn.cursor() as cursor:
            self.catalog.init_catalog_tables(cursor)
        row = self.catalog.find_device(key)
        self.assertEqual(row['status'],'ready')
        self.assertFalse(row['refresh_profile'])
        self.assertIn('Scope evidence',row['error'])

    def test_legacy_scope_is_reverified_before_cached_device_is_ready(self):
        key = self.ready()
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("UPDATE device_catalog_jobs SET profile=profile-'is_liquid_handling_robot'-'robot_evidence' WHERE lookup_key=%s",(key,))
        self.assertEqual(self.catalog.job_status(key)['status'], 'queued')
        self.profile.reset_mock()
        self.catalog._integrate(key, 'test-key')
        self.profile.assert_called_once()
        self.assertEqual(self.catalog.job_status(key)['status'], 'ready')

    def test_startup_skips_completed_discovery_but_resumes_pending_work(self):
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("UPDATE device_catalog_build SET status='complete',discovery_done=TRUE WHERE id=1")
        with patch.object(self.catalog,'_submit') as submit, self.assertNoLogs(self.catalog._log,level='INFO'):
            self.start_catalog('test-key')
            self.start_catalog('test-key')  # Page refreshes repeat this check.
        submit.assert_not_called()
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("INSERT INTO device_catalog_jobs(lookup_key,requested_name) VALUES('pendinghandler','Pending handler')")
        with patch.object(self.catalog,'_submit') as submit:
            self.start_catalog('test-key')
        submit.assert_called_once_with('bootstrap',self.catalog._bootstrap,'test-key')
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("DELETE FROM device_catalog_jobs")
            cursor.execute("UPDATE device_catalog_build SET status='pending',discovery_done=FALSE WHERE id=1")
        with patch.object(self.catalog,'_submit') as submit:
            self.start_catalog('test-key')
        submit.assert_called_once_with('bootstrap',self.catalog._bootstrap,'test-key')

    def test_manual_update_history_survives_startup_and_postpones_scheduled_work(self):
        import daily_tasks
        from datetime import timedelta
        self.admin.update_device_database(1, 'test-key')
        before = self.catalog.catalog_status()['history']
        self.assertEqual(before['liquid-handler-discovery']['source'], 'manual update')
        self.assertEqual(before['liquid-handler-catalog']['source'], 'manual update')
        with patch.object(self.catalog, '_submit'):
            self.start_catalog('test-key')
        self.assertEqual(self.catalog.catalog_status()['history'], before)
        callback = Mock()
        with patch.object(daily_tasks, 'get_db_connection', side_effect=self.connection):
            daily_tasks.run_daily('liquid-handler-discovery', callback, lambda: 'test-key')
            daily_tasks.run_daily('liquid-handler-catalog', callback, lambda: 'test-key', every=timedelta(days=30))
        callback.assert_not_called()

    def test_legacy_completed_catalog_seeds_history_once_from_saved_progress(self):
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("DELETE FROM app_settings WHERE key LIKE 'daily_task:liquid-handler-%'")
            cursor.execute("UPDATE device_catalog_build SET status='complete',discovery_done=TRUE,updated_at=NOW()-INTERVAL '2 days' RETURNING updated_at")
            previous = cursor.fetchone()[0].isoformat()
            self.catalog.init_catalog_tables(cursor)
        history = self.catalog.catalog_status()['history']
        for record in history.values():
            self.assertEqual(record['attempted_at'], previous)
        with self.connection() as conn, conn.cursor() as cursor:
            self.catalog.init_catalog_tables(cursor)
        self.assertEqual(self.catalog.catalog_status()['history'], history)

    def test_discovery_batch_runs_three_at_a_time_and_preserves_each_billing_user(self):
        import api_budget
        entered,release=threading.Event(),threading.Event()
        lock=threading.Lock();active=0;maximum=0;seen={}
        def integrate(key,api_key,**options):
            nonlocal active,maximum
            with lock:
                active+=1;maximum=max(maximum,active);seen[key]=api_budget._actor.get()
                if len(seen)==3:entered.set()
            try:
                if not release.wait(5):raise RuntimeError('Test did not release builders')
            finally:
                with lock:active-=1
        rows=[{'lookup_key':str(i),'billing_user':i or None} for i in range(4)]
        with patch.object(self.catalog,'_integrate',side_effect=integrate),ThreadPoolExecutor(max_workers=1) as runner:
            batch=runner.submit(self.catalog._integrate_batch,rows,'test-key')
            try:
                self.assertTrue(entered.wait(3))
                self.assertFalse(batch.done())
                self.assertEqual(len(seen),3)
            finally:release.set()
            batch.result(timeout=5)
        self.assertEqual(maximum,3)
        self.assertEqual(seen,{'0':None,'1':1,'2':2,'3':3})

    def test_first_build_is_persistent_and_not_repeated(self):
        self.profile.return_value['features']=['Liquid handling']
        answers = [{'devices':[{'name':'Maker Model7','source':'https://manufacturer.example/manual'}], 'next_query':'other manufacturers'}, {'devices':[]}]
        with patch.object(self.catalog, 'OpenAI'), patch.object(self.catalog, '_answer', side_effect=answers) as discover:
            self.catalog._bootstrap('test-key')
            self.assertEqual(self.catalog.catalog_status()['status'], 'complete')
            self.assertEqual(self.catalog.catalog_status()['counts']['ready'], 1)
            self.catalog._bootstrap('test-key')
            self.assertEqual(discover.call_count, 2)

    def test_saved_device_validation_reuses_prepared_documentation_without_another_preload(self):
        from concurrent.futures import Future
        key = self.queue()
        self.catalog._integrate(key, 'test-key')
        future = Future()  # Documentation is still preparing when validation returns.
        with patch('documentation_index.preload_documentation', return_value=future) as preload:
            response = self.client.post('/devices/validate', json={'device':PROFILE['name']})
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(response.get_json()['device_id'], PROFILE['device_id'])
        self.assertFalse(future.done())
        preload.assert_not_called()

    def test_device_api_returns_pending_then_same_completed_model(self):
        with patch.object(self.server, 'dispatch_device', return_value={'name':PROFILE['name'],'device_id':PROFILE['device_id']}), patch.object(self.catalog, 'resume_device'):
            response = self.client.post('/devices/validate', json={'device':'Maker Model7'})
        self.assertEqual(response.status_code, 202)
        key = response.get_json()['catalog_job']
        self.catalog._integrate(key,'test-key')
        response = self.client.get('/devices/discovery/' + key)
        self.assertEqual(response.get_json()['status'], 'ready')
        with self.client.session_transaction() as session:
            self.assertEqual(session['validated_device']['device_id'], PROFILE['device_id'])

    def test_admin_endpoints_reject_nonadmins_and_missing_csrf(self):
        self.login(2)
        for path in ('/admin/users','/admin/devices','/admin/devices/anything'):
            self.assertEqual(self.client.get(path).status_code,403)
        self.assertEqual(self.client.patch('/admin/users/1',json={'first_name':'hijack'},headers=self.headers).status_code,403)
        self.login(1)
        self.assertEqual(self.client.patch('/admin/users/2',json={'first_name':'Changed'}).status_code,403)
        users = self.client.get('/admin/users').get_json()
        for user in users:
            self.assertFalse({'password','api_key','encryption_salt'} & set(user))

    def test_admin_edits_are_validated_persisted_and_audited(self):
        response = self.client.patch('/admin/users/2',json={'first_name':'Changed','admin_status':'approved'},headers=self.headers)
        self.assertEqual(response.status_code,200)
        self.assertEqual(self.client.get('/admin/users').get_json()[1]['first_name'],'Changed')
        self.assertEqual(self.client.patch('/admin/users/2',json={'password':'bad'},headers=self.headers).status_code,400)
        key = self.ready()
        changes = {'profile': {'features':['measurement','liquid-handling'], 'constraints':[{'description':'Multiple of 5 nL','unit':'nL','multiple_of':5}],
                              'output_type':'CSV method','output_format':'csv','file_extension':'.csv','programming_interface':'Method import'}}
        response = self.client.patch('/admin/devices/'+key,json=changes,headers=self.headers)
        self.assertEqual(response.status_code,200, response.get_json())
        detail = self.client.get('/admin/devices/'+key).get_json()
        self.assertEqual(detail['profile']['constraints'][0]['multiple_of'],5)
        self.assertEqual(detail['profile']['output_format'],'csv')
        self.assertEqual(self.catalog._read('SELECT COUNT(*) AS n FROM admin_audit',one=True)['n'],2)

    def test_reset_user_revokes_sessions_clears_key_and_preserves_chats(self):
        other = self.server.app.test_client(); self.login(2,other)
        response = self.client.post('/admin/users/2/reset',json={'password':'a-new-password-123'},headers=self.headers)
        self.assertEqual(response.status_code,200)
        self.assertEqual(other.get('/devices/catalog').status_code,401)
        row = self.catalog._read('SELECT session_version,api_key FROM users WHERE id=2',one=True)
        self.assertEqual(row['session_version'],1); self.assertIsNone(row['api_key'])
        self.assertEqual(self.client.post('/admin/users/3/reset',json={'password':'a-new-password-123'},headers=self.headers).status_code,400)
        self.assertEqual(self.client.patch('/admin/users/1',json={'admin_status':None},headers=self.headers).status_code,400)

    def test_reset_device_queues_fresh_profile_and_preserves_default_until_ready(self):
        key = self.ready()
        with patch.object(self.catalog,'resume_device'):
            response = self.client.post('/admin/devices/'+key+'/reset',json={},headers=self.headers)
        self.assertEqual(response.status_code,202)
        row = self.catalog.find_device(PROFILE['name'])
        self.assertEqual(row['status'],'queued'); self.assertIsNone(row['profile']); self.assertTrue(row['reset_layout'])
        self.assertEqual(len(self.catalog._read('SELECT id FROM deck_templates WHERE is_default')),1)
        self.catalog._integrate(key,'test-key')
        self.assertEqual(self.catalog.job_status(key)['status'],'ready')
        self.assertEqual(self.profile.call_count,2)
        self.assertEqual(len(self.catalog._read('SELECT id FROM deck_templates WHERE is_default')),1)

    def test_admin_cannot_edit_a_device_owned_by_an_active_builder(self):
        key = self.queue()
        conn = self.connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_lock(hashtextextended(%s,0))",('catalog-device:'+key,))
            conn.commit()
            response = self.client.patch('/admin/devices/'+key,json={'profile':{}},headers=self.headers)
            self.assertEqual(response.status_code,409)
            response = self.client.post('/admin/devices/'+key+'/reset',json={},headers=self.headers)
            self.assertEqual(response.status_code,409)
        finally:
            conn.close()

    def test_invalid_constraint_increment_and_bounds_are_rejected_before_save(self):
        key = self.ready()
        for constraint in ({'description':'bad increment','multiple_of':0},
                           {'description':'bad range','minimum':5,'maximum':1}):
            result = self.client.patch('/admin/devices/'+key,json={'profile':{'constraints':[constraint]}},headers=self.headers)
            self.assertEqual(result.status_code,400)
        self.assertEqual(self.catalog.find_device(PROFILE['name'])['profile']['constraints'][0]['multiple_of'],2.5)

    def test_admin_workspace_is_separate_and_requires_admin_access(self):
        response = self.client.get('/admin')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.headers['Cache-Control'],'no-store')
        self.assertRegex(response.data.decode(),r'/static/admin_console\.js\?v=\d+')
        for marker in (b'admin-panel-users',b'admin-panel-devices',b'admin-device-deck',b'admin-deck-stage'):
            self.assertIn(marker,response.data)
        self.assertNotIn(b'id="chat-history"',response.data)
        self.assertNotIn(b'class="admin-brand"',response.data)
        self.assertNotIn(b'class="admin-return"',response.data)
        self.assertNotIn(b'id="admin-category-cloud"',response.data)
        self.assertNotIn(b'id="admin-tab-decks"',response.data)
        self.assertNotIn(b'id="admin-deck-cloud"',response.data)
        self.assertNotIn(b'id="admin-deck-device"',response.data)
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("UPDATE device_catalog_build SET status='complete',discovery_done=TRUE WHERE id=1")
        user_page=self.client.get('/').data
        for page in (response.data,user_page):
            for marker in (b'id="app-banner"',b'id="account-menu"',b'id="settings-modal"',b'/static/account.js'):
                self.assertIn(marker,page)
        # Admin view has no User/Admin switch; the BioBot brand opens the landing page.
        self.assertNotIn(b'id="admin-workspace-link"',response.data)
        self.assertIn(b'href="/?landing=1"',response.data)
        self.assertIn(b'id="admin-workspace-link"',user_page)
        self.assertNotIn(b'id="admin-modal"',user_page)
        self.assertNotIn(b'/static/admin_console.js',user_page)
        self.login(2)
        self.assertEqual(self.client.get('/admin').status_code,403)

    def test_visual_deck_edit_changes_only_shared_default_geometry(self):
        key=self.ready()
        default=self.catalog._read('SELECT * FROM deck_templates WHERE is_default',one=True)
        private=self.library.save_copy(1,str(default['id']),'Private layout',copy.deepcopy(LAYOUT))
        updated=copy.deepcopy(LAYOUT);updated['positions'][0]['x']=15
        before_profile=self.catalog.find_device(PROFILE['name'])['profile']
        response=self.client.patch('/admin/devices/'+key+'/layout',json={'layout':updated},headers=self.headers)
        self.assertEqual(response.status_code,200,response.get_json())
        new_default=self.catalog._read('SELECT * FROM deck_templates WHERE is_default',one=True)
        self.assertEqual(new_default['id'],default['id'])
        self.assertEqual(new_default['layout']['positions'][0]['x'],15)
        private_layout=self.catalog._read('SELECT layout FROM deck_templates WHERE id=%s',(private['id'],),one=True)['layout']
        self.assertEqual(private_layout['positions'][0]['x'],10)
        self.assertEqual(self.catalog.find_device(PROFILE['name'])['profile'],before_profile)
        self.assertEqual(self.catalog._read('SELECT action FROM admin_audit ORDER BY id DESC LIMIT 1',one=True)['action'],'edit_device_layout')
        self.assertEqual(self.client.patch('/admin/devices/'+key+'/layout',json={'layout':updated}).status_code,403)
        updated['positions'][0]['x']=500
        self.assertEqual(self.client.patch('/admin/devices/'+key+'/layout',json={'layout':updated},headers=self.headers).status_code,400)
        self.login(2)
        self.assertEqual(self.client.patch('/admin/devices/'+key+'/layout',json={'layout':LAYOUT},headers=self.headers).status_code,403)

    def test_profile_reports_current_approval_and_prevents_stale_caching(self):
        self.login(2)
        response=self.client.get('/user/profile')
        self.assertEqual(response.status_code,200)
        self.assertFalse(response.get_json()['is_admin'])
        conn=self.connection()
        with conn,conn.cursor() as cursor:
            cursor.execute("UPDATE users SET admin_status='approved' WHERE id=2")
        conn.close()
        response=self.client.get('/user/profile')
        self.assertTrue(response.get_json()['is_admin'])
        self.assertEqual(response.get_json()['admin_status'],'approved')
        self.assertEqual(response.headers['Cache-Control'],'no-store')
        page=self.client.get('/').data
        self.assertIn(b'id="admin-workspace-link"',page)
        self.assertIn(b'href="/admin"',page)
        self.assertNotIn(b'awaiting approval',page)

    def test_verified_alias_reuses_model_and_layout_without_another_build(self):
        key=self.ready()
        alias=copy.deepcopy(PROFILE);alias['name']='Maker Model7 Robot';alias['aliases']=['Maker Model7 Robot']
        alias['device_id']='unstable_generated_label'
        self.profile.return_value=alias
        other=self.queue('Maker Model7 Robot')
        self.catalog._integrate(other,'test-key')
        self.assertEqual(self.catalog.find_device('Maker Model7 Robot')['lookup_key'],key)
        self.assertEqual(self.catalog.job_status(other)['catalog_job'],key)
        self.assertEqual(self.geometry.call_count,1)
        self.assertEqual(self.catalog.catalog_status()['counts']['ready'],1)
        self.assertEqual(len(self.admin.devices()),1)
        self.assertEqual(self.queue('Maker Model7 Robot'),key)

    def test_two_simultaneous_aliases_have_one_canonical_builder(self):
        original=self.queue();alias_key=self.queue('Maker Model7 Robot')
        started,finish=threading.Event(),threading.Event()
        def geometry(*args):
            started.set()
            if not finish.wait(5):raise RuntimeError('builder was not released')
            return copy.deepcopy(LAYOUT)
        self.geometry.side_effect=geometry
        with ThreadPoolExecutor(max_workers=2) as pool:
            first=pool.submit(self.catalog._integrate,original,'test-key')
            try:
                self.assertTrue(started.wait(3))
                pool.submit(self.catalog._integrate,alias_key,'test-key').result(timeout=3)
                self.assertEqual(self.geometry.call_count,1)
            finally:finish.set()
            first.result(timeout=5)
        self.assertEqual(self.catalog.job_status(original)['status'],'ready')
        self.assertEqual(self.catalog.job_status(alias_key)['catalog_job'],original)
        self.assertEqual(len(self.catalog._read('SELECT id FROM deck_templates WHERE is_default')),1)

    def test_alias_verification_preserves_administrator_profile_corrections(self):
        key=self.ready()
        changes={'profile':{'features':['custom capability'],'constraints':[{'description':'Corrected increment','unit':'nL','multiple_of':5}],
                 'output_type':'Custom method','output_format':'csv','file_extension':'.csv','programming_interface':'Corrected import'}}
        self.admin.save_device(key,changes,1)
        other=self.queue('Maker Model7 Robot');self.catalog._integrate(other,'test-key')
        saved=self.catalog.find_device(PROFILE['name'])['profile']
        self.assertEqual(saved['features'],['custom capability'])
        self.assertEqual(saved['constraints'][0]['multiple_of'],5)
        self.assertEqual(saved['output_format'],'csv')

    def test_similar_models_and_physical_variants_are_not_merged(self):
        self.ready()
        for model,variant,name in [('Model70','','Maker Model70'),('Model7','XL','Maker Model7 XL')]:
            profile=copy.deepcopy(PROFILE);profile.update(name=name,device_id=name.lower().replace(' ','_'))
            profile['identity']={'manufacturer':'Maker','model':model,'variant':variant}
            self.profile.return_value=profile
            key=self.queue(name);self.catalog._integrate(key,'test-key')
            self.assertEqual(self.catalog.job_status(key)['status'],'ready')
        self.assertEqual(len(self.admin.devices()),3)
        self.assertEqual(self.geometry.call_count,3)

    def test_legacy_reconciliation_keeps_layout_uuids_private_copies_and_protocols(self):
        import hashlib
        from psycopg2.extras import Json,RealDictCursor
        from device_identity import reconcile_existing
        key=self.ready()
        legacy_id=str(uuid.uuid4());legacy_key='makermodel7robot'
        legacy_layout=copy.deepcopy(LAYOUT);legacy_layout['positions'][0]['x']=30
        conn=self.connection()
        with conn,conn.cursor() as cursor:
            cursor.execute("INSERT INTO deck_templates(id,device_id,device_name,name,is_default,layout) VALUES (%s,'legacy_model7','Maker Model7 Robot','Legacy default',TRUE,%s)",(legacy_id,Json(legacy_layout)))
            cursor.execute("INSERT INTO device_catalog_jobs(lookup_key,requested_name,device_id,device_name,status) VALUES (%s,'Maker Model7 Robot','legacy_model7','Maker Model7','ready')",(legacy_key,))
            code='private cached protocol';digest=hashlib.sha256(code.encode()).hexdigest()
            cursor.execute("INSERT INTO deck_protocols(user_id,code_hash,device_id,template_id,binding) VALUES (1,%s,'legacy_model7',%s,%s)",(digest,legacy_id,Json({'steps':[],'positions':[],'_version':self.library.BINDING_VERSION})))
        conn.close()
        private=self.library.save_copy(1,legacy_id,'My private copy',legacy_layout)
        conn=self.connection()
        with conn,conn.cursor(cursor_factory=RealDictCursor) as cursor:reconcile_existing(cursor)
        conn.close()
        target=self.catalog.find_device('Maker Model7 Robot')
        self.assertEqual(self.catalog.find_device('Maker Model7')['lookup_key'],target['lookup_key'])
        self.assertEqual(len(self.admin.devices()),1)
        rows=self.catalog._read('SELECT id::text,device_id,is_default,owner_id,published FROM deck_templates')
        self.assertEqual(len(rows),3)
        self.assertEqual(sum(row['is_default'] for row in rows),1)
        self.assertEqual({row['device_id'] for row in rows},{target['device_id']})
        self.assertEqual(next(row for row in rows if row['id']==private['id'])['owner_id'],1)
        self.assertFalse(next(row for row in rows if row['id']==private['id'])['published'])
        state=self.library.get_deck(code,1,'test-key')
        self.assertEqual(state['_library']['selected']['id'],legacy_id)
        self.assertEqual(state['positions'][0]['x'],30)
        self.assertEqual(len(self.catalog._read('SELECT * FROM device_identity_merges')),1)
        conn=self.connection()
        with conn,conn.cursor(cursor_factory=RealDictCursor) as cursor:reconcile_existing(cursor)
        conn.close()
        self.assertEqual(len(self.catalog._read('SELECT * FROM device_identity_merges')),1)

    def test_legacy_layout_with_identical_name_and_different_id_is_reconciled(self):
        from psycopg2.extras import Json,RealDictCursor
        from device_identity import reconcile_existing
        self.ready();legacy_id=str(uuid.uuid4())
        conn=self.connection()
        with conn,conn.cursor() as cursor:
            cursor.execute("INSERT INTO deck_templates(id,device_id,device_name,name,is_default,layout) VALUES (%s,'older_model_id','Maker Model7','Older saved default',TRUE,%s)",(legacy_id,Json(LAYOUT)))
        conn.close()
        conn=self.connection()
        with conn,conn.cursor(cursor_factory=RealDictCursor) as cursor:reconcile_existing(cursor)
        conn.close()
        rows=self.catalog._read('SELECT id::text,device_id,is_default FROM deck_templates')
        self.assertEqual(len(rows),2)
        self.assertEqual(sum(row['is_default'] for row in rows),1)
        self.assertEqual(len({row['device_id'] for row in rows}),1)
        self.assertIn(legacy_id,{row['id'] for row in rows})
        self.assertEqual(len(self.admin.devices()),1)

    def test_three_way_name_bridge_reconciles_before_registering_shared_aliases(self):
        from psycopg2.extras import Json,RealDictCursor
        from device_identity import reconcile_existing
        self.ready()
        conn=self.connection()
        with conn,conn.cursor() as cursor:
            for identifier,requested in [('legacy_model7','Maker Model7'),('robot_model7','Maker Model7 Robot')]:
                key='old'+identifier.replace('_','')
                cursor.execute("INSERT INTO device_catalog_jobs(lookup_key,requested_name,device_id,device_name,status) VALUES (%s,%s,%s,'Maker Model7 Robot','ready')",(key,requested,identifier))
                cursor.execute("INSERT INTO deck_templates(id,device_id,device_name,name,is_default,layout) VALUES (%s,%s,%s,'Old default',TRUE,%s)",(str(uuid.uuid4()),identifier,requested,Json(LAYOUT)))
        conn.close()
        conn=self.connection()
        with conn,conn.cursor(cursor_factory=RealDictCursor) as cursor:reconcile_existing(cursor)
        conn.close()
        self.assertEqual(len(self.admin.devices()),1)
        self.assertEqual(len(self.catalog._read('SELECT * FROM deck_templates')),3)
        self.assertEqual(len(self.catalog._read('SELECT * FROM deck_templates WHERE is_default')),1)
        self.assertEqual(self.catalog.find_device('Maker Model7')['lookup_key'],self.catalog.find_device('Maker Model7 Robot')['lookup_key'])

    def test_identity_backfill_reuses_existing_profile_and_saved_geometry(self):
        key=self.ready()
        conn=self.connection()
        with conn,conn.cursor() as cursor:
            cursor.execute('UPDATE device_catalog_jobs SET model_key=NULL WHERE lookup_key=%s',(key,))
        conn.close()
        self.profile.reset_mock();self.geometry.reset_mock()
        self.catalog._upgrade_identities('test-key')
        self.profile.assert_not_called();self.geometry.assert_not_called()
        self.assertIsNotNone(self.catalog.find_device(PROFILE['name'])['model_key'])

    def test_imported_protocol_resolves_verified_alias_without_device_rediscovery(self):
        key=self.ready()
        other=self.queue('Maker Model7 Robot');self.catalog._integrate(other,'test-key')
        code='{"device":"Maker Model7 Robot","program":[{"device_op":{"name":"read"}}]}'
        with patch.object(self.library,'identify_device',side_effect=AssertionError('cached alias must resolve locally')):
            state=self.library.get_deck(code,1,'test-key')
        self.assertEqual(state['platform'],self.catalog.find_device(PROFILE['name'])['device_name'])
        self.assertEqual(self.geometry.call_count,1)

    def test_bootstrap_rejects_known_aliases_without_stopping_other_model_discovery(self):
        self.ready()
        alias=self.queue('Maker Model7 Robot');self.catalog._integrate(alias,'test-key')
        another=copy.deepcopy(PROFILE);another.update(name='Maker Model70',device_id='maker_model70')
        another['identity']={'manufacturer':'Maker','model':'Model70','variant':''}
        another['features']=['Liquid handling']
        self.profile.return_value=another
        batches=[{'devices':[{'name':'Maker Model7 Robot','source':'https://manufacturer.example/manual'},
                              {'name':'Maker Model70','source':'https://manufacturer.example/model70'}]},
                 {'devices':[]}]
        with patch.object(self.catalog,'OpenAI'),patch.object(self.catalog,'_answer',side_effect=batches) as search:
            self.catalog._bootstrap('test-key')
        self.assertEqual(search.call_count,2)
        self.assertEqual(len(self.admin.devices()),2)
        self.assertEqual(self.geometry.call_count,2)
        self.assertIn('Maker Model7 Robot',search.call_args_list[0].args[2]['known_devices'])

    def test_discovery_stops_after_first_round_containing_only_known_models(self):
        key=self.ready()
        self.profile.reset_mock()
        with patch.object(self.catalog,'OpenAI'),patch.object(self.catalog,'_answer',side_effect=[
            {'devices':[{'name':PROFILE['name'],'source':'https://manufacturer.example/manual'}],
             'next_query':'another search'},AssertionError('No further search is needed')]) as search:
            self.catalog._bootstrap('test-key')
        search.assert_called_once()
        self.profile.assert_not_called()
        self.assertEqual(self.catalog.find_device(key)['status'],'ready')
        state=self.catalog._read('SELECT status,discovery_done,rounds FROM device_catalog_build WHERE id=1',one=True)
        self.assertEqual((state['status'],state['discovery_done'],state['rounds']),('complete',True,1))

    def test_discovery_stops_after_first_round_with_only_outside_shortlist_candidates(self):
        with self.real_automatic_scope(),patch.object(self.catalog,'OpenAI'),patch.object(self.catalog,'_answer',side_effect=[
            {'devices':[{'name':'Agilent AssayMAP Bravo G5571AA','source':'https://manufacturer.example/manual'}]},
            AssertionError('No further search is needed')]) as search:
            self.catalog._bootstrap('test-key')
        search.assert_called_once()
        self.profile.assert_not_called()
        self.assertIsNone(self.catalog.find_device('Agilent AssayMAP Bravo G5571AA'))
        self.assertEqual(self.catalog.catalog_status()['status'],'complete')

    def test_equipment_categories_infer_from_capabilities_and_save_custom_corrections(self):
        key=self.ready()
        self.assertEqual(self.admin.devices()[0]['categories'],['Analysis & detection'])
        result=self.client.patch('/admin/devices/'+key,json={'profile':{'categories':[' Custom family ', 'custom family', 'liquid HANDLING']}},headers=self.headers)
        self.assertEqual(result.status_code,200,result.get_json())
        expected=['Custom family','Liquid handling']
        self.assertEqual(self.catalog.find_device(PROFILE['name'])['profile']['categories'],expected)
        self.assertEqual(self.admin.devices()[0]['categories'],expected)
        self.assertEqual(self.admin.device_detail(key)['profile']['categories'],expected)
        self.assertEqual(len(self.admin.devices()),1)
        invalid=self.client.patch('/admin/devices/'+key,json={'profile':{'categories':'bad'}},headers=self.headers)
        self.assertEqual(invalid.status_code,400)
        self.assertEqual(self.admin.devices()[0]['categories'],expected)

    def test_legacy_identifier_and_partial_catalog_profiles_keep_local_capabilities(self):
        key=self.ready()
        conn=self.connection()
        with conn,conn.cursor() as cursor:
            cursor.execute("UPDATE device_catalog_jobs SET profile=%s WHERE lookup_key=%s", ('{"sources":[]}',key))
        conn.close()
        local={**copy.deepcopy(PROFILE),'features':['Acoustic droplet ejection']}
        with patch('handlers.load_handlers_config',return_value={'maker_model_7':local}):
            self.assertEqual(self.admin.devices()[0]['categories'],['Liquid handling'])
            self.assertEqual(self.admin.device_detail(key)['profile']['features'],local['features'])
            check=self.connection()
            with check,check.cursor() as cursor:
                cursor.execute("UPDATE device_catalog_jobs SET profile=%s WHERE lookup_key=%s", ('{"categories":[]}',key))
            check.close()
            self.assertEqual(self.admin.devices()[0]['categories'],[])

    def test_unclassified_build_fails_before_geometry_and_can_retry_to_ready(self):
        profile=copy.deepcopy(PROFILE)
        profile.update(features=[],categories=['Uncategorized'],programming_interface='Documented method import')
        self.profile.return_value=profile
        key=self.queue()
        self.catalog._integrate(key,'test-key')
        state=self.catalog.job_status(key)
        self.assertEqual(state['status'],'failed')
        self.assertIn('equipment category',state['error'])
        self.geometry.assert_not_called()
        self.profile.return_value=copy.deepcopy(PROFILE)
        self.assertEqual(self.queue(),key)
        self.catalog._integrate(key,'test-key')
        self.assertEqual(self.catalog.job_status(key)['status'],'ready')
        self.assertEqual(self.catalog.find_device(PROFILE['name'])['profile']['categories'],['Analysis & detection'])

    def test_interrupted_unclassified_profile_cannot_bypass_build_category_check(self):
        from psycopg2.extras import Json
        key=self.queue()
        incomplete=copy.deepcopy(PROFILE);incomplete.update(features=[],categories=[])
        conn=self.connection()
        with conn,conn.cursor() as cursor:
            cursor.execute("UPDATE device_catalog_jobs SET status='building',profile=%s WHERE lookup_key=%s",(Json(incomplete),key))
        conn.close()
        self.profile.return_value=incomplete
        self.profile.reset_mock()
        self.catalog._integrate(key,'test-key')
        self.assertEqual(self.catalog.job_status(key)['status'],'failed')
        self.geometry.assert_not_called()
        self.profile.assert_called_once()

    def test_reset_database_removes_devices_and_restarts_empty_preserving_private_work(self):
        from psycopg2.extras import Json
        import handlers, device_series
        key=self.ready()
        self.queue('Maker Model7 Robot');self.catalog._integrate('makermodel7robot','test-key')
        default=self.catalog._read('SELECT * FROM deck_templates WHERE is_default',one=True)
        private=self.library.save_copy(1,str(default['id']),'Keep my deck',copy.deepcopy(LAYOUT))
        code='saved protocol'
        conn=self.connection()
        with conn,conn.cursor() as cursor:
            cursor.execute("INSERT INTO deck_protocols(user_id,code_hash,device_id,template_id,binding) VALUES(1,%s,%s,%s,%s)",
                           (hashlib.sha256(code.encode()).hexdigest(),PROFILE['device_id'],default['id'],Json({'_version':self.library.BINDING_VERSION,'steps':[]})))
            cursor.execute("INSERT INTO deck_protocols(user_id,code_hash,device_id,template_id,binding) VALUES(2,%s,%s,%s,%s)",
                           (hashlib.sha256(code.encode()).hexdigest(),PROFILE['device_id'],default['id'],Json({'_version':self.library.BINDING_VERSION,'steps':[]})))
            cursor.execute("INSERT INTO deck_catalogs(platform_key,position_type,catalog) VALUES('maker','labware','{}')")
        conn.close()
        handlers._save_handlers({'old-device':{'name':'Old device'}})
        device_series.CACHE_PATH.write_text('{"old-series":{}}')
        def snapshot(table):
            return self.catalog._read(f"SELECT COALESCE(jsonb_agg(to_jsonb(t) ORDER BY to_jsonb(t)::text),'[]'::jsonb) AS data FROM {table} t",one=True)['data']
        before={table:snapshot(table) for table in ('users','chat_names','saved_protocols')}
        with patch.object(self.catalog,'start_catalog') as start:
            response=self.client.post('/admin/devices/reset',json={'confirm':'RESET DB'},headers=self.headers)
        self.assertEqual(response.status_code,202,response.get_json())
        self.assertEqual(response.json['removed'],1)
        self.assertEqual(response.json['queued'],0)
        start.assert_called_once_with('test-only',force=True)
        for table in ('device_catalog_jobs','device_catalog_aliases','device_identity_merges','deck_catalogs'):
            self.assertEqual(snapshot(table),[],table)
        self.assertEqual(self.admin.devices(),[])
        self.assertEqual(self.client.get('/devices/equipment').json,[])
        self.assertEqual(handlers.load_handlers_config(),{})
        self.assertFalse(device_series.CACHE_PATH.exists())
        for table in before:self.assertEqual(snapshot(table),before[table],table)
        templates=snapshot('deck_templates')
        self.assertTrue(all(not row['is_default'] for row in templates))
        self.assertTrue(any(row['id']==private['id'] and row['layout']==self.library.clean_layout(LAYOUT) for row in templates))
        state=self.library.get_deck(code,1,'test-key')
        self.assertEqual(state['platform'],PROFILE['name'])
        self.assertEqual(state['workspace'],LAYOUT['workspace'])
        other=self.library.get_deck(code,2,'test-key')
        self.assertEqual(state['_library']['selected']['owner_id'],1)
        self.assertEqual(other['_library']['selected']['owner_id'],2)
        self.assertNotEqual(state['_library']['selected']['id'],other['_library']['selected']['id'])
        conn=self.connection()
        with conn,conn.cursor() as cursor:
            cursor.execute("UPDATE deck_protocols SET binding=jsonb_set(binding,'{_version}','0') WHERE user_id=1")
        conn.close()
        with patch.object(self.library,'bind_protocol',return_value={'steps':[]}) as bind:
            upgraded=self.library.get_deck(code,1,'test-key',refresh_parameters=True)
        self.assertEqual(bind.call_args.args[1]['workspace'],LAYOUT['workspace'])
        self.assertEqual(upgraded['_library']['selected']['id'],state['_library']['selected']['id'])
        self.assertEqual(self.admin.devices(),[])
        self.profile.reset_mock()
        with patch.object(self.catalog,'OpenAI'),patch.object(self.catalog,'_answer',return_value={'devices':[]}):
            self.catalog._bootstrap('test-key')
        self.profile.assert_not_called()
        self.assertEqual(self.catalog.catalog_status()['status'],'complete')
        self.assertEqual(self.admin.devices(),[])
        self.config.init_db()
        self.assertEqual(self.admin.devices(),[])

    def test_reset_database_rolls_back_if_clearing_profile_registry_fails(self):
        key=self.ready()
        with patch('handlers._save_handlers',return_value=False),patch.object(self.catalog,'start_catalog') as start:
            result=self.client.post('/admin/devices/reset',json={'confirm':'RESET DB'},headers=self.headers)
        self.assertEqual(result.status_code,400)
        self.assertEqual(self.catalog.job_status(key)['status'],'ready')
        self.assertTrue(self.catalog._read('SELECT 1 FROM deck_templates WHERE is_default'))
        start.assert_not_called()

    def test_reset_database_cannot_clear_a_live_protocol_task(self):
        key=self.ready(); run_id=str(uuid.uuid4())
        owner=self.connection()
        try:
            with owner,owner.cursor() as cursor:
                cursor.execute("INSERT INTO chat_names(chat_id,user_id,name) VALUES('active-reset-test',1,'active')")
                cursor.execute("INSERT INTO chat_runs(chat_id,id,user_id) VALUES('active-reset-test',%s,1)",(run_id,))
                cursor.execute('SELECT pg_advisory_lock(hashtextextended(%s,0))',('chat-run:'+run_id,))
            result=self.client.post('/admin/devices/reset',json={'confirm':'RESET DB'},headers=self.headers)
            self.assertEqual(result.status_code,409)
            self.assertEqual(self.catalog.job_status(key)['status'],'ready')
        finally:owner.close()

    def test_reset_database_requires_admin_csrf_and_drains_active_builders(self):
        key=self.ready()
        url='/admin/devices/reset'
        self.assertEqual(self.client.post(url,json={'confirm':'RESET DB'}).status_code,403)
        self.assertEqual(self.client.post(url,json={},headers=self.headers).status_code,400)
        self.login(2)
        self.assertEqual(self.client.post(url,json={'confirm':'RESET DB'},headers=self.headers).status_code,403)
        self.login(1)
        conn=self.connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_lock_shared(hashtextextended('catalog-reset',0))")
            conn.commit()
            with patch.object(self.catalog,'_submit') as submit:
                result=self.client.post(url,json={'confirm':'RESET DB'},headers=self.headers)
            self.assertEqual(result.status_code,202,result.get_json())
            self.assertTrue(self.catalog.reset_pending())
            self.assertEqual(self.admin.devices(),[])
            self.assertEqual(self.catalog.catalog_status()['status'],'resetting')
            submit.assert_called_once()
            # New builders stop while the old builder drains.
            self.profile.reset_mock()
            self.catalog._integrate(key,'test-key')
            self.profile.assert_not_called()
        finally:conn.close()
        with patch.object(self.catalog,'start_catalog') as start:
            self.catalog._finish_reset('test-key')
        start.assert_called_once_with('test-key',force=True)
        self.assertFalse(self.catalog.reset_pending())
        self.assertIsNone(self.catalog.find_device(key))
        self.assertEqual(self.admin.devices(),[])

    def test_online_update_checks_ready_devices_and_refreshes_metadata_without_rebuilding_decks(self):
        key=self.ready()
        before=self.catalog._read('SELECT id,layout FROM deck_templates ORDER BY id')
        updated=copy.deepcopy(PROFILE);updated.update(output_type='CSV method',output_format='csv',file_extension='.csv')
        updated['sources'].append({'url':'https://manufacturer.example/new-manual','claim':'Updated method format'})
        self.profile.return_value=updated;self.profile.reset_mock();self.geometry.reset_mock()
        with patch.object(self.catalog,'start_catalog') as start:
            response=self.client.post('/admin/devices/update',json={},headers=self.headers)
        self.assertEqual(response.status_code,202,response.get_json())
        start.assert_called_once_with('test-only',force=True)
        self.assertEqual(self.catalog.job_status(key)['status'],'ready')
        self.assertEqual(self.catalog.catalog_status()['updating'],1)
        with patch.object(self.catalog,'OpenAI'),patch.object(self.catalog,'_answer',return_value={'devices':[]}):
            self.catalog._bootstrap('test-key')
        self.profile.assert_called_once()
        self.assertEqual(self.catalog.find_device(PROFILE['name'])['profile']['output_format'],'csv')
        self.assertEqual(self.catalog.catalog_status()['updating'],0)
        self.assertIsNotNone(self.catalog.find_device(PROFILE['name'])['checked_at'])
        self.assertEqual(self.catalog._read('SELECT id,layout FROM deck_templates ORDER BY id'),before)
        self.geometry.assert_not_called()

    def test_online_update_preserves_admin_corrections_and_keeps_ready_device_on_check_failure(self):
        key=self.ready()
        self.admin.save_device(key,{'profile':{'features':['Administrator correction']}},1)
        updated=copy.deepcopy(PROFILE);updated.update(features=['New online feature'],categories=['Analysis & detection'])
        updated['sources'].append({'url':'https://manufacturer.example/update','claim':'New reference'})
        self.profile.return_value=updated
        self.catalog._integrate(key,'test-key',check_updates=True)
        row=self.catalog.find_device(PROFILE['name'])
        self.assertEqual(row['profile']['features'],['Administrator correction'])
        self.assertIn(updated['sources'][-1],row['profile']['sources'])
        before=row['profile']
        self.profile.side_effect=ValueError('Official sources temporarily unavailable')
        self.catalog._integrate(key,'test-key',check_updates=True)
        row=self.catalog.find_device(PROFILE['name'])
        self.assertEqual(row['status'],'ready');self.assertEqual(row['profile'],before)
        self.assertIn('temporarily unavailable',row['error'])
        self.assertEqual(self.catalog.catalog_status()['update_errors'],1)

    def test_online_update_finds_new_models_after_initial_inventory_limit_is_reached(self):
        self.ready()
        another=copy.deepcopy(PROFILE);another.update(name='Maker Model70',device_id='maker_model70')
        another['identity']={'manufacturer':'Maker','model':'Model70','variant':''}
        another['features']=['Liquid handling']
        self.profile.side_effect=lambda name,key: copy.deepcopy(another if name=='Maker Model70' else PROFILE)
        with patch.dict(os.environ,{'BIOBOT_CATALOG_INITIAL_LIMIT':'1'}):
            response=self.client.post('/admin/devices/update',json={},headers=self.headers)
            self.assertEqual(response.status_code,202)
            with patch.object(self.catalog,'OpenAI'),patch.object(self.catalog,'_answer',side_effect=[{'devices':[{'name':'Maker Model70','source':'https://manufacturer.example/model70'}]},{'devices':[]}]) as search:
                self.catalog._bootstrap('test-key')
        self.assertEqual(search.call_count,2)
        self.assertEqual(len(self.admin.devices()),2)
        self.assertEqual(self.catalog.catalog_status()['counts']['ready'],2)

    def test_online_update_requires_admin_csrf_and_refuses_active_catalog_work(self):
        key=self.ready();url='/admin/devices/update'
        self.assertEqual(self.client.post(url,json={}).status_code,403)
        self.login(2)
        self.assertEqual(self.client.post(url,json={},headers=self.headers).status_code,403)
        self.login(1)
        conn=self.connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_lock_shared(hashtextextended('catalog-reset',0))")
            conn.commit()
            self.assertEqual(self.client.post(url,json={},headers=self.headers).status_code,409)
            self.assertFalse(self.catalog.find_device(PROFILE['name'])['refresh_profile'])
        finally:conn.close()

    def test_device_documentation_is_readable_by_users_but_private_code_is_not_shared(self):
        import device_documentation
        self.ready()
        folder=self.runtime/'data/docs/device';folder.mkdir(parents=True)
        (folder/'manual.txt').write_text('Public transfer instructions <script>example</script>')
        (folder/'codes').mkdir();(folder/'codes/private.txt').write_text('Private protocol')
        profile={'name':PROFILE['name'],'docs_path':'data/docs/device','store_path':'index.pkl'}
        with patch.object(device_documentation,'SCRIPT_DIR',self.runtime),patch('handlers.load_handlers_config',return_value={PROFILE['device_id']:profile}):
            self.login(2)
            response=self.client.get('/devices/documentation',query_string={'device':PROFILE['name'],'q':'transfer'})
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json['total'],1)
            self.assertEqual(response.headers['Cache-Control'],'no-store')
            params={'device':PROFILE['name'],'file':'manual.txt'}
            download=self.client.get('/devices/documentation/file',query_string=params)
            self.assertEqual(download.status_code,200)
            self.assertIn('attachment',download.headers['Content-Disposition'])
            download.close()
            preview=self.client.get('/devices/documentation/file',query_string={**params,'view':'1'})
            self.assertIn('<script>example</script>',preview.json['text'])
            for name in ('codes/private.txt','../manual.txt','index.pkl'):
                self.assertEqual(self.client.get('/devices/documentation/file',query_string={**params,'file':name}).status_code,404)
            with self.client.session_transaction() as session:session.clear()
            self.assertEqual(self.client.get('/devices/documentation',query_string={'device':PROFILE['name']}).status_code,403)
            self.assertEqual(self.client.get('/devices/documentation/file',query_string=params).status_code,403)

    def test_landing_equipment_catalog_is_available_to_users_and_exposes_only_ready_public_fields(self):
        key=self.ready()
        alias=self.queue('Maker Model7 Robot');self.catalog._integrate(alias,'test-key')
        self.queue('Model still being prepared')
        self.login(2)
        response=self.client.get('/devices/equipment')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.headers['Cache-Control'],'no-store')
        rows=response.get_json();self.assertEqual(len(rows),1)
        self.assertEqual(set(rows[0]),{'key','name','categories','status','manufacturer','model','search_terms'})
        self.assertEqual(rows[0]['categories'],['Analysis & detection'])
        self.assertEqual(rows[0]['key'],key)
        self.assertEqual(rows[0]['status'],'ready')
        self.assertIn('measurement',rows[0]['search_terms'])
        with self.client.session_transaction() as session:session.clear()
        self.assertEqual(self.client.get('/devices/equipment').status_code,403)

    def test_reviewed_model_correction_moves_default_bindings_but_preserves_private_layouts(self):
        from psycopg2.extras import Json,RealDictCursor
        from device_identity import correct_model_assignment
        target=self.ready()
        legacy='makerfamily';old_id=str(uuid.uuid4())
        old_layout=copy.deepcopy(LAYOUT);old_layout['positions'][0]['id']='old stage'
        conn=self.connection()
        with conn,conn.cursor() as q:
            q.execute("INSERT INTO device_catalog_jobs(lookup_key,requested_name,device_id,device_name,status,model_key) VALUES (%s,'Maker family','family','Maker family','ready','family-identity')",(legacy,))
            q.execute("INSERT INTO deck_templates(id,device_id,device_name,name,is_default,layout) VALUES (%s,'family','Maker family','Old default',TRUE,%s)",(old_id,Json(old_layout)))
            q.execute("INSERT INTO deck_protocols(user_id,code_hash,device_id,template_id,binding) VALUES (1,'reviewed-correction','family',%s,%s)",(old_id,Json({'positions':[{'id':'old stage','labware':'sample'}],'steps':[{'source':{'slot':'old stage'}}]})))
        conn.close()
        private=self.library.save_copy(1,old_id,'Private unchanged',old_layout)
        conn=self.connection()
        with conn,conn.cursor(cursor_factory=RealDictCursor) as q:
            correct_model_assignment(q,legacy,target,{'old stage':'stage'},'Reviewed manufacturer manual + user-selected exact model')
        conn.close()
        binding=self.catalog._read("SELECT template_id,binding FROM deck_protocols WHERE code_hash='reviewed-correction'",one=True)
        canonical=self.catalog._read('SELECT id FROM deck_templates WHERE device_id=%s AND is_default',(self.catalog.find_device(PROFILE['name'])['device_id'],),one=True)
        self.assertEqual(binding['template_id'],canonical['id'])
        self.assertEqual(binding['binding']['positions'][0]['id'],'stage')
        self.assertEqual(binding['binding']['steps'][0]['source']['slot'],'stage')
        self.assertEqual(self.catalog._read('SELECT layout FROM deck_templates WHERE id=%s',(private['id'],),one=True)['layout'],self.library.clean_layout(old_layout))
        self.assertEqual(len(self.admin.devices()),1)
        self.assertTrue(self.catalog._read('SELECT previous_record FROM device_identity_merges',one=True)['previous_record']['correction_evidence'])

    def test_discovery_requires_an_exact_model_and_rejects_product_family_decks(self):
        for scope in [None,'family']:
            profile=copy.deepcopy(PROFILE)
            if scope:profile.update(model_scope=scope,family_models=['Maker Model7','Maker Model7T'])
            with patch.object(self.catalog,'OpenAI'),patch.object(self.catalog,'_answer',return_value=profile):
                with self.assertRaises(ValueError):self.discover_profile('Maker family','test-key')

    def test_catalog_transfer_physics_is_exposed_to_new_and_cached_protocol_decks(self):
        profile=copy.deepcopy(PROFILE)
        profile['features']=['Acoustic droplet ejection']
        profile['constraints'][0]['name']='Drop transfer resolution'
        profile['constraints'][0]['source']='manufacturer manual'
        self.profile.return_value=profile
        self.ready()
        state=self.library.get_device_deck(PROFILE['name'],1,'test-key')
        self.assertEqual(state['_transfer_physics']['droplet_volume_nl'],2.5)
        code='{"device":"Maker Model7","program":[{"device_op":{"name":"read"}}]}'
        for _ in range(2):
            state=self.library.get_deck(code,1,'test-key')
            self.assertEqual(state['_transfer_physics']['droplet_volume_nl'],2.5)

    def test_landing_keeps_saved_layout_and_categories_after_discovery_failure(self):
        key=self.ready()
        conn=self.connection()
        with conn,conn.cursor() as cursor:
            cursor.execute("UPDATE device_catalog_jobs SET status='failed',reset_layout=TRUE,error='Interrupted' WHERE lookup_key=%s",(key,))
        conn.close()
        self.login(2)
        with patch('handlers.load_handlers_config',return_value={PROFILE['device_id']:copy.deepcopy(PROFILE)}):
            rows=self.client.get('/devices/equipment').get_json()
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['status'],'local')
        self.assertEqual(rows[0]['categories'],['Analysis & detection'])
        self.assertEqual(rows[0]['name'],PROFILE['name'])

    def test_series_clarification_adds_online_variants_even_when_saved_models_match(self):
        from engine import DeviceIncomplete
        from psycopg2.extras import Json
        conn=self.connection()
        with conn,conn.cursor() as cursor:
            for model in ('10','20'):
                name='Maker SeriesA '+model
                cursor.execute('INSERT INTO deck_templates (id,device_id,device_name,name,is_default,layout) VALUES (%s,%s,%s,%s,TRUE,%s)',
                               (str(uuid.uuid4()),'maker_seriesa_'+model,name,name,Json(LAYOUT)))
        conn.close()
        with patch.object(self.server,'_deck_request_context',return_value=('test-key',None)), \
             patch.object(self.server,'dispatch_device',side_effect=DeviceIncomplete('Specify the exact model.','SeriesA')), \
             patch('engine.list_device_models',return_value=['Maker SeriesA 10T','Maker SeriesA 10T Plus']) as online, patch('device_series.series_choices',return_value=[]), \
             patch.object(self.catalog,'request_device') as register:
            response=self.client.post('/devices/validate',json={'device':'SeriesA'})
        self.assertEqual(response.status_code,200,response.get_json())
        data=response.get_json()
        self.assertEqual(data['scope'],'series')
        self.assertEqual(data['query'],'SeriesA')
        self.assertEqual(data['options'],['Maker SeriesA 10T','Maker SeriesA 10T Plus','Maker SeriesA 10','Maker SeriesA 20'])
        self.assertEqual(data['options_source'],'online')
        online.assert_called_once_with('SeriesA','test-key')
        register.assert_not_called()

    def test_unknown_series_preserves_query_and_labels_online_choices_without_registering_them(self):
        from engine import DeviceIncomplete
        with patch.object(self.server,'_deck_request_context',return_value=('test-key',None)), \
             patch.object(self.server,'dispatch_device',side_effect=DeviceIncomplete('Specify the exact model.','SeriesA')), \
             patch('engine.list_device_models',return_value=['Maker SeriesA 10']) as online, \
             patch('device_series.series_choices',return_value=[]), patch.object(self.catalog,'request_device') as register:
            data=self.client.post('/devices/validate',json={'device':'SeriesA'}).get_json()
        online.assert_called_once_with('SeriesA','test-key')
        self.assertEqual(data['scope'],'series')
        self.assertEqual(data['options_source'],'online')
        register.assert_not_called()


    def test_series_choices_are_navigation_metadata_and_do_not_create_physical_devices(self):
        from engine import DeviceIncomplete
        group={'kind':'series','name':'Maker A Series','programming_interface':'Shared API','protocol_format':'Transfer schema',
               'members':[{'kind':'model','name':'Maker A10'},{'kind':'model','name':'Maker A10T Plus'}]}
        with patch.object(self.server,'_deck_request_context',return_value=('test-key',None)), \
             patch.object(self.server,'dispatch_device',side_effect=DeviceIncomplete('Specify the exact model.','Maker A')), \
             patch('device_series.series_choices',return_value=[group]) as groups, \
             patch.object(self.catalog,'request_device') as register:
            response=self.client.post('/devices/validate',json={'device':'Maker A'})
        self.assertEqual(response.status_code,200,response.get_json())
        self.assertEqual(response.get_json()['choices'],[group])
        self.assertEqual(response.get_json()['options'],['Maker A10','Maker A10T Plus'])
        self.assertEqual(groups.call_args.args[0],'Maker A')
        register.assert_not_called()
        conn=self.connection()
        with conn,conn.cursor() as cursor:
            cursor.execute('SELECT COUNT(*) FROM deck_templates')
            self.assertEqual(cursor.fetchone()[0],0)
        conn.close()

    def test_discovered_family_returns_model_choices_without_creating_a_deck_or_retrying(self):
        key = self.queue('Maker A Family')
        self.profile.side_effect = self.catalog.DeviceFamily('Maker A Family', ['A10', 'A20'])
        self.catalog._integrate(key, 'test-key')
        with patch.object(self.catalog, 'resume_device') as resume:
            response = self.client.post('/devices/validate', json={'device':'Maker A Family'})
        data = response.get_json()
        self.assertTrue(data['incomplete'], data)
        self.assertEqual(data['options'], ['Maker A Family A10', 'Maker A Family A20'])
        self.assertEqual(self.catalog.job_status(key)['options'], data['options'])
        resume.assert_not_called()
        self.geometry.assert_not_called()
        suggestions = self.client.get('/devices/equipment?series=1').get_json()
        # Unverified families are navigation suggestions, not supported physical devices.
        self.assertEqual(suggestions, [])

    def test_legacy_family_error_becomes_choices_without_online_rediscovery(self):
        key = self.queue('Maker Old Family')
        conn = self.connection()
        with conn, conn.cursor() as cursor:
            cursor.execute("UPDATE device_catalog_jobs SET status='failed',error=%s WHERE lookup_key=%s",
                           (self.catalog.FAMILY_MESSAGE + ': X10, X20', key))
        conn.close()
        with patch.object(self.catalog, 'resume_device') as resume:
            data = self.client.post('/devices/validate', json={'device':'Maker Old Family'}).get_json()
        self.assertTrue(data['incomplete'], data)
        self.assertEqual(data['options'], ['Maker Old Family X10','Maker Old Family X20'])
        resume.assert_not_called()
        self.profile.assert_not_called()

    def test_description_discovery_offers_cross_manufacturer_models_without_registering(self):
        from engine import DeviceIncomplete
        with patch.object(self.server,'_deck_request_context',return_value=('test-key',None)), \
             patch.object(self.server,'dispatch_device',side_effect=DeviceIncomplete('Choose a model.','plate reader','description')), \
             patch('engine.list_device_models',return_value=['Maker A10','Other B20']) as discover, \
             patch('device_series.series_choices') as groups, patch.object(self.catalog,'request_device') as register:
            response=self.client.post('/devices/validate',json={'device':'plate reader'})
        self.assertEqual(response.status_code,200,response.get_json())
        self.assertEqual(response.get_json()['options'],['Maker A10','Other B20'])
        discover.assert_called_once_with('plate reader','test-key',scope='description')
        groups.assert_not_called()
        register.assert_not_called()

    def test_combined_prompt_retains_protocol_intent_with_a_cached_device(self):
        self.ready()
        prompt = 'Dilute DNA using Maker Model7'
        with patch.object(self.server,'_deck_request_context',return_value=('test-key',None)), \
             patch.object(self.server,'dispatch_device',return_value={'name':PROFILE['name'],
                          'device_id':PROFILE['device_id'],'has_protocol_request':True}) as dispatch, \
             patch('documentation_index.preload_documentation'):
            result = self.client.post('/devices/validate',json={'device':PROFILE['name'],'prompt':prompt})
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.json['has_protocol_request'])
        self.assertEqual(result.json['name'], PROFILE['name'])
        self.assertEqual(dispatch.call_args.args[0], prompt)

    def test_device_preparation_is_private_history_and_reopens_the_same_chat(self):
        with patch.object(self.server,'_deck_request_context',return_value=('test-key',None)), \
             patch.object(self.server,'dispatch_device',return_value={'name':PROFILE['name'],'device_id':PROFILE['device_id']}), \
             patch.object(self.catalog,'resume_device'):
            first=self.client.post('/devices/validate',json={'device':PROFILE['name']}).get_json()
            second=self.client.post('/devices/validate',json={'device':PROFILE['name']}).get_json()
        self.assertEqual(first['chat_id'],second['chat_id'])
        history=self.client.get('/chats').get_json()
        self.assertEqual(len(history),1)
        self.assertEqual(history[0]['chat_id'],first['chat_id'])
        self.assertEqual(history[0]['preparation']['status'],'running')
        self.assertIsNone(history[0]['run'])  # This is device preparation, not a prompt to replay.
        self.client.post('/chat/'+first['chat_id']+'/read')
        self.assertFalse(self.client.get('/chats').get_json()[0]['preparation']['seen'])
        self.login(2)
        self.assertEqual(self.client.get('/chats').get_json(),[])
        self.assertEqual(self.client.get('/chat/'+first['chat_id']).status_code,404)
        self.login(1)
        self.catalog._integrate(first['catalog_job'],'test-key')
        history=self.client.get('/chats').get_json()
        self.assertEqual(history[0]['preparation']['status'],'done')
        self.assertFalse(history[0]['preparation']['seen'])
        self.client.post('/chat/'+first['chat_id']+'/read')
        self.assertTrue(self.client.get('/chats').get_json()[0]['preparation']['seen'])
        with patch.object(self.server,'_deck_request_context',return_value=('test-key',None)), patch('documentation_index.preload_documentation'):
            opened=self.client.post('/chat/'+first['chat_id']+'/device',json={'device':PROFILE['name']})
        self.assertEqual(opened.status_code,200,opened.get_json())
        self.assertEqual(opened.get_json()['platform'],PROFILE['name'])
        self.assertIsNone(self.client.get('/chats').get_json()[0]['preparation'])

    def test_failed_preparation_stays_in_history_with_an_error(self):
        with patch.object(self.server,'_deck_request_context',return_value=('test-key',None)), \
             patch.object(self.server,'dispatch_device',return_value={'name':PROFILE['name'],'device_id':PROFILE['device_id']}), \
             patch.object(self.catalog,'resume_device'):
            result=self.client.post('/devices/validate',json={'device':PROFILE['name']}).get_json()
        self.profile.side_effect=ValueError('Could not verify this device.')
        self.catalog._integrate(result['catalog_job'],'test-key')
        history=self.client.get('/chats').get_json()
        self.assertEqual(history[0]['chat_id'],result['chat_id'])
        self.assertEqual(history[0]['preparation']['status'],'error')

    def test_catalog_search_retries_a_transient_api_timeout(self):
        import httpx
        from openai import OpenAI
        calls=[]
        def respond(request):
            calls.append(request)
            if len(calls)==1:
                raise httpx.ReadTimeout('Temporary timeout',request=request)
            return httpx.Response(200,json={'id':'response-search','object':'response','created_at':0,'model':'test-model',
                'output':[{'type':'message','id':'message-search','role':'assistant','status':'completed',
                           'content':[{'type':'output_text','text':json.dumps({'devices':[],'next_query':''}),'annotations':[]}]}]})
        with httpx.Client(transport=httpx.MockTransport(respond)) as http:
            with patch.object(self.catalog,'OpenAI',side_effect=lambda **kwargs:OpenAI(**kwargs,http_client=http)):
                self.catalog._bootstrap('test-key')
        self.assertEqual(len(calls),2)
        self.assertEqual(self.catalog.catalog_status()['status'],'complete')

    def test_exhausted_catalog_timeout_preserves_progress_and_ready_device_access(self):
        import httpx
        from openai import OpenAI
        key=self.ready()
        calls=[]
        before=self.catalog._read('SELECT id,layout FROM deck_templates ORDER BY id')
        with self.connection() as conn, conn.cursor() as cursor:
            cursor.execute("DELETE FROM app_settings WHERE key LIKE 'daily_task:liquid-handler-%'")
            cursor.execute("UPDATE device_catalog_build SET rounds=1,next_query='saved continuation',target_count=150,discovery_done=FALSE WHERE id=1")
        def respond(request):
            calls.append(request)
            raise httpx.ReadTimeout('Temporary timeout',request=request)
        with httpx.Client(transport=httpx.MockTransport(respond)) as http:
            with patch.object(self.catalog,'OpenAI',side_effect=lambda **kwargs:OpenAI(**kwargs,http_client=http)),self.assertLogs(self.catalog._log,level='WARNING') as logs:
                self.catalog._bootstrap('test-key')
        self.assertEqual(len(calls),3)
        self.assertTrue(any('Saved ready devices remain available' in line for line in logs.output))
        row=self.catalog._read('SELECT status,rounds,next_query,target_count,discovery_done FROM device_catalog_build WHERE id=1',one=True)
        self.assertEqual((row['status'],row['rounds'],row['next_query'],row['target_count'],row['discovery_done']),('failed',1,'saved continuation',150,False))
        self.assertEqual(self.catalog.job_status(key)['status'],'ready')
        self.assertTrue(self.catalog.catalog_status()['available'])
        self.assertNotIn(b'id="maintenance-page"',self.client.get('/').data)
        self.assertEqual(self.catalog._read('SELECT id,layout FROM deck_templates ORDER BY id'),before)
        with patch.object(self.catalog,'OpenAI'),patch.object(self.catalog,'_answer',return_value={'devices':[]}) as search:
            self.catalog._bootstrap('test-key')
        self.assertEqual(search.call_args.args[2]['continuation'],'saved continuation')
        self.assertEqual(self.catalog.catalog_status()['status'],'complete')

    def test_device_verification_retries_transient_provider_overload(self):
        import httpx, json
        from openai import OpenAI
        calls=[]
        profile={**copy.deepcopy(PROFILE),'model_scope':'exact_model'}
        def respond(request):
            calls.append(request)
            if len(calls)==1:
                return httpx.Response(503,headers={'retry-after':'0.01'},json={'error':{'message':'Overloaded','type':'service_unavailable_error','code':'server_is_overloaded'}})
            return httpx.Response(200,json={'id':'response-test','object':'response','created_at':0,'model':'test-model',
                'output':[{'type':'message','id':'message-test','role':'assistant','status':'completed',
                           'content':[{'type':'output_text','text':json.dumps(profile),'annotations':[]}]}]})
        with httpx.Client(transport=httpx.MockTransport(respond)) as http:
            with patch.object(self.catalog,'OpenAI',side_effect=lambda **kwargs:OpenAI(**kwargs,http_client=http)):
                result=self.discover_profile(PROFILE['name'],'test-key')
        self.assertEqual(len(calls),2)
        self.assertEqual(result['name'],PROFILE['name'])

    def test_provider_overload_is_reported_instead_of_generic_interruption(self):
        import httpx
        from openai import InternalServerError
        key=self.queue()
        self.profile.side_effect=InternalServerError('Overloaded',response=httpx.Response(503,request=httpx.Request('POST','https://api.openai.com/v1/responses')),body={'code':'server_is_overloaded'})
        self.catalog._integrate(key,'test-key')
        result=self.catalog.job_status(key)
        self.assertEqual(result['status'],'failed')
        self.assertIn('HTTP 503',result['error'])
        self.assertIn('Saved progress is kept',result['error'])

    def test_protocol_submission_reuses_the_device_preparation_chat(self):
        with patch.object(self.server,'_deck_request_context',return_value=('test-key',None)), \
             patch.object(self.server,'dispatch_device',return_value={'name':PROFILE['name'],'device_id':PROFILE['device_id']}), \
             patch.object(self.catalog,'resume_device'):
            preparing=self.client.post('/devices/validate',json={'device':PROFILE['name']}).get_json()
            opened=self.client.post('/chat',json={'device':PROFILE['name'],'prepare_device':True})
        self.assertEqual(opened.status_code,201,opened.get_json())
        self.assertEqual(opened.get_json()['chat_id'],preparing['chat_id'])
        self.assertEqual(len(self.client.get('/chats').get_json()),1)
