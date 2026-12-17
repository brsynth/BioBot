"""Exact-model integration requests for unsupported programmable biology devices."""
from urllib.parse import urlparse
from psycopg2.extras import Json, RealDictCursor
import config


def init_tables(cursor):
    cursor.execute("""CREATE TABLE IF NOT EXISTS device_integration_requests (
        id BIGSERIAL PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        device_key TEXT NOT NULL, device_name TEXT NOT NULL,
        reason TEXT NOT NULL, reference_url TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'pending', device_job TEXT,
        reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
        review_note TEXT NOT NULL DEFAULT '',
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), reviewed_at TIMESTAMPTZ
    );
    CREATE UNIQUE INDEX IF NOT EXISTS device_integration_pending_user_model
        ON device_integration_requests(user_id,device_key) WHERE status IN ('pending','reviewing');
    """)


def submit(user_id, data):
    from device_catalog import lookup_key
    if not isinstance(data, dict):
        raise ValueError('Provide a device model and an explanation.')
    name, reason, url = (data.get(key, '') for key in ('device_name','reason','reference_url'))
    for value, maximum, minimum, message in (
        (name,200,1,'Enter the exact manufacturer and model.'),
        (reason,4000,10,'Describe the documented programming interface and how BioBot could generate and verify code for this device.'),
        (url,2000,0,'The documentation link is too long.')):
        if not isinstance(value,str) or not minimum <= len(value.strip()) <= maximum:
            raise ValueError(message)
    name, reason, url = name.strip(), reason.strip(), url.strip()
    if not lookup_key(name):
        raise ValueError('Enter the exact manufacturer and model.')
    if url:
        try:
            parsed = urlparse(url)
            valid = parsed.scheme in {'http','https'} and parsed.hostname and not parsed.username and not parsed.password
        except ValueError:
            valid = False
        if not valid:
            raise ValueError('Use an http or https documentation link.')
    conn = config.get_db_connection()
    try:
        with conn, conn.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("""INSERT INTO device_integration_requests(user_id,device_key,device_name,reason,reference_url)
                VALUES(%s,%s,%s,%s,%s) ON CONFLICT(user_id,device_key) WHERE status IN ('pending','reviewing')
                DO NOTHING RETURNING *""",(user_id,lookup_key(name),name,reason,url))
            row = cursor.fetchone()
            created = row is not None
            if not row:
                cursor.execute("SELECT * FROM device_integration_requests WHERE user_id=%s AND device_key=%s AND status IN ('pending','reviewing')",
                               (user_id,lookup_key(name)))
                row = cursor.fetchone()
            return dict(row), created
    finally:
        conn.close()


def list_requests(user_id=None):
    conn = config.get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cursor:
            if user_id is None:
                cursor.execute("""SELECT r.*,u.email,u.first_name FROM device_integration_requests r
                    JOIN users u ON u.id=r.user_id ORDER BY (r.status='pending') DESC,r.created_at DESC""")
            else:
                cursor.execute("SELECT * FROM device_integration_requests WHERE user_id=%s ORDER BY created_at DESC",(user_id,))
            return [dict(row) for row in cursor.fetchall()]
    finally:
        conn.close()


def review(identifier, actor, action, note, api_key=None):
    from admin_console import Busy, audit
    from device_catalog import find_device, lookup_key, resume_device
    if action not in {'recheck','decline'} or not isinstance(note,str) or len(note.strip()) > 2000:
        raise ValueError('Choose a review action and provide a note of up to 2000 characters.')
    if action=='decline' and not note.strip():
        raise ValueError('Explain the decision to the requester.')
    conn = config.get_db_connection()
    try:
        with conn, conn.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute('SELECT * FROM device_integration_requests WHERE id=%s FOR UPDATE',(identifier,))
            row = cursor.fetchone()
            if not row:
                raise ValueError('Integration request not found.')
            if row['status']=='reviewing':
                raise Busy('This request is already being checked.')
            if row['status']=='integrated':
                raise ValueError('This device has already been integrated.')
            cursor.execute("SELECT id FROM device_integration_requests WHERE user_id=%s AND device_key=%s AND id<>%s AND status IN ('pending','reviewing')",(row['user_id'],row['device_key'],identifier))
            if cursor.fetchone():
                raise Busy('A newer request for this model is already open. Review that request instead.')
            key = row['device_key']
            if action=='recheck':
                from config import get_api_key
                api_key = api_key or get_api_key()
                for lock, shared in (('catalog-reset',True),('catalog-device:' + key,False)):
                    function = 'pg_try_advisory_xact_lock_shared' if shared else 'pg_try_advisory_xact_lock'
                    cursor.execute(f'SELECT {function}(hashtextextended(%s,0)) AS locked',(lock,))
                    if not cursor.fetchone()['locked']:
                        raise Busy('Device preparation is running. Please retry after it finishes.')
                existing = find_device(row['device_name'])
                key = existing['lookup_key'] if existing else lookup_key(row['device_name'])
                if key != row['device_key']:
                    cursor.execute('SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0)) AS locked',('catalog-device:' + key,))
                    if not cursor.fetchone()['locked']:
                        raise Busy('This device is being prepared. Please retry after it finishes.')
                context = {'request_id':identifier,'user_explanation':row['reason'],
                           'reference_url':row['reference_url'],'reviewer_note':note.strip()}
                cursor.execute("""INSERT INTO device_catalog_jobs(lookup_key,requested_name,on_demand,refresh_profile,review_context)
                    VALUES(%s,%s,TRUE,TRUE,%s) ON CONFLICT(lookup_key) DO UPDATE SET
                    status=CASE WHEN device_catalog_jobs.status='ready' THEN 'ready' ELSE 'queued' END,
                    on_demand=TRUE,refresh_profile=TRUE,error=NULL,review_context=EXCLUDED.review_context,updated_at=NOW()""",
                               (key,row['device_name'],Json(context)))
            cursor.execute("""UPDATE device_integration_requests SET status=%s,reviewed_by=%s,review_note=%s,
                reviewed_at=NOW(),device_job=%s WHERE id=%s""",
                           ('reviewing' if action=='recheck' else 'declined',actor,note.strip(),key,identifier))
            audit(cursor,actor,'review_device_integration_request',str(identifier),[action])
    finally:
        conn.close()
    if action=='recheck':
        resume_device(key,api_key)


def finish(cursor, key, status, note=''):
    # Successful integration also resolves pending requests for this same exact submitted model.
    cursor.execute("""UPDATE device_integration_requests SET status=%s,
        review_note=CASE WHEN %s<>'' THEN %s ELSE review_note END,reviewed_at=NOW()
        WHERE (device_job=%s OR device_key=%s) AND
        (status='reviewing' OR (status='pending' AND %s='integrated'))""",
                   (status,note,note,key,key,status))


def reopen(cursor, keys=None):
    """Catalog cleanup does not silently strand approved reviews whose jobs are removed."""
    cursor.execute("""UPDATE device_integration_requests SET status='pending',device_job=NULL,
        review_note='Catalog cleanup removed the preparation job. Awaiting administrator review.'
        WHERE status='reviewing'""" + (" AND device_job=ANY(%s)" if keys is not None else ''),
                   (keys,) if keys is not None else ())


def cleanup_protection(cursor):
    """Keep open appeals and permitted integrations, including their canonical aliases."""
    from device_identity import lookup, _names
    cursor.execute("""SELECT device_job,device_key,device_name FROM device_integration_requests
        WHERE status IN ('pending','reviewing','approved','integrated')
           OR (reviewed_by IS NOT NULL AND status<>'declined')""")
    requests = cursor.fetchall()
    keys, identifiers, names = set(), set(), set()
    for request in requests:
        for value in (request['device_job'],request['device_key'],request['device_name']):
            if not value:
                continue
            names.add(value)
            row=lookup(cursor,value)
            if row:
                keys.add(row['lookup_key'])
                if row.get('device_id'):
                    identifiers.add(row['device_id'])
                names.update(value for value in _names(row) if value)
    if keys:
        cursor.execute("""WITH RECURSIVE protected AS (
            SELECT * FROM device_catalog_jobs WHERE lookup_key=ANY(%s)
            UNION SELECT j.* FROM device_catalog_jobs j JOIN protected p ON j.canonical_key=p.lookup_key
        ) SELECT * FROM protected""",(sorted(keys),))
        for row in cursor.fetchall():
            keys.add(row['lookup_key'])
            if row.get('device_id'):
                identifiers.add(row['device_id'])
            names.update(value for value in _names(row) if value)
    return keys,identifiers,names
