-- Nâng cấp lược đồ lên phiên bản 4: sổ thiết lập, tuyến truyện, phục bút

CREATE TABLE lore_entry (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id),
    parent_id INTEGER REFERENCES lore_entry(id),
    title TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    always_include INTEGER NOT NULL DEFAULT 0 CHECK (always_include IN (0, 1)),
    deleted INTEGER NOT NULL DEFAULT 0 CHECK (deleted IN (0, 1)),
    deleted_with_parent INTEGER NOT NULL DEFAULT 0 CHECK (deleted_with_parent IN (0, 1))
);

CREATE TABLE plot_thread (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id),
    parent_id INTEGER REFERENCES plot_thread(id),
    title TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'planned' CHECK (
        status IN ('planned', 'active', 'done', 'dropped')
    ),
    position INTEGER NOT NULL,
    deleted INTEGER NOT NULL DEFAULT 0 CHECK (deleted IN (0, 1)),
    deleted_with_parent INTEGER NOT NULL DEFAULT 0 CHECK (deleted_with_parent IN (0, 1))
);

CREATE TABLE foreshadow (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id),
    content TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'planted' CHECK (
        status IN ('planted', 'hinted', 'resolved', 'dropped')
    ),
    planted_chapter_number INTEGER,
    resolved_chapter_number INTEGER,
    use_in_next_chapter INTEGER NOT NULL DEFAULT 0 CHECK (use_in_next_chapter IN (0, 1)),
    deleted INTEGER NOT NULL DEFAULT 0 CHECK (deleted IN (0, 1))
);
