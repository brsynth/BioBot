"""Survey responses and immutable first-use milestones for administrators."""
from psycopg2.extras import RealDictCursor
from psycopg2 import sql

EVENTS = {'survey_submitted_at', 'first_protocol_generated_at',
          'first_protocol_downloaded_at', 'first_protocol_saved_at'}


def init_tables(cursor):
    from survey_tasks import init_tables as init_survey_tasks
    init_survey_tasks(cursor)
    cursor.execute("ALTER TABLE survey_responses ADD COLUMN IF NOT EXISTS survey_kind TEXT NOT NULL DEFAULT 'regular'")
    cursor.execute("SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='survey_responses'::regclass AND contype='p'")
    primary = cursor.fetchone()
    if primary is None or 'survey_kind' not in primary[1]:
        if primary:
            cursor.execute(sql.SQL('ALTER TABLE survey_responses DROP CONSTRAINT {}').format(sql.Identifier(primary[0])))
        cursor.execute('ALTER TABLE survey_responses ADD PRIMARY KEY(user_id, survey_kind, question_id)')
    cursor.execute('''CREATE TABLE IF NOT EXISTS user_survey_milestones (
        user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        survey_submitted_at TIMESTAMPTZ,
        first_protocol_generated_at TIMESTAMPTZ,
        first_protocol_downloaded_at TIMESTAMPTZ,
        first_protocol_saved_at TIMESTAMPTZ
    );
    CREATE TABLE IF NOT EXISTS survey_tracking (
        id INTEGER PRIMARY KEY CHECK (id = 1), started_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
    );
    INSERT INTO survey_tracking(id) VALUES(1) ON CONFLICT DO NOTHING;
    CREATE TABLE IF NOT EXISTS survey_submissions (
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        survey_kind TEXT NOT NULL CHECK(survey_kind IN ('regular','student')),
        submitted_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
        last_submitted_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
        protocol_hash TEXT, chat_id TEXT, generated_at TIMESTAMPTZ, format TEXT,
        protocol TEXT, code TEXT,
        PRIMARY KEY(user_id, survey_kind)
    );
    INSERT INTO survey_submissions(user_id,survey_kind,submitted_at,last_submitted_at)
        SELECT user_id,'regular',survey_submitted_at,survey_submitted_at
        FROM user_survey_milestones WHERE survey_submitted_at IS NOT NULL
        ON CONFLICT(user_id,survey_kind) DO NOTHING;
    INSERT INTO user_survey_milestones(user_id, first_protocol_saved_at)
        SELECT user_id, MIN(created_at AT TIME ZONE current_setting('TimeZone'))
        FROM saved_protocols GROUP BY user_id
        ON CONFLICT(user_id) DO UPDATE SET first_protocol_saved_at =
            LEAST(user_survey_milestones.first_protocol_saved_at, EXCLUDED.first_protocol_saved_at);
    ''')
    cursor.execute("SELECT to_regclass('protocol_exports')")
    if cursor.fetchone()[0] is not None:
        cursor.execute('''INSERT INTO user_survey_milestones(user_id, first_protocol_generated_at)
            SELECT user_id, MIN(finished) FROM protocol_exports WHERE user_id IS NOT NULL GROUP BY user_id
            ON CONFLICT(user_id) DO UPDATE SET first_protocol_generated_at =
                LEAST(user_survey_milestones.first_protocol_generated_at, EXCLUDED.first_protocol_generated_at)''')


def record(conn, user_id, event):
    """Record server time once, atomically, in the caller's transaction."""
    if event not in EVENTS:
        raise ValueError('Unknown survey milestone.')
    with conn.cursor() as cursor:
        cursor.execute(f'''INSERT INTO user_survey_milestones(user_id, {event}) VALUES (%s, clock_timestamp())
            ON CONFLICT(user_id) DO UPDATE SET {event} =
                LEAST(user_survey_milestones.{event}, EXCLUDED.{event})''', (user_id,))


def record_submission(conn, user_id, kind, run=None):
    from surveys import KINDS
    if kind not in KINDS:
        raise ValueError('Unknown survey.')
    run = run or {}
    with conn.cursor() as cursor:
        cursor.execute('''INSERT INTO survey_submissions(user_id,survey_kind,protocol_hash,chat_id,generated_at,format,protocol,code)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT(user_id,survey_kind) DO UPDATE SET last_submitted_at=clock_timestamp(),
                protocol_hash=EXCLUDED.protocol_hash,chat_id=EXCLUDED.chat_id,generated_at=EXCLUDED.generated_at,
                format=EXCLUDED.format,protocol=EXCLUDED.protocol,code=EXCLUDED.code''',
            (user_id,kind,run.get('protocol_hash'),run.get('chat_id'),run.get('finished'),
             run.get('format'),run.get('protocol'),run.get('code')))
    if kind == 'regular':
        record(conn,user_id,'survey_submitted_at')


def results(conn, form, kind='regular'):
    stamp = lambda value: value.isoformat() if value is not None else None
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute('''SELECT u.id, u.first_name, u.last_name, u.email,
            COALESCE(s.submitted_at,CASE WHEN %s='regular' THEN m.survey_submitted_at END) AS survey_submitted_at,
            m.first_protocol_generated_at,m.first_protocol_downloaded_at,m.first_protocol_saved_at,
            s.protocol_hash,s.chat_id,s.generated_at,s.format
            FROM users u LEFT JOIN user_survey_milestones m ON m.user_id=u.id
            LEFT JOIN survey_submissions s ON s.user_id=u.id AND s.survey_kind=%s ORDER BY u.id''',(kind,kind))
        users = {}
        for row in cursor.fetchall():
            linked = {'protocol_hash':row['protocol_hash'],'chat_id':row['chat_id'],
                      'generated_at':stamp(row['generated_at']),'format':row['format']} if row['protocol_hash'] else None
            users[row['id']] = {key:row[key] for key in ('id','first_name','last_name','email')}
            users[row['id']].update({**{event:stamp(row[event]) for event in EVENTS}, 'answers':[], 'linked_run':linked})
        cursor.execute('SELECT user_id, question_id, answer, updated_at FROM survey_responses WHERE survey_kind=%s ORDER BY user_id, question_id',(kind,))
        for row in cursor.fetchall():
            if row['user_id'] in users:
                users[row['user_id']]['answers'].append({'question_id':row['question_id'],
                    'answer':row['answer'] or '', 'updated_at':stamp(row['updated_at'])})
        cursor.execute('SELECT started_at FROM survey_tracking WHERE id=1')
        started = cursor.fetchone()['started_at']
    questions = [{'id':question['id'], 'text':question['text'], 'page':page['title']}
                 for page in form['pages'] for question in page['questions']]
    order = {question['id']:index for index, question in enumerate(questions)}
    for user in users.values():
        user['answers'].sort(key=lambda answer:order.get(answer['question_id'], len(order)))
    if kind == 'student':
        with conn.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute('''SELECT id,user_id,task_text,device_name,assigned_at,submitted_at,active,answers,protocol_hash
                FROM survey_tasks ORDER BY assigned_at DESC''')
            for task in cursor.fetchall():
                if task['user_id'] in users:
                    users[task['user_id']].setdefault('tasks', []).append({
                        'id':str(task['id']), 'text':task['task_text'], 'device':task['device_name'], 'assigned_at':stamp(task['assigned_at']),
                        'submitted_at':stamp(task['submitted_at']), 'active':task['active'],
                        'answers':task['answers'] or {}, 'has_script':bool(task['protocol_hash'])})
        with conn.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute('''SELECT h.id,h.task_id,h.user_id,h.submitted_at,h.answers,h.protocol_hash,
                t.task_text,t.device_name,t.active,
                ROW_NUMBER() OVER (PARTITION BY h.task_id ORDER BY h.submitted_at,h.id) AS version
                FROM survey_task_submissions h JOIN survey_tasks t ON t.id=h.task_id
                ORDER BY h.submitted_at DESC,h.id DESC''')
            for entry in cursor.fetchall():
                if entry['user_id'] in users:
                    users[entry['user_id']].setdefault('submissions', []).append({
                        'id':entry['id'], 'task_id':str(entry['task_id']), 'task_text':entry['task_text'],
                        'device':entry['device_name'], 'task_active':entry['active'],
                        'submitted_at':stamp(entry['submitted_at']), 'version':entry['version'],
                        'answers':entry['answers'] or {}, 'has_script':bool(entry['protocol_hash'])})
    return {'users':list(users.values()), 'questions':questions, 'kind':kind, 'tracking_started_at':stamp(started)}
