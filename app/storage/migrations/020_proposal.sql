-- Nâng cấp lược đồ lên phiên bản 20: bảng proposal, thêm address_term vào ledger_change, nới CHECK valid_to_day >= valid_from_day cho address_term để đổi cùng ngày tạo khoảng rỗng [d, d), thêm chapter_id cho character_core_version và choice_rule.

CREATE TABLE proposal (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id) ON DELETE CASCADE,
    chapter_version_id INTEGER NOT NULL REFERENCES chapter_version(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (
        kind IN ('core_change', 'choice_rule_change', 'address_change', 'tier_upgrade')
    ),
    character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
    payload_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'accepted', 'dismissed')
    ),
    created_at TEXT NOT NULL
);

CREATE INDEX idx_proposal_chapter_version_id ON proposal(chapter_version_id);

ALTER TABLE ledger_change RENAME TO ledger_change_old;

CREATE TABLE ledger_change (
    id INTEGER PRIMARY KEY,
    chapter_version_id INTEGER REFERENCES chapter_version(id) ON DELETE SET NULL,
    target_table TEXT NOT NULL CHECK (
        target_table IN (
            'state_row', 'relation', 'character_goal',
            'choice_rule', 'character_core_version', 'character',
            'address_term'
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

ALTER TABLE character_core_version ADD COLUMN chapter_id INTEGER REFERENCES chapter(id) ON DELETE SET NULL;
ALTER TABLE choice_rule ADD COLUMN chapter_id INTEGER REFERENCES chapter(id) ON DELETE SET NULL;

ALTER TABLE address_term RENAME TO address_term_old;

CREATE TABLE address_term (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id),
    speaker_character_id INTEGER NOT NULL REFERENCES character(id),
    listener_character_id INTEGER NOT NULL REFERENCES character(id),
    self_term TEXT NOT NULL,
    listener_term TEXT NOT NULL,
    situation TEXT NOT NULL DEFAULT 'default' CHECK (
        situation IN ('default', 'private', 'public', 'angry')
    ),
    valid_from_day INTEGER,
    valid_to_day INTEGER,
    from_chapter_number INTEGER,
    to_chapter_number INTEGER,
    change_reason TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'ai_suggested')),
    self_term_variants TEXT NOT NULL DEFAULT '[]',
    listener_term_variants TEXT NOT NULL DEFAULT '[]',
    usage_note TEXT NOT NULL DEFAULT '',
    CHECK (speaker_character_id != listener_character_id),
    CHECK (valid_from_day IS NULL OR valid_to_day IS NULL OR valid_to_day >= valid_from_day)
);

INSERT INTO address_term (
    id, book_id, speaker_character_id, listener_character_id,
    self_term, listener_term, situation,
    valid_from_day, valid_to_day, from_chapter_number, to_chapter_number,
    change_reason, source,
    self_term_variants, listener_term_variants, usage_note
)
SELECT
    id, book_id, speaker_character_id, listener_character_id,
    self_term, listener_term, situation,
    valid_from_day, valid_to_day, from_chapter_number, to_chapter_number,
    change_reason, source,
    self_term_variants, listener_term_variants, usage_note
FROM address_term_old;

DROP TABLE address_term_old;
