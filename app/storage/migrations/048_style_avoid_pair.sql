-- GĐ5 5.8 (Q226): Thư viện cặp "tránh / dùng thay" riêng của từng sách và thêm nguồn ai_patch cho chapter_version.

CREATE TABLE IF NOT EXISTS style_avoid_pair (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL REFERENCES book(id) ON DELETE CASCADE,
    avoid_text TEXT NOT NULL,
    prefer_text TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE (book_id, avoid_text)
);

CREATE INDEX IF NOT EXISTS idx_style_avoid_pair_book_id
    ON style_avoid_pair(book_id);

CREATE TABLE chapter_version_new (
    id INTEGER PRIMARY KEY,
    chapter_id INTEGER NOT NULL REFERENCES chapter(id),
    content TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    source TEXT NOT NULL CHECK (
        source IN ('manual', 'ai_draft', 'ai_refine', 'ai_patch', 'restore')
    ),
    created_at TEXT NOT NULL
);

INSERT INTO chapter_version_new (id, chapter_id, content, sha256, source, created_at)
SELECT id, chapter_id, content, sha256, source, created_at
FROM chapter_version;

DROP TABLE chapter_version;
ALTER TABLE chapter_version_new RENAME TO chapter_version;
