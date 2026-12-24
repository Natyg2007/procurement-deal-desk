"""Local storage shared by the API and the sample workspace."""
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

DB = Path(__file__).resolve().parent.parent / ".runtime" / "desk.sqlite3"


@contextmanager
def database():
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA foreign_keys=ON")
        with con:
            yield con
    finally:
        con.close()


def now():
    return datetime.now(timezone.utc).isoformat()


def audit(con, event, subject, detail):
    con.execute("INSERT INTO audit VALUES (?,?,?,?)", (now(), event, subject, detail))


def rows(con, sql, args=()):
    return [dict(row) for row in con.execute(sql, args)]


def one(con, sql, args):
    row = con.execute(sql, args).fetchone()
    if row is None:
        raise ValueError("This record no longer exists.")
    return dict(row)
