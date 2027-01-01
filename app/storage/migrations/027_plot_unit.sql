-- Nâng cấp lược đồ lên phiên bản 27: bảng plot_unit (arc, hồi) và cột chapter.plot_unit_id

CREATE TABLE plot_unit (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id),
    parent_id INTEGER REFERENCES plot_unit(id),
    level TEXT NOT NULL CHECK (level IN ('arc', 'act')),
    title TEXT NOT NULL DEFAULT '',
    purpose TEXT NOT NULL DEFAULT '',
    start_state TEXT NOT NULL DEFAULT '',
    end_state TEXT NOT NULL DEFAULT '',
    turn TEXT NOT NULL DEFAULT '',
    planned_chapters INTEGER CHECK (planned_chapters IS NULL OR planned_chapters >= 1),
    stage_notes TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'planned' CHECK (status IN ('planned', 'active', 'closed')),
    summary TEXT NOT NULL DEFAULT '',
    summary_so_far TEXT NOT NULL DEFAULT '',
    summary_stale INTEGER NOT NULL DEFAULT 0 CHECK (summary_stale IN (0, 1))
);

ALTER TABLE chapter ADD COLUMN plot_unit_id INTEGER REFERENCES plot_unit(id);

INSERT INTO plot_unit (book_id, parent_id, level, title, status)
SELECT id, NULL, 'arc', '', 'active'
FROM book
WHERE EXISTS (SELECT 1 FROM chapter c WHERE c.book_id = book.id)
ORDER BY id;

INSERT INTO plot_unit (book_id, parent_id, level, title, status)
SELECT book_id, id, 'act', '', 'active'
FROM plot_unit
WHERE level = 'arc'
ORDER BY id;

UPDATE chapter
SET plot_unit_id = (
    SELECT p.id
    FROM plot_unit p
    WHERE p.book_id = chapter.book_id AND p.level = 'act'
    ORDER BY p.id
    LIMIT 1
);
