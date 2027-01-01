-- Nâng cấp lược đồ lên phiên bản 31: dựng lại bảng proposal thêm kind 'character_new'.

ALTER TABLE proposal RENAME TO proposal_old;

CREATE TABLE proposal (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id) ON DELETE CASCADE,
    chapter_version_id INTEGER NOT NULL REFERENCES chapter_version(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (
        kind IN ('core_change', 'choice_rule_change', 'address_change', 'address_new', 'character_new')
    ),
    character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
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
