CREATE TABLE author_edit (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id) ON DELETE CASCADE,
    target_table TEXT NOT NULL,
    target_id INTEGER NOT NULL,
    field TEXT,
    action TEXT NOT NULL CHECK (action IN ('create', 'update', 'delete', 'restore')),
    before_json TEXT,
    after_json TEXT,
    restored_from_id INTEGER REFERENCES author_edit(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX idx_author_edit_target ON author_edit(target_table, target_id);
