import psycopg2
import os, time
import secrets
from pathlib import Path


def get_flask_secret_key():
    """Keep the generated secret across restarts so saved chats remain readable."""
    if os.environ.get("FLASK_SECRET_KEY"):
        return os.environ["FLASK_SECRET_KEY"]
    path = Path(__file__).resolve().parent / "data" / "flask_secret_key"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return path.read_text().strip()
    with os.fdopen(fd, "w") as f:
        key = secrets.token_hex(32)
        f.write(key)
    return key


def get_api_key(required=True):
    """Installation-wide key: the one set in Administration, else the deployment secret or environment."""
    try:
        from model_settings import system_api_key
        if system_api_key():
            return system_api_key()
    except Exception:
        pass
    secret_path = "/run/secrets/biobot_api_key"
    if os.path.exists(secret_path):
        with open(secret_path, "r") as f:
            return f.read().strip()
    env_key = os.environ.get("API_KEY")
    if env_key:
        return env_key
    if required:
        raise ValueError("No API key configured. Add your OpenAI API key in Settings.")
    return ""


def get_db_password():
    secret_path = "/run/secrets/db_password"
    if os.path.exists(secret_path):
        with open(secret_path, "r") as f:
            return f.read().strip()
    env_pw = os.environ.get("DB_PASS") or os.environ.get("DB_PASSWORD")
    if env_pw:
        return env_pw
    raise ValueError("DB password not found")


def get_db_connection():
    """
    Returns a new psycopg2 connection. Caller must close it.
    """
    db_password = get_db_password()
    conn = psycopg2.connect(
        host=os.getenv("DB_HOST", "postgres"),
        port=int(os.getenv("DB_PORT", 5432)),
        dbname=os.getenv("DB_NAME", "biobotdb"),
        user=os.getenv("DB_USER", "biobotuser"),
        password=db_password
    )
    return conn

def init_db():
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                first_name TEXT,
                last_name TEXT,
                email TEXT UNIQUE,
                password TEXT,
                api_key TEXT,
                role TEXT,
                country TEXT,
                encryption_salt TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS chat_names (
                chat_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                name TEXT NOT NULL
            );
        """)
        cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS session_version INTEGER NOT NULL DEFAULT 0")
        cur.execute("""CREATE TABLE IF NOT EXISTS admin_audit (id BIGSERIAL PRIMARY KEY, actor_id INTEGER, action TEXT NOT NULL, target TEXT NOT NULL, changed_fields JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""")
        cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS admin_status TEXT")  # NULL, 'requested' or 'approved'
        cur.execute("ALTER TABLE chat_names ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ")
        cur.execute("ALTER TABLE chat_names ADD COLUMN IF NOT EXISTS device_name TEXT")
        cur.execute("ALTER TABLE chat_names ADD COLUMN IF NOT EXISTS workspace_state TEXT")
        cur.execute("ALTER TABLE chat_names ADD COLUMN IF NOT EXISTS device_job TEXT")
        cur.execute("ALTER TABLE chat_names ADD COLUMN IF NOT EXISTS device_job_seen BOOLEAN NOT NULL DEFAULT FALSE")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS saved_protocols (
                id UUID PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                device_name TEXT NOT NULL DEFAULT '',
                code TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
        """)
        cur.execute("ALTER TABLE saved_protocols ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS chat_history (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                chat_id TEXT NOT NULL REFERENCES chat_names(chat_id) ON DELETE CASCADE,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS chat_runs (
                chat_id TEXT PRIMARY KEY REFERENCES chat_names(chat_id) ON DELETE CASCADE,
                id UUID NOT NULL,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                message_id INTEGER,
                status TEXT NOT NULL DEFAULT 'running',
                output TEXT NOT NULL DEFAULT '',
                seen BOOLEAN NOT NULL DEFAULT FALSE,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS password_reset_tokens (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                token TEXT NOT NULL UNIQUE,
                expires_at TIMESTAMP NOT NULL,
                used BOOLEAN DEFAULT FALSE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS survey_responses (
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                question_id TEXT NOT NULL,
                answer TEXT,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (user_id, question_id)
            );
        """)
        from deck_library import init_deck_tables
        init_deck_tables(cur)
        from model_settings import init_settings_tables
        init_settings_tables(cur)
        from api_budget import init_usage_table
        init_usage_table(cur)
        from survey_results import init_tables as init_survey_tables
        init_survey_tables(cur)
        from device_catalog import init_catalog_tables
        init_catalog_tables(cur)
        conn.commit()
    finally:
        conn.close()

def wait_for_postgres(retries=60, delay=2):
    attempts = 0
    while attempts < retries:
        try:
            conn = get_db_connection()
            conn.close()
            print("Postgres is ready!")
            return True
        except Exception as e:
            attempts += 1
            print(f"Waiting for Postgres... (attempt {attempts}) error: {e}")
            time.sleep(delay)
    raise RuntimeError("Postgres did not become ready in time")
