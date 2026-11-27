import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone

from .config import DATA, MEDIA


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def db():
    with closing(sqlite3.connect(DATA / "studio.sqlite3", timeout=15)) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        yield conn


def initialize():
    MEDIA.mkdir(parents=True, exist_ok=True)
    with db() as conn:
        conn.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS content (
                id TEXT PRIMARY KEY, source_run TEXT UNIQUE,
                brand TEXT NOT NULL, topic TEXT NOT NULL, format TEXT NOT NULL,
                provider TEXT NOT NULL, brief TEXT NOT NULL, sources TEXT NOT NULL,
                state TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                draft TEXT, model TEXT, error TEXT, approved_at TEXT, qa TEXT
            );
            CREATE TABLE IF NOT EXISTS delivery (
                content_id TEXT NOT NULL REFERENCES content(id),
                platform TEXT NOT NULL, state TEXT NOT NULL, due_at TEXT NOT NULL,
                remote_id TEXT, error TEXT, updated_at TEXT NOT NULL,
                views INTEGER, likes INTEGER, measured_at TEXT,
                PRIMARY KEY (content_id, platform)
            );
            CREATE TABLE IF NOT EXISTS youtube_retention (
                content_id TEXT NOT NULL REFERENCES content(id),
                days INTEGER NOT NULL CHECK(days IN (1, 7)),
                checked_at TEXT NOT NULL, engaged_views INTEGER,
                average_view_percentage REAL, subscribers_gained INTEGER,
                PRIMARY KEY(content_id, days)
            );
            CREATE TABLE IF NOT EXISTS cloud_usage (
                month TEXT PRIMARY KEY, calls INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY, value TEXT NOT NULL
            );
        """)
        columns = {column["name"] for column in conn.execute("PRAGMA table_info(delivery)")}
        if "permalink" not in columns:
            conn.execute("ALTER TABLE delivery ADD COLUMN permalink TEXT")
        conn.execute("UPDATE content SET state='queued' WHERE state='generating'")
        conn.execute("""UPDATE delivery SET state='cancelled',error=NULL,updated_at=?
            WHERE state='scheduled' AND content_id IN (SELECT id FROM content WHERE state='rejected')""",
            (timestamp(),))
        conn.execute(
            "UPDATE delivery SET state='uncertain', error=? WHERE state='publishing'",
            ("Studio stopped during publishing. Check the platform before attempting a new upload.",),
        )


def paused(conn):
    row = conn.execute("SELECT value FROM settings WHERE key='paused'").fetchone()
    return bool(row and row["value"] == "1")


def reserve_cloud_call(limit):
    month = timestamp()[:7]
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT OR IGNORE INTO cloud_usage VALUES (?, 0)", (month,))
        result = conn.execute(
            "UPDATE cloud_usage SET calls=calls+1 WHERE month=? AND calls<?", (month, limit)
        )
        return result.rowcount == 1
