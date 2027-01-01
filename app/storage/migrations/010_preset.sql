-- Nâng cấp lược đồ lên phiên bản 10: tạo bảng preset (thiết lập sẵn chung và theo từng sách)

CREATE TABLE preset (
    id INTEGER PRIMARY KEY,
    book_id INTEGER UNIQUE REFERENCES book(id),
    config_json TEXT NOT NULL DEFAULT '{}'
);
