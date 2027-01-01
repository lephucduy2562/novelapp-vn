-- Nâng cấp lược đồ lên phiên bản 37: mở rộng ledger_change thêm cột origin và bảng lore_entry, plot_unit

ALTER TABLE ledger_change RENAME TO ledger_change_old;

CREATE TABLE ledger_change (
    id INTEGER PRIMARY KEY,
    chapter_version_id INTEGER REFERENCES chapter_version(id) ON DELETE SET NULL,
    target_table TEXT NOT NULL CHECK (
        target_table IN (
            'state_row', 'relation', 'character_goal',
            'choice_rule', 'character_core_version', 'character',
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
    before_json, after_json, undone, 'ledger', created_at
FROM ledger_change_old;

DROP TABLE ledger_change_old;
