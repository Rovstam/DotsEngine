"""SQLite index of scanned songs (the cache folders are the source of truth for completeness)."""
import sqlite3
from contextlib import closing

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS songs (
    hash TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    title TEXT NOT NULL,
    duration REAL NOT NULL,
    model TEXT NOT NULL,
    scanned_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stems (
    song_hash TEXT NOT NULL REFERENCES songs(hash) ON DELETE CASCADE,
    name TEXT NOT NULL,
    file TEXT NOT NULL,
    tier TEXT NOT NULL DEFAULT 'bronze',
    PRIMARY KEY (song_hash, name)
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


def _connect():
    config.CACHE_ROOT.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(config.DB_PATH, timeout=10)
    con.execute("PRAGMA foreign_keys = ON")
    return con


def init_db():
    with closing(_connect()) as con, con:
        con.executescript(SCHEMA)
        row = con.execute("SELECT version FROM schema_version").fetchone()
        if row is None:
            con.execute("INSERT INTO schema_version (version) VALUES (?)", (config.SCHEMA_VERSION,))
        elif row[0] != config.SCHEMA_VERSION:
            raise RuntimeError(f"unsupported database schema version {row[0]}")


def record_song(sha, path, title, duration, model, scanned_at, stem_files):
    """Store a finished scan. stem_files is a list of (stem name, file name) pairs."""
    with closing(_connect()) as con, con:
        con.execute(
            "INSERT INTO songs (hash, path, title, duration, model, scanned_at) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(hash) DO UPDATE SET path=excluded.path, title=excluded.title, "
            "duration=excluded.duration, model=excluded.model, scanned_at=excluded.scanned_at",
            (sha, str(path), title, float(duration), model, scanned_at),
        )
        con.executemany(
            "INSERT INTO stems (song_hash, name, file, tier) VALUES (?, ?, ?, 'bronze') "
            "ON CONFLICT(song_hash, name) DO UPDATE SET file=excluded.file, tier=excluded.tier",
            [(sha, name, file) for name, file in stem_files],
        )
