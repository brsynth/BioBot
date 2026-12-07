"""Periodic background work, claimed in PostgreSQL before making external calls."""
import logging
import time
from datetime import datetime, timedelta, timezone
from threading import Thread

from config import get_db_connection
from model_settings import _read, _write

EVERY = timedelta(days=1)
_log = logging.getLogger(__name__)


class TaskDeferred(Exception):
    """No external work started because a prerequisite is temporarily busy."""


def record_attempt(cursor, name, *, source, when=None, only_if_missing=False):
    """Share automatic schedule history with manual and initial catalog work.

    Call within the transaction that queues work, so a rollback cannot postpone
    maintenance that was never queued. Existing claims survive migrations/resumes.
    """
    cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ('daily:' + name,))
    setting = 'daily_task:' + name
    # Catalog callers use dictionary cursors; settings._read expects tuple rows.
    with cursor.connection.cursor() as settings_cursor:
        previous = _read(settings_cursor, setting) or {}
    if only_if_missing and previous.get('attempted_at'):
        return previous
    record = {**previous, 'attempted_at': (when or datetime.now(timezone.utc)).isoformat(), 'source': source}
    record.pop('retry_at', None)
    _write(cursor, setting, record)
    return record


def record_completion(cursor, name):
    """Retain completion separately; a long discovery gets a full quiet interval."""
    cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ('daily:' + name,))
    setting = 'daily_task:' + name
    with cursor.connection.cursor() as settings_cursor:
        previous = _read(settings_cursor, setting) or {}
    _write(cursor, setting, {**previous, 'completed_at': datetime.now(timezone.utc).isoformat()})


def run_daily(name, callback, get_key, every=EVERY):
    """Run at most once per interval across workers/restarts; return the next delay.

    Persist attempts before calling out, so failures also wait a full interval.
    Manual updates remain independent of this automatic schedule.
    """
    key = get_key()
    if not key:
        return every.total_seconds()
    conn = get_db_connection()
    try:
        with conn, conn.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_xact_lock(hashtext(%s))", ('daily:' + name,))
            if not cursor.fetchone()[0]:
                return every.total_seconds()
            setting = 'daily_task:' + name
            previous = _read(cursor, setting) or {}
            now = datetime.now(timezone.utc)
            attempted = previous.get('attempted_at')
            retry_at = previous.get('retry_at')
            if attempted or retry_at or previous.get('completed_at'):
                last_work = max((datetime.fromisoformat(value) for value in
                                 (attempted, previous.get('completed_at')) if value), default=now)
                due = datetime.fromisoformat(retry_at) if retry_at else last_work + every
                remaining = (due - now).total_seconds()
                if remaining > 0:
                    return remaining
            record = {**previous, 'attempted_at': now.isoformat(), 'source': 'scheduled'}
            record.pop('retry_at', None)
            _write(cursor, setting, record)
    finally:
        conn.close()
    try:
        callback(key)
    except TaskDeferred as error:
        # A lock conflict is not a paid attempt. Keep the claim but shorten its
        # next interval to a day, persisting the deferral across server restarts.
        retry_at = datetime.now(timezone.utc) + EVERY
        conn = get_db_connection()
        try:
            with conn, conn.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ('daily:' + name,))
                current = _read(cursor, setting) or {}
                if current.get('attempted_at') == now.isoformat():
                    _write(cursor, setting, {**current, 'retry_at': retry_at.isoformat()})
        finally:
            conn.close()
        _log.info('Scheduled task %s deferred: %s; next check in 24 hours', name, error)
        return EVERY.total_seconds()
    return every.total_seconds()


def start_daily_task(name, callback, get_key, every=EVERY):
    def loop():
        while True:
            delay = every.total_seconds()
            try:
                delay = run_daily(name, callback, get_key, every=every)
            except Exception:
                _log.exception('Scheduled task %s failed; next attempt in %s days', name, every.days)
            time.sleep(delay)

    Thread(target=loop, name=name, daemon=True).start()
