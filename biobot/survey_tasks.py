"""Server-assigned survey exercises, kept stable until a new attempt is requested."""
import json
import secrets
import uuid

from psycopg2.extras import RealDictCursor

GENERIC_INTRO = 'Create a liquid-handling protocol using a supported robot available in BioBot. '
GENERATE_INSTRUCTION = ('Review the deck and playback in BioBot, then click "Generate code" to create the device file. '
                        'Return to this survey after your attempt. No external software or physical run is required.')


def task_instructions(text):
    """Clarify unfinished instructions without changing the assigned experiment."""
    text = text.replace('Review the deck and generate device code. Use simulation if available; a physical run is not required.', GENERATE_INSTRUCTION)
    text = text.replace('Check it in Cherry Pick if available; a physical run is not required.', GENERATE_INSTRUCTION)
    text = text.replace('Use a FluentControl GWL worklist within a method configured with matching labware, liquid classes and tips;',
                        'Ask BioBot for a FluentControl GWL worklist with matching labware, liquid classes and tips;')
    if 'click "Generate code"' not in text:
        text += ' ' + GENERATE_INSTRUCTION
    return text

# Survey scope only: this does not restrict BioBot's general device catalog.
SURVEY_DEVICES = {
    'Opentrons OT-2': 'pipetting',
    'Opentrons Flex': 'pipetting',
    'Beckman Coulter Life Sciences Echo 525 Acoustic Liquid Handler': 'acoustic',
    'Beckman Coulter Life Sciences Echo 650T Plus Acoustic Liquid Handler': 'acoustic',
    'Beckman Coulter Life Sciences Echo 655 Plus Acoustic Liquid Handler': 'acoustic',
    'Tecan Fluent 780': 'worklist',
}


def survey_device_kind(name):
    from device_catalog import lookup_key
    key = lookup_key(name)
    return next((kind for device, kind in SURVEY_DEVICES.items() if lookup_key(device) == key), None)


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
    """Assign only shortlisted models with a ready profile and local documentation."""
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
            name = row['device_name'] or row['requested_name']
            if (survey_device_kind(name) and categories_for(profile)[:1] == ['Liquid handling']
                    and profile.get('programmable') is True and lookup_key(name) in documented):
                names.append(name)
        return list(dict.fromkeys(names))


def choose_device(conn, kinds=None):
    names = liquid_handlers(conn)
    if kinds is not None:
        names = [name for name in names if survey_device_kind(name) in kinds]
    if not names:
        raise TaskUnavailable('None of the shortlisted survey liquid handlers has usable documentation ready yet. Please try again after device preparation finishes.')
    return secrets.choice(names)


def device_intro(device):
    return f'Create a liquid-handling protocol for the {device} liquid handler. '


def exercise(device):
    """Use harmless liquids and bounded volumes; never require a physical run."""
    kind = survey_device_kind(device)
    if not kind:
        raise TaskUnavailable('This device is not on the survey shortlist.')
    if kind == 'acoustic':
        return acoustic_exercise(device)
    row = secrets.choice('ABCDEFGH')
    start = secrets.randbelow(5) + 1
    count = secrets.randbelow(6) + 3
    volume_a = 20 + 10 * secrets.randbelow(9)
    volume_b = 10 + 10 * secrets.randbelow(6)
    source_a = secrets.randbelow(12) + 1
    source_b = secrets.choice([value for value in range(1, 13) if value != source_a])
    key = f'{device}:{row}:{start}:{count}:{volume_a}:{volume_b}:{source_a}:{source_b}'
    wells = ', '.join(f'{row}{column}' for column in range(start, start + count))
    mixing = (f'Then mix each destination three times using {(volume_a + volume_b) // 2} µL per mixing cycle. '
              if kind == 'pipetting' else
              'Ask BioBot for a FluentControl GWL worklist with matching labware, '
              'liquid classes and tips; do not add mixing steps. ')
    text = (
        device_intro(device) +
        'Use water and coloured water as the two liquids in this exercise. '
        f'Place 5 mL of water in well A{source_a} of a 12-channel reservoir and '
        f'5 mL of coloured water in well A{source_b} of that reservoir. '
        'Use an initially empty 96-well plate with a capacity of at least 200 µL per well. '
        f'For each destination well {wells}, transfer {volume_a} µL of water and '
        f'{volume_b} µL of coloured water. {mixing}'
        'Use fresh tips for transfers to each destination and avoid carrying mixtures back into the reservoirs. '
        'Leave all other plate wells empty. Check the expected final volume in each destination '
        'and the total volume used from each source. ' + GENERATE_INSTRUCTION
    )
    return key, text


def acoustic_exercise(device):
    """Echo picklists use compatible source plates, without pipetting operations."""
    row = secrets.choice('ABCDEFGH')
    start = secrets.randbelow(5) + 1
    count = secrets.randbelow(6) + 3
    # Multiples of 25 nL also fit 2.5 nL droplet increments.
    volume_a = 100 + 25 * secrets.randbelow(17)
    volume_b = 100 + 25 * secrets.randbelow(17)
    source_a = secrets.randbelow(12) + 1
    source_b = secrets.choice([value for value in range(1, 13) if value != source_a])
    wells = ', '.join(f'{row}{column}' for column in range(start, start + count))
    key = f'acoustic-v1:{device}:{row}:{start}:{count}:{volume_a}:{volume_b}:{source_a}:{source_b}'
    text = (
        device_intro(device) +
        'Use water and coloured water as two aqueous example liquids. '
        'Choose an officially supported 384-well acoustic source plate and the matching aqueous fluid calibration '
        'from the documentation for this exact Echo model. '
        f'Use source well A{source_a} for water and A{source_b} for coloured water. '
        'Specify starting source volumes within the documented working range, leaving sufficient liquid '
        'above the required dead volume for all requested transfers. '
        'Use an initially empty, compatible 384-well destination plate. '
        f'For each destination well {wells}, transfer {volume_a} nL of water and {volume_b} nL of coloured water. '
        'Use acoustic transfers only: no pipette tips, reservoirs or pipette-mixing steps. '
        'Leave all other destination wells empty. Check the expected final volume in each destination '
        'and the total volume used from each source. Review the plate layout and generate an Echo Cherry Pick '
        'CSV picklist with transfer volumes in nanolitres. ' + GENERATE_INSTRUCTION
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
            device = choose_device(conn, kinds=('pipetting',))
            with conn.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute('''UPDATE survey_tasks SET device_name=%s,task_text=%s WHERE id=%s RETURNING *''',
                    (device, device_intro(device) + task['task_text'][len(GENERIC_INTRO):], str(task['id'])))
                task = cursor.fetchone()
        if not task['submitted_at']:
            text = task_instructions(task['task_text'])
            if text != task['task_text']:
                with conn.cursor(cursor_factory=RealDictCursor) as cursor:
                    cursor.execute('UPDATE survey_tasks SET task_text=%s WHERE id=%s RETURNING *', (text, str(task['id'])))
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
