"""Server-assigned survey exercises, kept stable until a new attempt is requested."""
import json
import re
import secrets
import uuid

from psycopg2.extras import RealDictCursor

GENERIC_INTRO = 'Create a liquid-handling protocol using a supported robot available in BioBot. '


class TaskUnavailable(ValueError):
    pass


def init_tables(cursor):
    cursor.execute('''CREATE TABLE IF NOT EXISTS survey_tasks (
        id UUID PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        task_key TEXT NOT NULL UNIQUE, task_text TEXT NOT NULL,
        assigned_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
        submitted_at TIMESTAMPTZ, active BOOLEAN NOT NULL DEFAULT TRUE,
        answers JSONB, protocol_hash TEXT, chat_id TEXT, generated_at TIMESTAMPTZ,
        format TEXT, protocol TEXT, code TEXT
    );
    CREATE UNIQUE INDEX IF NOT EXISTS survey_tasks_active_user
        ON survey_tasks(user_id) WHERE active;
    ALTER TABLE survey_tasks ADD COLUMN IF NOT EXISTS device_name TEXT;
    CREATE TABLE IF NOT EXISTS survey_task_submissions (
        id BIGSERIAL PRIMARY KEY,
        task_id UUID NOT NULL REFERENCES survey_tasks(id) ON DELETE CASCADE,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        submitted_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
        answers JSONB NOT NULL, protocol_hash TEXT, chat_id TEXT, generated_at TIMESTAMPTZ,
        format TEXT, protocol TEXT, code TEXT
    );
    CREATE INDEX IF NOT EXISTS survey_task_submissions_user ON survey_task_submissions(user_id, submitted_at);
    -- Keep surveys filled before the history table existed (one version per submitted task).
    INSERT INTO survey_task_submissions(task_id,user_id,submitted_at,answers,protocol_hash,chat_id,generated_at,format,protocol,code)
        SELECT t.id,t.user_id,t.submitted_at,COALESCE(t.answers,'{}'::jsonb),t.protocol_hash,t.chat_id,t.generated_at,t.format,t.protocol,t.code
        FROM survey_tasks t WHERE t.submitted_at IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM survey_task_submissions h WHERE h.task_id=t.id)''')


def liquid_handlers(conn):
    """Use ready pipetting models, excluding other equipment and bulk-only dispensers."""
    from equipment_categories import categories_for
    from documentation_index import prepared_devices
    from device_catalog import lookup_key
    documented = {lookup_key(name) for name in prepared_devices()}
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute('''SELECT device_name,requested_name,profile FROM device_catalog_jobs
            WHERE status='ready' AND canonical_key IS NULL ORDER BY device_name''')
        names = []
        for row in cursor.fetchall():
            profile = row['profile'] or {}
            features = ' '.join(value for value in profile.get('features', []) if isinstance(value, str))
            name = row['device_name'] or row['requested_name']
            if (categories_for(profile)[:1] == ['Liquid handling'] and profile.get('programmable') is True
                    and lookup_key(name) in documented
                    and re.search(r'pipett', features, re.I)
                    and re.search(r'single.channel|individual.well|independent|pipetting channels|flexible channel|varispan', features, re.I)):
                names.append(name)
        return list(dict.fromkeys(names))


def choose_device(conn):
    names = liquid_handlers(conn)
    if not names:
        raise TaskUnavailable('No suitable liquid handler has usable documentation ready yet. Please try again after device preparation finishes.')
    return secrets.choice(names)


def device_intro(device):
    return f'Create a liquid-handling protocol for the {device} liquid handler. '


def exercise(device):
    """Use harmless liquids and bounded volumes; never require a physical run."""
    row = secrets.choice('ABCDEFGH')
    start = secrets.randbelow(5) + 1
    count = secrets.randbelow(6) + 3
    volume_a = 20 + 10 * secrets.randbelow(9)
    volume_b = 10 + 10 * secrets.randbelow(6)
    source_a = secrets.randbelow(12) + 1
    source_b = secrets.choice([value for value in range(1, 13) if value != source_a])
    key = f'{device}:{row}:{start}:{count}:{volume_a}:{volume_b}:{source_a}:{source_b}'
    wells = ', '.join(f'{row}{column}' for column in range(start, start + count))
    text = (
        device_intro(device) +
        'Use water and coloured water as the two liquids in this exercise. '
        f'Place 5 mL of water in well A{source_a} of a 12-channel reservoir and '
        f'5 mL of coloured water in well A{source_b} of that reservoir. '
        'Use an initially empty 96-well plate with a capacity of at least 200 µL per well. '
        f'For each destination well {wells}, transfer {volume_a} µL of water and '
        f'{volume_b} µL of coloured water, then mix three times using '
        f'{(volume_a + volume_b) // 2} µL per mixing cycle. '
        'Use fresh tips for transfers to each destination and avoid carrying mixtures back into the reservoirs. '
        'Leave all other plate wells empty. Check the expected final volume in each destination '
        'and the total volume used from each source. Review the deck and generate device code. '
        'Use simulation if available; a physical run is not required.'
    )
    return key, text


def lock_user(conn, user_id):
    # Serializes assignment, submission and restart across tabs/devices for this account.
    with conn.cursor() as cursor:
        cursor.execute('SELECT id FROM users WHERE id=%s FOR UPDATE', (user_id,))


def current(conn, user_id):
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute('SELECT * FROM survey_tasks WHERE user_id=%s AND active', (user_id,))
        return cursor.fetchone()


def assign(conn, user_id):
    """Caller holds the user lock. Database uniqueness prevents reused specifications."""
    task = current(conn, user_id)
    if task:
        # Clarify older unfinished tasks without changing their quantities or completed history.
        if not task['device_name'] and not task['submitted_at'] and task['task_text'].startswith(GENERIC_INTRO):
            device = choose_device(conn)
            with conn.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute('''UPDATE survey_tasks SET device_name=%s,task_text=%s WHERE id=%s RETURNING *''',
                    (device, device_intro(device) + task['task_text'][len(GENERIC_INTRO):], str(task['id'])))
                task = cursor.fetchone()
        return task
    device = choose_device(conn)
    with conn.cursor(cursor_factory=RealDictCursor) as cursor:
        while True:
            key, text = exercise(device)
            cursor.execute('''INSERT INTO survey_tasks(id,user_id,task_key,task_text,device_name)
                VALUES(%s,%s,%s,%s,%s) ON CONFLICT(task_key) DO NOTHING RETURNING *''',
                (str(uuid.uuid4()), user_id, key, text, device))
            task = cursor.fetchone()
            if task:
                return task


def submit(conn, task, answers, run):
    """Store the latest answers on the task and append every submission (first or edited) to the history."""
    run = run or {}
    with conn.cursor() as cursor:
        cursor.execute('''INSERT INTO survey_task_submissions(task_id,user_id,answers,protocol_hash,chat_id,generated_at,format,protocol,code)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)''', (str(task['id']), task['user_id'], json.dumps(answers),
                run.get('protocol_hash'), run.get('chat_id'), run.get('finished'), run.get('format'),
                run.get('protocol'), run.get('code')))
        cursor.execute('''UPDATE survey_tasks SET submitted_at=COALESCE(submitted_at,clock_timestamp()),
            answers=%s,protocol_hash=%s,chat_id=%s,generated_at=%s,format=%s,protocol=%s,code=%s
            WHERE id=%s''', (json.dumps(answers), run.get('protocol_hash'), run.get('chat_id'),
                run.get('finished'), run.get('format'), run.get('protocol'), run.get('code'), str(task['id'])))
