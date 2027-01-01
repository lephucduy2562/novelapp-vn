-- Nâng cấp lược đồ lên phiên bản 42: bảng character_pair (thẻ đôi), bỏ relation.warmth, thêm relation.bond_role, bỏ address_term.situation.

CREATE TABLE character_pair (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL REFERENCES book(id) ON DELETE CASCADE,
    first_character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
    second_character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
    shared_history TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'ai_suggested')),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK (first_character_id < second_character_id),
    UNIQUE (book_id, first_character_id, second_character_id)
);

CREATE INDEX idx_character_pair_book ON character_pair(book_id);

ALTER TABLE relation RENAME TO relation_old;

CREATE TABLE relation (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id) ON DELETE CASCADE,
    from_character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
    to_character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
    bond_role TEXT NOT NULL DEFAULT '',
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

INSERT INTO relation (
    id, book_id, from_character_id, to_character_id,
    bond_role, note, valid_from_day, valid_to_day,
    from_chapter_number, to_chapter_number,
    from_story_event_id, source, created_at
)
SELECT
    id, book_id, from_character_id, to_character_id,
    '', note, valid_from_day, valid_to_day,
    from_chapter_number, to_chapter_number,
    from_story_event_id, source, created_at
FROM relation_old;

DROP TABLE relation_old;

ALTER TABLE address_term RENAME TO address_term_old;

CREATE TABLE address_term (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id),
    speaker_character_id INTEGER NOT NULL REFERENCES character(id),
    listener_character_id INTEGER NOT NULL REFERENCES character(id),
    self_term TEXT NOT NULL,
    listener_term TEXT NOT NULL,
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
    self_term, listener_term,
    valid_from_day, valid_to_day, from_chapter_number, to_chapter_number,
    change_reason, source,
    self_term_variants, listener_term_variants, usage_note
)
SELECT
    id, book_id, speaker_character_id, listener_character_id,
    self_term, listener_term,
    valid_from_day, valid_to_day, from_chapter_number, to_chapter_number,
    change_reason, source,
    self_term_variants, listener_term_variants, usage_note
FROM address_term_old
WHERE situation = 'default';

DROP TABLE address_term_old;

UPDATE proposal
SET status = 'dismissed'
WHERE status = 'pending'
  AND kind IN ('address_change', 'address_new')
  AND (
      (
          json_extract(payload_json, '$.situation') IS NOT NULL
          AND json_extract(payload_json, '$.situation') <> 'default'
      )
      OR (
          kind = 'address_change'
          AND json_extract(payload_json, '$.address_term_id') IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM address_term a
              WHERE a.id = CAST(json_extract(payload_json, '$.address_term_id') AS INTEGER)
          )
      )
  );

UPDATE proposal
SET payload_json = json_remove(payload_json, '$.situation')
WHERE kind IN ('address_change', 'address_new')
  AND json_extract(payload_json, '$.situation') IS NOT NULL;
