-- Nâng cấp lược đồ lên phiên bản 51: thêm cột book_id cho writing_step và điền cho dòng cũ từ chương.

ALTER TABLE writing_step ADD COLUMN book_id INTEGER REFERENCES book(id) ON DELETE SET NULL;

UPDATE writing_step
SET book_id = (
    SELECT c.book_id
    FROM chapter c
    WHERE c.id = COALESCE(
        writing_step.chapter_id,
        (SELECT wr.chapter_id FROM writing_run wr WHERE wr.id = writing_step.writing_run_id)
    )
)
WHERE book_id IS NULL;
