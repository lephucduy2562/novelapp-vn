-- Nâng cấp lược đồ lên phiên bản 46: thêm các cột chẩn đoán lần gọi AI cho writing_step.

ALTER TABLE writing_step ADD COLUMN attempt_index INTEGER;
ALTER TABLE writing_step ADD COLUMN first_token_ms INTEGER;
ALTER TABLE writing_step ADD COLUMN max_output_tokens_sent INTEGER;
ALTER TABLE writing_step ADD COLUMN max_output_tokens_source TEXT;
ALTER TABLE writing_step ADD COLUMN error_kind TEXT;
