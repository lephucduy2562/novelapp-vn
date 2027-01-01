# Nguồn và giấy phép (NOTICE)

NovelApp-VN phát hành theo giấy phép GNU Affero General Public License v3.0 (AGPL-3.0). Toàn văn ở file LICENSE.

## 1. Dự án gốc

NovelApp-VN bắt đầu từ việc dùng và tìm hiểu novel-app, một ứng dụng viết truyện tiếng Trung cũng theo giấy phép AGPL-3.0:
https://github.com/gelijunge22-code/novel-app

- Ý tưởng chia việc viết cho nhiều vai AI, và nhiều chức năng của app, bắt nguồn từ dự án này.
- File web/css/tokens.css lấy lại các dòng khai báo phông chữ và cách đặt thang khoảng cách, cỡ chữ từ một bản Việt hóa của novel-app, rồi sửa trong năm 2026. Màu, bo góc và bóng đổ là thiết kế mới.
- Phần mã Python, JavaScript, CSS và HTML còn lại được viết mới, không chép từ novel-app.

Cảm ơn tác giả novel-app đã chia sẻ mã nguồn.

## 2. Phông chữ đi kèm

Hai bộ phông dưới đây được giữ nguyên bản, theo giấy phép SIL Open Font License 1.1. Toàn văn giấy phép nằm ở file OFL.txt trong thư mục của từng phông.

- Be Vietnam Pro, ở web/fonts/bevietnampro/. Copyright 2021 The Be Vietnam Pro Project Authors (https://github.com/bettergui/BeVietnamPro).
- Literata, ở web/fonts/literata/. Copyright 2017 The Literata Project Authors (https://github.com/googlefonts/literata).

## 3. Hình vẽ

Tranh Non nước và các chất liệu giấy, sơn mài trong app được vẽ bằng mã (web/js/landscape_*.js, web/css/decor.css), không dùng ảnh có sẵn.

## 4. Thư viện Python

App dùng FastAPI, Uvicorn và HTTPX; bộ kiểm thử dùng pytest. Các thư viện này được cài riêng qua requirements.txt, không chép vào đây, và theo giấy phép của từng dự án.
