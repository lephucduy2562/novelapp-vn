-- Nâng cấp lược đồ lên phiên bản 29: nợ truyện (foreshadow), lần chạm (foreshadow_event) và việc ngoài trang (story_event.offstage)

CREATE TABLE foreshadow_new (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id),
    content TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (
        status IN ('open', 'partially', 'resolved', 'dropped')
    ),
    planted_chapter_number INTEGER,
    resolved_chapter_number INTEGER,
    kind TEXT NOT NULL DEFAULT 'setup' CHECK (
        kind IN ('setup', 'question', 'consequence')
    ),
    label TEXT NOT NULL DEFAULT '',
    weight TEXT NOT NULL DEFAULT 'minor' CHECK (
        weight IN ('major', 'minor')
    ),
    holder_character_id INTEGER REFERENCES character(id) ON DELETE SET NULL,
    payoff_plan TEXT NOT NULL DEFAULT '',
    key_terms TEXT NOT NULL DEFAULT '[]',
    earliest_chapter_number INTEGER,
    after_plot_unit_id INTEGER REFERENCES plot_unit(id) ON DELETE SET NULL,
    due_by_chapter_number INTEGER,
    remind_every INTEGER,
    long_running INTEGER NOT NULL DEFAULT 0 CHECK (long_running IN (0, 1)),
    nurture_min_plants INTEGER,
    nurture_min_chapters INTEGER,
    source TEXT NOT NULL DEFAULT 'author' CHECK (
        source IN ('author', 'ai')
    ),
    deleted INTEGER NOT NULL DEFAULT 0 CHECK (deleted IN (0, 1))
);

INSERT INTO foreshadow_new (
    id, book_id, content, status, planted_chapter_number, resolved_chapter_number, deleted
)
SELECT
    id,
    book_id,
    content,
    CASE status
        WHEN 'planted' THEN 'open'
        WHEN 'hinted' THEN 'open'
        ELSE status
    END,
    planted_chapter_number,
    resolved_chapter_number,
    deleted
FROM foreshadow;

DROP TABLE foreshadow;
ALTER TABLE foreshadow_new RENAME TO foreshadow;

CREATE TABLE foreshadow_event (
    id INTEGER PRIMARY KEY,
    foreshadow_id INTEGER NOT NULL REFERENCES foreshadow(id) ON DELETE CASCADE,
    chapter_id INTEGER NOT NULL REFERENCES chapter(id) ON DELETE CASCADE,
    chapter_version_id INTEGER REFERENCES chapter_version(id) ON DELETE SET NULL,
    action TEXT NOT NULL CHECK (
        action IN ('plant', 'hint', 'mention', 'partial', 'payoff', 'drop')
    ),
    quote TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL CHECK (
        source IN ('author', 'outline', 'ai', 'code')
    ),
    plant_mode TEXT CHECK (
        plant_mode IS NULL
        OR plant_mode IN (
            'parallel_scene',
            'passing_detail',
            'odd_behavior',
            'third_party',
            'unexplained_effect',
            'misread'
        )
    ),
    payoff_mode TEXT CHECK (
        payoff_mode IS NULL
        OR payoff_mode IN (
            'recontext',
            'confession',
            'evidence',
            'overheard',
            'flashback',
            'caught'
        )
    ),
    created_at TEXT NOT NULL
);

ALTER TABLE story_event ADD COLUMN offstage INTEGER NOT NULL DEFAULT 0 CHECK (offstage IN (0, 1));
