-- Nâng cấp lược đồ lên phiên bản 15: sổ nhân vật, bỏ bốn cột cũ của character, thêm cột cho story_event và chỉ mục memory_fts

ALTER TABLE character ADD COLUMN tier TEXT NOT NULL DEFAULT 'support' CHECK (tier IN ('main', 'support', 'extra'));
ALTER TABLE character ADD COLUMN core_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE character ADD COLUMN last_seen_chapter_number INTEGER;

ALTER TABLE character DROP COLUMN personality;
ALTER TABLE character DROP COLUMN speech_style;
ALTER TABLE character DROP COLUMN signature_gestures;
ALTER TABLE character DROP COLUMN goal;

ALTER TABLE story_event ADD COLUMN importance_source TEXT NOT NULL DEFAULT 'derived' CHECK (
    importance_source IN ('derived', 'manual')
);
ALTER TABLE story_event ADD COLUMN status TEXT NOT NULL DEFAULT 'active' CHECK (
    status IN ('active', 'digested', 'retired')
);
ALTER TABLE story_event ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1));
ALTER TABLE story_event ADD COLUMN last_used_chapter_number INTEGER;

CREATE TABLE choice_rule (
    id INTEGER PRIMARY KEY,
    character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
    when_tags TEXT NOT NULL DEFAULT '[]',
    when_text TEXT NOT NULL DEFAULT '',
    then_text TEXT NOT NULL,
    because_text TEXT NOT NULL DEFAULT '',
    unless_text TEXT NOT NULL DEFAULT '',
    against_type INTEGER NOT NULL DEFAULT 0 CHECK (against_type IN (0, 1)),
    valid_from_day INTEGER,
    valid_to_day INTEGER,
    closed INTEGER NOT NULL DEFAULT 0 CHECK (closed IN (0, 1)),
    last_used_chapter_number INTEGER,
    source TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'ai', 'ai_suggested')),
    created_at TEXT NOT NULL
);

CREATE TABLE character_core_version (
    id INTEGER PRIMARY KEY,
    character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
    field TEXT NOT NULL CHECK (
        field IN (
            'identity', 'appearance', 'values', 'worldview', 'fear',
            'long_goal', 'thinking', 'under_pressure', 'limits', 'speech',
            'competence', 'blind_spots', 'self_vs_actual', 'attitude_to_main'
        )
    ),
    value TEXT NOT NULL,
    valid_from_day INTEGER,
    change_reason TEXT NOT NULL DEFAULT '',
    evidence_story_event_ids TEXT NOT NULL DEFAULT '[]',
    source TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'ai', 'ai_suggested')),
    confirmed INTEGER NOT NULL DEFAULT 0 CHECK (confirmed IN (0, 1)),
    chapter_version_id INTEGER REFERENCES chapter_version(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE state_row (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id) ON DELETE CASCADE,
    subject_character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
    attr_key TEXT NOT NULL CHECK (
        attr_key IN (
            'location', 'body', 'possession', 'mood', 'preoccupation',
            'role', 'appearance', 'habit', 'skill', 'other'
        )
    ),
    value TEXT NOT NULL,
    valid_from_day INTEGER,
    valid_to_day INTEGER,
    from_chapter_number INTEGER,
    to_chapter_number INTEGER,
    from_story_event_id INTEGER REFERENCES story_event(id) ON DELETE SET NULL,
    pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
    last_used_chapter_number INTEGER,
    source TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'ai', 'ai_suggested')),
    created_at TEXT NOT NULL
);

CREATE TABLE relation (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id) ON DELETE CASCADE,
    from_character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
    to_character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
    warmth INTEGER NOT NULL DEFAULT 0 CHECK (warmth BETWEEN -2 AND 2),
    note TEXT NOT NULL DEFAULT '',
    valid_from_day INTEGER,
    valid_to_day INTEGER,
    from_chapter_number INTEGER,
    to_chapter_number INTEGER,
    from_story_event_id INTEGER REFERENCES story_event(id) ON DELETE SET NULL,
    source TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'ai', 'ai_suggested')),
    created_at TEXT NOT NULL,
    CHECK (from_character_id <> to_character_id)
);

CREATE TABLE character_goal (
    id INTEGER PRIMARY KEY,
    character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
    content TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK (
        status IN ('active', 'achieved', 'failed', 'abandoned')
    ),
    opened_chapter_number INTEGER,
    closed_chapter_number INTEGER,
    plot_thread_id INTEGER REFERENCES plot_thread(id) ON DELETE SET NULL,
    from_story_event_id INTEGER REFERENCES story_event(id) ON DELETE SET NULL,
    source TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'ai', 'ai_suggested')),
    created_at TEXT NOT NULL
);

CREATE TABLE ledger_change (
    id INTEGER PRIMARY KEY,
    chapter_version_id INTEGER REFERENCES chapter_version(id) ON DELETE SET NULL,
    target_table TEXT NOT NULL CHECK (
        target_table IN (
            'state_row', 'relation', 'character_goal',
            'choice_rule', 'character_core_version', 'character'
        )
    ),
    target_id INTEGER NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('insert', 'update', 'close')),
    before_json TEXT,
    after_json TEXT,
    undone INTEGER NOT NULL DEFAULT 0 CHECK (undone IN (0, 1)),
    created_at TEXT NOT NULL
);

CREATE TABLE event_link (
    id INTEGER PRIMARY KEY,
    story_event_id INTEGER NOT NULL REFERENCES story_event(id) ON DELETE CASCADE,
    target_table TEXT NOT NULL CHECK (
        target_table IN ('character_goal', 'plot_thread', 'foreshadow', 'story_fact')
    ),
    target_id INTEGER NOT NULL,
    chapter_version_id INTEGER REFERENCES chapter_version(id) ON DELETE SET NULL
);

CREATE VIRTUAL TABLE memory_fts USING fts5(
    content,
    target_table UNINDEXED,
    target_id UNINDEXED,
    tokenize = 'unicode61 remove_diacritics 0'
);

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

CREATE TRIGGER memory_fts_state_row_insert
AFTER INSERT ON state_row
BEGIN
    INSERT INTO memory_fts (content, target_table, target_id)
    VALUES (NEW.value, 'state_row', NEW.id);
END;

CREATE TRIGGER memory_fts_state_row_update
AFTER UPDATE OF value ON state_row
BEGIN
    DELETE FROM memory_fts
    WHERE target_table = 'state_row' AND target_id = OLD.id;
    INSERT INTO memory_fts (content, target_table, target_id)
    VALUES (NEW.value, 'state_row', NEW.id);
END;

CREATE TRIGGER memory_fts_state_row_delete
AFTER DELETE ON state_row
BEGIN
    DELETE FROM memory_fts
    WHERE target_table = 'state_row' AND target_id = OLD.id;
END;

INSERT INTO memory_fts (content, target_table, target_id)
SELECT content, 'story_event', id
FROM story_event
WHERE deleted = 0;

INSERT INTO memory_fts (content, target_table, target_id)
SELECT value, 'state_row', id
FROM state_row;
