-- Nâng cấp lược đồ lên phiên bản 38: thêm summary_so_far cho book, now_text cho character, bỏ summary_stale của plot_unit, tạo bảng consolidation

ALTER TABLE book ADD COLUMN summary_so_far TEXT NOT NULL DEFAULT '';

ALTER TABLE character ADD COLUMN now_text TEXT NOT NULL DEFAULT '';

ALTER TABLE plot_unit DROP COLUMN summary_stale;

CREATE TABLE consolidation (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id) ON DELETE CASCADE,
    plot_unit_id INTEGER NOT NULL REFERENCES plot_unit(id) ON DELETE CASCADE,
    level TEXT NOT NULL CHECK (level IN ('act', 'arc')),
    before_json TEXT NOT NULL,
    after_json TEXT NOT NULL,
    input_json TEXT NOT NULL,
    undone INTEGER NOT NULL DEFAULT 0 CHECK (undone IN (0, 1)),
    created_at TEXT NOT NULL
);

CREATE INDEX idx_consolidation_plot_unit_id ON consolidation(plot_unit_id);
