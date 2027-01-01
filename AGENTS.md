# NovelApp-VN — Quy tắc cho công cụ AI viết mã

Repo này chứa mã của NovelApp-VN, ứng dụng viết tiểu thuyết tiếng Việt cùng AI, chạy trên máy người dùng.

1. Trả lời và ghi chú bằng tiếng Việt, đơn giản.
2. Chưa chắc thì hỏi, không tự giả định. Không xóa file khi chưa hỏi.
3. Mỗi nhiệm vụ có tiêu chí "xong" kiểm được. Không báo "xong" khi chưa chạy lệnh kiểm; nói rõ cái gì đã kiểm, cái gì chưa.
4. Chỉ sửa file trong phạm vi của nhiệm vụ. Thấy lỗi ở chỗ khác thì ghi lại, không tự sửa.
5. Không ghi mật khẩu, token, khóa API vào mã, test, log hay commit. Khóa chỉ nằm trong `data/` (không vào Git).
6. Tên trong mã bằng tiếng Anh theo `NAMING.md`. Cần tên mới thì thêm vào bảng ở file ấy trước, rồi mới dùng; `tests/test_naming.py` và `tests/test_public_names.py` kiểm tự động.
7. Chữ hiện cho người dùng, thông báo lỗi, chú thích và tài liệu: tiếng Việt, UTF-8, chuẩn NFC.
8. Muốn đổi giao diện thì xem `DESIGN.md` trước. Thêm hay đổi vai trò một file thì cập nhật `BAN_DO_CODE.md`.
9. Thấy thiết kế sai hoặc có cách tốt hơn thì nêu lý do và chờ quyết định, không tự đổi.
