-- Nâng cấp lược đồ lên phiên bản 41: hồ sơ nhân vật năm mảng và hộp ba ý; gỡ bảng choice_rule, hàng lịch sử khóa thẻ cũ và custom_situation_tags.

DROP TABLE IF EXISTS choice_rule;

DELETE FROM character_core_version
WHERE field NOT IN (
    'identity',
    'knowledge_voice',
    'inner_nature',
    'appearance',
    'backstory',
    'snapshot'
);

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
FROM proposal_old
WHERE kind <> 'choice_rule_change';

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
            'lore_entry', 'plot_unit'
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
FROM ledger_change_old
WHERE target_table <> 'choice_rule';

DROP TABLE ledger_change_old;

UPDATE preset
SET config_json = json_remove(config_json, '$.custom_situation_tags')
WHERE json_valid(config_json)
  AND json_type(config_json, '$.custom_situation_tags') IS NOT NULL;
