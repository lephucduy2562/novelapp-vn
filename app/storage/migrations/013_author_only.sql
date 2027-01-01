ALTER TABLE fixed_fact ADD COLUMN author_only INTEGER NOT NULL DEFAULT 0 CHECK (author_only IN (0, 1));
ALTER TABLE lore_entry ADD COLUMN author_only INTEGER NOT NULL DEFAULT 0 CHECK (author_only IN (0, 1));
