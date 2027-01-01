-- Nâng cấp lược đồ lên phiên bản 32: thêm cột nguồn (source) cho bảng plot_thread.

ALTER TABLE plot_thread ADD COLUMN source TEXT NOT NULL DEFAULT 'author' CHECK (source IN ('author', 'ai'));
