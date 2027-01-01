CREATE TABLE accept_batch (
    id INTEGER PRIMARY KEY,
    chapter_id INTEGER NOT NULL REFERENCES chapter(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL
);

CREATE INDEX idx_accept_batch_chapter ON accept_batch(chapter_id);

ALTER TABLE ledger_change
    ADD COLUMN proposal_id INTEGER REFERENCES proposal(id) ON DELETE SET NULL;
ALTER TABLE ledger_change
    ADD COLUMN accept_batch_id INTEGER REFERENCES accept_batch(id) ON DELETE SET NULL;

CREATE INDEX idx_ledger_change_proposal ON ledger_change(proposal_id);
CREATE INDEX idx_ledger_change_accept_batch ON ledger_change(accept_batch_id);
