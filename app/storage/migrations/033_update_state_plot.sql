-- Nâng cấp lược đồ lên phiên bản 33: thêm kind 'debt_drop'/'thread_close' và character_id trống được cho proposal; thêm 4 bảng sổ cốt truyện vào ledger_change; thêm cột action cho event_link.

ALTER TABLE proposal RENAME TO proposal_old;

CREATE TABLE proposal (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id) ON DELETE CASCADE,
    chapter_version_id INTEGER NOT NULL REFERENCES chapter_version(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (
        kind IN (
            'core_change',
            'choice_rule_change',
            'address_change',
            'address_new',
            'character_new',
            'debt_drop',
            'thread_close'
        )
    ),
    character_id INTEGER REFERENCES character(id) ON DELETE CASCADE,
    payload_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'accepted', 'dismissed')
    ),
    created_at TEXT NOT NULL
);

INSERT INTO proposal (
    id, book_id, chapter_version_id, kind, character_id, payload_json, status, created_at
)
SELECT
    id, book_id, chapter_version_id, kind, character_id, payload_json, status, created_at
FROM proposal_old;

DROP TABLE proposal_old;

CREATE INDEX idx_proposal_chapter_version_id ON proposal(chapter_version_id);

ALTER TABLE ledger_change RENAME TO ledger_change_old;

CREATE TABLE ledger_change (
    id INTEGER PRIMARY KEY,
    chapter_version_id INTEGER REFERENCES chapter_version(id) ON DELETE SET NULL,
    target_table TEXT NOT NULL CHECK (
        target_table IN (
            'state_row', 'relation', 'character_goal',
            'choice_rule', 'character_core_version', 'character',
            'address_term', 'foreshadow', 'foreshadow_event',
            'plot_thread', 'character_knowledge'
        )
    ),
    target_id INTEGER NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('insert', 'update', 'close')),
    before_json TEXT,
    after_json TEXT,
    undone INTEGER NOT NULL DEFAULT 0 CHECK (undone IN (0, 1)),
    created_at TEXT NOT NULL
);

INSERT INTO ledger_change (
    id, chapter_version_id, target_table, target_id, action,
    before_json, after_json, undone, created_at
)
SELECT
    id, chapter_version_id, target_table, target_id, action,
    before_json, after_json, undone, created_at
FROM ledger_change_old;

DROP TABLE ledger_change_old;

ALTER TABLE event_link ADD COLUMN action TEXT;
