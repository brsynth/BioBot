"""Periodic background work, claimed in PostgreSQL before making external calls."""
import logging
import time
from datetime import datetime, timedelta, timezone
from threading import Thread

from config import get_db_connection
from model_settings import _read, _write

EVERY = timedelta(days=1)
_log = logging.getLogger(__name__)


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
            if attempted:
                remaining = (datetime.fromisoformat(attempted) + every - now).total_seconds()
                if remaining > 0:
                    return remaining
            _write(cursor, setting, {'attempted_at': now.isoformat()})
    finally:
        conn.close()
    callback(key)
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
