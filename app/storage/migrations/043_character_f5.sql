-- Nâng cấp lược đồ lên phiên bản 43: dấu vết hành xử (character_scene_trace), câu trích trên state_row, mốc nâng hạng character, mở rộng proposal và ledger_change.

CREATE TABLE character_scene_trace (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL REFERENCES book(id) ON DELETE CASCADE,
    character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
    chapter_id INTEGER NOT NULL REFERENCES chapter(id) ON DELETE CASCADE,
    chapter_version_id INTEGER NOT NULL REFERENCES chapter_version(id) ON DELETE CASCADE,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX idx_character_scene_trace_book_char
    ON character_scene_trace(book_id, character_id, chapter_id);

CREATE INDEX idx_character_scene_trace_chapter_ver
    ON character_scene_trace(chapter_id, chapter_version_id);

ALTER TABLE state_row ADD COLUMN quote TEXT NOT NULL DEFAULT '';

ALTER TABLE character ADD COLUMN promoted_from_extra_at TEXT;

ALTER TABLE proposal RENAME TO proposal_old;

CREATE TABLE proposal (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id) ON DELETE CASCADE,
    chapter_version_id INTEGER NOT NULL REFERENCES chapter_version(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (
        kind IN (
            'core_change',
            'address_change',
            'address_new',
            'character_new',
            'debt_drop',
            'thread_close',
            'bond_new',
            'core_draft'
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
            'character_core_version', 'character',
            'address_term', 'foreshadow', 'foreshadow_event',
            'plot_thread', 'character_knowledge',
            'lore_entry', 'plot_unit', 'character_pair'
        )
    ),
    target_id INTEGER NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('insert', 'update', 'close')),
    before_json TEXT,
    after_json TEXT,
    undone INTEGER NOT NULL DEFAULT 0 CHECK (undone IN (0, 1)),
    origin TEXT NOT NULL DEFAULT 'ledger' CHECK (
        origin IN ('ledger', 'proposal', 'summarize', 'act_close')
    ),
    created_at TEXT NOT NULL
);

INSERT INTO ledger_change (
    id, chapter_version_id, target_table, target_id, action,
    before_json, after_json, undone, origin, created_at
)
SELECT
    id, chapter_version_id, target_table, target_id, action,
    before_json, after_json, undone, origin, created_at
FROM ledger_change_old;

DROP TABLE ledger_change_old;
