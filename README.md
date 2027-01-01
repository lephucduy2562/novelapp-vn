# NovelApp-VN

Ứng dụng viết tiểu thuyết tiếng Việt cùng AI, chạy ngay trên máy của bạn. Tác giả đưa định hướng và duyệt dàn ý, AI viết chương, còn app ghi nhớ nhân vật, sự kiện và ai đang biết điều gì.

App dùng được đủ các bước từ lập truyện tới xuất bản thảo, và vẫn đang được thử thêm để cải thiện văn phong.

![Màn Tủ sách, mỗi cuốn truyện là một hòn núi](docs/images/shelf.jpg)

## App giải quyết chuyện gì

Khi nhờ AI viết truyện dài, tôi hay gặp ba lỗi:

- **Văn không giống người Việt viết.** Câu chữ khuôn sáo, ví von gượng, cuối chương hay tổng kết.
- **AI quên chuyện cũ.** Truyện càng dài, tình tiết và mốc thời gian càng dễ sai.
- **Nhân vật biết điều không thể biết.** AI biết bí mật của truyện nên để cả nhân vật chưa hay gì nói ra.

## Một chương được viết thế nào

```mermaid
flowchart TD
    A[Tác giả gõ định hướng] --> B[AI lập dàn ý]
    B --> C{Tác giả đọc và duyệt}
    C --> D[App tìm lại chuyện cũ có liên quan]
    D --> E[AI chuẩn bị cảnh]
    E --> F[AI viết chương]
    F --> G[Bộ luật máy soát văn]
    G --> H[AI sửa văn]
    H --> I[App so bản sửa với bản nháp]
    I --> J[AI ghi tóm tắt và cập nhật sổ truyện]
    J -.-> D
```

Nguyên tắc chính: **mã giữ sự thật, AI phán đoán và viết.** Việc nào đếm được, so được hay tra được thì mã làm.

- **Sổ truyện:** nhân vật, quan hệ, sự kiện, tuyến truyện, chi tiết cài cắm và bảng ai biết gì đều nằm trong SQLite. App tìm lại chuyện cũ bằng truy vấn có cấu trúc kết hợp tìm toàn văn (FTS5).
- **Bộ luật máy:** 85 luật tìm câu khuôn sáo, chỗ lặp, câu dịch cứng và từ không hợp bối cảnh. Tác giả tắt được từng luật.
- **Chốt an toàn khi sửa văn:** bản sửa bị loại nếu ngắn quá mức hoặc làm mất đoạn, mất lời thoại. Khi đó chương giữ bản nháp.
- **Tác giả quyết định:** AI không viết chương khi dàn ý chưa được duyệt. Chương nào cũng sửa tay được.

## Vài màn của app

| Nhân vật: tâm trạng, mục tiêu sau từng chương | Biên niên: sự kiện theo ngày trong truyện |
| --- | --- |
| ![Màn Nhân vật](docs/images/characters.jpg) | ![Màn Biên niên](docs/images/story_events.jpg) |
| **Trang đọc, nền tối** | **Bộ luật máy** |
| ![Trang đọc chương truyện](docs/images/reader.jpg) | ![Màn Bộ luật máy](docs/images/style_rules.jpg) |

Nội dung trong ảnh là hai truyện mẫu đi kèm app.

## Công nghệ

| Phần | Dùng gì |
| --- | --- |
| Máy chủ | Python 3.12, FastAPI |
| Dữ liệu | SQLite, 55 bước nâng cấp cơ sở dữ liệu, tự sao lưu trước khi nâng cấp |
| Giao diện | HTML, CSS và JavaScript thuần, không cần bước đóng gói |
| AI | Nhà cung cấp nào có API kiểu OpenAI cũng nối được; tôi chủ yếu dùng Gemini |
| Kiểm thử | pytest, hơn 3.000 ca; phần giao diện chạy thêm bằng Node.js |

## Chạy thử

Cần Python 3.12. Trên Windows, tải dự án về rồi bấm đúp `run.bat`: file này tự cài thư viện, chạy app và mở trình duyệt.

Muốn tự gõ lệnh thì mở PowerShell trong thư mục của dự án:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m app
```

App chạy ở <http://127.0.0.1:8899>. Lần đầu mở, bạn đặt mật khẩu rồi làm theo trang Bắt đầu. Không có khóa API thì vẫn tạo sách và viết tay được, chỉ chưa dùng được phần AI.

Muốn có sẵn một truyện mẫu để xem, chạy thêm lệnh này:

```powershell
.venv\Scripts\python.exe -m experiments.seed_book experiments/seed/sample_story.json
```

Bản thảo và khóa API nằm trong thư mục `data/` trên máy bạn, và Git bỏ qua thư mục này. Khi dùng AI, phần truyện cần cho từng bước được gửi tới nhà cung cấp AI bạn chọn. App dành cho một người dùng trên máy mình, không nên mở ra Internet.

## Chạy bộ kiểm thử

Cần cài thêm Node.js.

```powershell
.venv\Scripts\python.exe -m pytest -q
```

Một số ca tự bỏ qua vì cần tài liệu thiết kế không có trong repo này.

## Cấu trúc thư mục

- `app/pipeline/`: các bước viết chương; lời dặn AI nằm ở `prompts/`
- `app/context_pack/`: chọn chuyện cũ để đưa cho AI
- `app/style_check/`, `app/repetition_check/`: bộ luật máy và phần soát lặp
- `app/world/`: nhân vật, sự kiện, cốt truyện
- `app/ai_gateway/`: gọi AI, thử lại khi lỗi, ghi nhật ký
- `app/storage/`: cơ sở dữ liệu và các bước nâng cấp
- `web/`: giao diện
- `tests/`: bộ kiểm thử

## Dự án được làm thế nào

Tôi là người mới học lập trình và làm dự án này cùng các công cụ AI viết mã. Tôi đặt bài toán, chọn tính năng, quyết định thiết kế, đọc văn AI viết ra và duyệt từng giai đoạn. Phần lớn mã do AI viết theo từng nhiệm vụ nhỏ có tiêu chí hoàn thành ghi sẵn. Mã viết xong được một phiên AI khác kiểm tra lại.

Ba điều tôi rút ra:

- Lời dặn càng dài, AI càng dễ bỏ sót. Vì vậy mỗi vai AI chỉ nhận phần nó cần.
- Việc nào máy kiểm tra được thì nên để máy kiểm tra, đừng nhờ AI tự chấm.
- Bộ kiểm thử đạt chưa đủ. Phải thử phá mã để xem kiểm thử có phát hiện không.

## Giấy phép

[GNU AGPL-3.0](LICENSE). Nguồn tham khảo và phông chữ ghi ở [NOTICE.md](NOTICE.md).
