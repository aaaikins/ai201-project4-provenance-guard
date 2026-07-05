import sqlite3
import json
from datetime import datetime, timezone

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    verdict TEXT NOT NULL,
    confidence REAL NOT NULL,
    label_text TEXT NOT NULL,
    signals_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'published'
);

CREATE TABLE IF NOT EXISTS appeals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    submission_id INTEGER NOT NULL,
    reasoning TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (submission_id) REFERENCES submissions(id)
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    event_type TEXT NOT NULL,
    submission_id INTEGER NOT NULL,
    verdict TEXT NOT NULL,
    confidence REAL NOT NULL,
    signals_json TEXT NOT NULL,
    note TEXT
);
"""


def get_connection(db_path=None):
    conn = sqlite3.connect(db_path or config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path=None):
    conn = get_connection(db_path)
    conn.executescript(SCHEMA)
    conn.commit()
    conn.close()


def _now():
    return datetime.now(timezone.utc).isoformat()


def create_submission(conn, content, verdict, confidence, label_text, signals):
    now = _now()
    signals_json = json.dumps(signals)
    cur = conn.execute(
        "INSERT INTO submissions (content, created_at, verdict, confidence, label_text, signals_json, status) "
        "VALUES (?, ?, ?, ?, ?, ?, 'published')",
        (content, now, verdict, confidence, label_text, signals_json),
    )
    submission_id = cur.lastrowid
    conn.execute(
        "INSERT INTO audit_log (timestamp, event_type, submission_id, verdict, confidence, signals_json, note) "
        "VALUES (?, 'submission', ?, ?, ?, ?, NULL)",
        (now, submission_id, verdict, confidence, signals_json),
    )
    conn.commit()
    return get_submission(conn, submission_id)


def get_submission(conn, submission_id):
    row = conn.execute("SELECT * FROM submissions WHERE id = ?", (submission_id,)).fetchone()
    if row is None:
        return None
    return _submission_to_dict(row)


def create_appeal(conn, submission_id, reasoning):
    submission = get_submission(conn, submission_id)
    if submission is None:
        return None

    now = _now()
    cur = conn.execute(
        "INSERT INTO appeals (submission_id, reasoning, created_at) VALUES (?, ?, ?)",
        (submission_id, reasoning, now),
    )
    appeal_id = cur.lastrowid

    conn.execute(
        "UPDATE submissions SET status = 'under_review' WHERE id = ?",
        (submission_id,),
    )

    conn.execute(
        "INSERT INTO audit_log (timestamp, event_type, submission_id, verdict, confidence, signals_json, note) "
        "VALUES (?, 'appeal', ?, ?, ?, ?, ?)",
        (
            now,
            submission_id,
            submission["verdict"],
            submission["confidence"],
            json.dumps(submission["signals"]),
            reasoning,
        ),
    )
    conn.commit()

    return {
        "appeal_id": appeal_id,
        "submission_id": submission_id,
        "reasoning": reasoning,
        "created_at": now,
        "status": "under_review",
    }


def get_audit_log(conn, limit=100):
    rows = conn.execute(
        "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [_audit_row_to_dict(r) for r in rows]


def get_appeal_queue(conn):
    """
    What a human reviewer sees when they open the appeal queue: every appeal,
    with the original submission's content/verdict/confidence alongside the
    creator's reasoning, newest first.
    """
    rows = conn.execute(
        """
        SELECT
            appeals.id AS appeal_id,
            appeals.submission_id AS submission_id,
            appeals.reasoning AS reasoning,
            appeals.created_at AS appeal_created_at,
            submissions.content AS content,
            submissions.verdict AS original_verdict,
            submissions.confidence AS original_confidence,
            submissions.label_text AS original_label,
            submissions.status AS status
        FROM appeals
        JOIN submissions ON submissions.id = appeals.submission_id
        ORDER BY appeals.id DESC
        """
    ).fetchall()
    return [
        {
            "appeal_id": row["appeal_id"],
            "submission_id": row["submission_id"],
            "content": row["content"],
            "reasoning": row["reasoning"],
            "appeal_created_at": row["appeal_created_at"],
            "original_verdict": row["original_verdict"],
            "original_confidence": row["original_confidence"],
            "original_label": row["original_label"],
            "status": row["status"],
        }
        for row in rows
    ]


def _submission_to_dict(row):
    return {
        "id": row["id"],
        "content": row["content"],
        "created_at": row["created_at"],
        "verdict": row["verdict"],
        "confidence": row["confidence"],
        "label": row["label_text"],
        "signals": json.loads(row["signals_json"]),
        "status": row["status"],
    }


def _audit_row_to_dict(row):
    return {
        "id": row["id"],
        "timestamp": row["timestamp"],
        "event_type": row["event_type"],
        "submission_id": row["submission_id"],
        "verdict": row["verdict"],
        "confidence": row["confidence"],
        "signals": json.loads(row["signals_json"]),
        "note": row["note"],
    }
