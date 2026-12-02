"""Survey responses and immutable first-use milestones for administrators."""
from psycopg2.extras import RealDictCursor

EVENTS = {'survey_submitted_at', 'first_protocol_generated_at',
          'first_protocol_downloaded_at', 'first_protocol_saved_at'}


def init_tables(cursor):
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


def results(conn, form):
    stamp = lambda value: value.isoformat() if value is not None else None
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute('''SELECT u.id, u.first_name, u.last_name, u.email,
            m.survey_submitted_at, m.first_protocol_generated_at,
            m.first_protocol_downloaded_at, m.first_protocol_saved_at
            FROM users u LEFT JOIN user_survey_milestones m ON m.user_id=u.id ORDER BY u.id''')
        users = {row['id']: {**dict(row), **{event:stamp(row[event]) for event in EVENTS}, 'answers':[]}
                 for row in cursor.fetchall()}
        cursor.execute('SELECT user_id, question_id, answer, updated_at FROM survey_responses ORDER BY user_id, question_id')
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
    return {'users':list(users.values()), 'questions':questions, 'tracking_started_at':stamp(started)}
