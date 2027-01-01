-- GĐ5 5.9 (Q225): Bảng save_checkpoint, cột cờ nợ chapter_version.quality_debt,
-- cờ có thể cũ chapter.maybe_stale_from_chapter_id, loại sự kiện hard_fact và gói proposal update_state_bundle.

ALTER TABLE chapter_version
    ADD COLUMN quality_debt INTEGER NOT NULL DEFAULT 0 CHECK (quality_debt IN (0, 1));

ALTER TABLE chapter
    ADD COLUMN maybe_stale_from_chapter_id INTEGER REFERENCES chapter(id) ON DELETE SET NULL;

CREATE TABLE save_checkpoint (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chapter_version_id INTEGER NOT NULL REFERENCES chapter_version(id) ON DELETE CASCADE,
    step TEXT NOT NULL CHECK (step IN ('summarize', 'update_state')),
    text_sha256 TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('extracted', 'applied', 'pending_bundle', 'text_mismatch', 'failed')
    ),
    output_json TEXT NOT NULL DEFAULT '{}',
    dropped_json TEXT NOT NULL DEFAULT '[]',
    writing_step_id INTEGER REFERENCES writing_step(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    applied_at TEXT,
    UNIQUE (chapter_version_id, step)
);

CREATE INDEX idx_save_checkpoint_version_step
    ON save_checkpoint(chapter_version_id, step);

CREATE TABLE story_event_new (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id),
    chapter_id INTEGER REFERENCES chapter(id),
    story_day INTEGER,
    day_certainty TEXT NOT NULL DEFAULT 'exact' CHECK (
        day_certainty IN ('exact', 'approximate', 'unknown')
    ),
    time_of_day TEXT CHECK (
        time_of_day IS NULL OR time_of_day IN ('morning', 'noon', 'afternoon', 'evening', 'night')
    ),
    content TEXT NOT NULL,
    character_ids TEXT NOT NULL DEFAULT '[]',
    importance INTEGER NOT NULL DEFAULT 2 CHECK (importance BETWEEN 1 AND 3),
    deleted INTEGER NOT NULL DEFAULT 0,
    scene_index INTEGER CHECK (scene_index IS NULL OR scene_index >= 1),
    kind TEXT CHECK (
        kind IS NULL
        OR kind IN ('action', 'talk', 'decision', 'reveal', 'change', 'detail', 'hard_fact')
    ),
    quote TEXT NOT NULL DEFAULT '',
    chapter_version_id INTEGER REFERENCES chapter_version(id),
    importance_source TEXT NOT NULL DEFAULT 'derived' CHECK (
        importance_source IN ('derived', 'manual')
    ),
    status TEXT NOT NULL DEFAULT 'active' CHECK (
        status IN ('active', 'digested', 'retired')
    ),
    pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
    last_used_chapter_number INTEGER,
    hidden_witness_ids TEXT NOT NULL DEFAULT '[]',
    offstage INTEGER NOT NULL DEFAULT 0 CHECK (offstage IN (0, 1)),
    hard_fact_kind TEXT CHECK (
        hard_fact_kind IS NULL
        OR hard_fact_kind IN ('number', 'money', 'deadline', 'term', 'visibility')
    ),
    CHECK ((day_certainty = 'unknown') = (story_day IS NULL))
);

INSERT INTO story_event_new (
    id, book_id, chapter_id, story_day, day_certainty, time_of_day,
    content, character_ids, importance, deleted,
    scene_index, kind, quote, chapter_version_id,
    importance_source, status, pinned, last_used_chapter_number,
    hidden_witness_ids, offstage, hard_fact_kind
)
SELECT
    id, book_id, chapter_id, story_day, day_certainty, time_of_day,
    content, character_ids, importance, deleted,
    scene_index, kind, quote, chapter_version_id,
    importance_source, status, pinned, last_used_chapter_number,
    hidden_witness_ids, offstage, NULL
FROM story_event;

DROP TABLE story_event;
ALTER TABLE story_event_new RENAME TO story_event;

CREATE TRIGGER memory_fts_story_event_insert
AFTER INSERT ON story_event
WHEN NEW.deleted = 0
BEGIN
    INSERT INTO memory_fts (content, target_table, target_id)
    VALUES (NEW.content, 'story_event', NEW.id);
END;

CREATE TRIGGER memory_fts_story_event_update
AFTER UPDATE OF content, deleted ON story_event
BEGIN
    DELETE FROM memory_fts
    WHERE target_table = 'story_event' AND target_id = OLD.id;
    INSERT INTO memory_fts (content, target_table, target_id)
    SELECT NEW.content, 'story_event', NEW.id
    WHERE NEW.deleted = 0;
END;

CREATE TRIGGER memory_fts_story_event_delete
AFTER DELETE ON story_event
BEGIN
    DELETE FROM memory_fts
    WHERE target_table = 'story_event' AND target_id = OLD.id;
END;

CREATE TABLE proposal_new (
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
            'core_draft',
            'update_state_bundle'
        )
    ),
    character_id INTEGER REFERENCES character(id) ON DELETE CASCADE,
    payload_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'accepted', 'dismissed')
    ),
    created_at TEXT NOT NULL
);

INSERT INTO proposal_new (
    id, book_id, chapter_version_id, kind, character_id, payload_json, status, created_at
)
SELECT
    id, book_id, chapter_version_id, kind, character_id, payload_json, status, created_at
FROM proposal;

DROP TABLE proposal;
ALTER TABLE proposal_new RENAME TO proposal;

CREATE INDEX idx_proposal_chapter_version_id ON proposal(chapter_version_id);
