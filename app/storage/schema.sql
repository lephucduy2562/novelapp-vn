-- Lược đồ gốc (phiên bản 1) cho cơ sở dữ liệu SQLite của NovelApp-VN

CREATE TABLE book (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE chapter (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id),
    number INTEGER NOT NULL,
    title TEXT NOT NULL,
    current_chapter_version_id INTEGER REFERENCES chapter_version(id),
    story_day_start INTEGER,
    story_day_end INTEGER,
    summary TEXT NOT NULL DEFAULT '',
    deleted INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE chapter_version (
    id INTEGER PRIMARY KEY,
    chapter_id INTEGER NOT NULL REFERENCES chapter(id),
    content TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('manual', 'ai_draft', 'ai_refine', 'restore')),
    created_at TEXT NOT NULL
);

CREATE TABLE login_session (
    token_hash TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE app_setting (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

PRAGMA user_version = 1;
