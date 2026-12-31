"""SQLite index of scanned songs (the cache folders are the source of truth for completeness)."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS songs (
    hash TEXT NOT NULL,
    model TEXT NOT NULL,
    path TEXT NOT NULL,
    title TEXT NOT NULL,
    duration REAL NOT NULL,
    scanned_at TEXT NOT NULL,
    PRIMARY KEY (hash, model)
);
CREATE TABLE IF NOT EXISTS stems (
    song_hash TEXT NOT NULL,
    model TEXT NOT NULL,
    name TEXT NOT NULL,
    file TEXT NOT NULL,
    tier TEXT NOT NULL DEFAULT 'bronze',
    PRIMARY KEY (song_hash, model, name),
    FOREIGN KEY (song_hash, model) REFERENCES songs(hash, model) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS library_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    label TEXT NOT NULL,
    tier TEXT NOT NULL,
    embedding BLOB,
    example_file TEXT,
    n_songs INTEGER NOT NULL DEFAULT 0
);
"""


def _connect() -> sqlite3.Connection:
    db_path = Path(config.DB_PATH)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path, timeout=10)
    con.execute("PRAGMA foreign_keys = ON")
    return con


def init_db() -> None:
    with closing(_connect()) as con, con:
        con.executescript(SCHEMA)
        row = con.execute("SELECT version FROM schema_version").fetchone()
        if row is None:
            con.execute(
                "INSERT INTO schema_version (version) VALUES (?)",
                (config.SCHEMA_VERSION,),
            )
        elif row[0] != config.SCHEMA_VERSION:
            raise RuntimeError(f"unsupported database schema version {row[0]}")


def record_song(sha, path, title, duration, model, scanned_at, stem_files) -> None:
    """Store a finished scan. stem_files is an iterable of (stem name, file name) pairs."""
    with closing(_connect()) as con, con:
        con.execute(
            "INSERT INTO songs (hash, model, path, title, duration, scanned_at) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(hash, model) DO UPDATE SET "
            "path=excluded.path, title=excluded.title, "
            "duration=excluded.duration, scanned_at=excluded.scanned_at",
            (sha, model, str(path), title, float(duration), scanned_at),
        )
        con.executemany(
            "INSERT INTO stems (song_hash, model, name, file, tier) "
            "VALUES (?, ?, ?, ?, 'bronze') "
            "ON CONFLICT(song_hash, model, name) DO UPDATE SET "
            "file=excluded.file, tier=excluded.tier",
            [(sha, model, name, file) for name, file in stem_files],
        )


def delete_song_records(sha: str) -> int:
    """Delete song rows (and cascading stem rows) for the given SHA.

    Returns 0 without creating the DB file if sha is blank or DB does not exist.
    """
    if not sha or not Path(config.DB_PATH).is_file():
        return 0
    with closing(_connect()) as con, con:
        cur = con.execute("DELETE FROM songs WHERE hash = ?", (sha,))
        return int(cur.rowcount or 0)


def find_song_hashes_by_path(path: str) -> list[str]:
    """Return distinct cached song SHAs recorded for the given source audio path."""
    if not path or not Path(config.DB_PATH).is_file():
        return []
    with closing(_connect()) as con:
        rows = con.execute(
            "SELECT DISTINCT hash FROM songs WHERE path = ?",
            (str(path),),
        ).fetchall()
    return [str(r[0]) for r in rows if r and r[0]]
