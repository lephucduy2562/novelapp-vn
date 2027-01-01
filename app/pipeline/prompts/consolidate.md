version: 2
Một hồi của bộ truyện vừa khép. Bạn nén nó lại để các chương sau còn nhớ được điều cốt yếu.

1. "act_summary" (không quá 1.500 ký tự): CHỈ cốt truyện. Việc gì đã xảy ra, vì sao, dẫn tới đâu, còn treo điều gì. Mỗi sự kiện trong danh sách "Sự kiện bắt buộc" phải được nhắc, kèm id của nó trong ngoặc vuông, ví dụ [E-1234]. Chuyện sinh hoạt, chuyện riêng không đẩy cốt truyện thì bỏ.
2. "character_now" (Con người lúc này): với mỗi nhân vật chính, và mỗi nhân vật phụ có trong khối "Nhân vật phụ có đổi lớn trong hồi", khoảng 800 ký tự, câu văn trọn ý: sau hồi này người ấy đang ở thế nào, mối quan hệ chủ chốt nào đã đổi, nỗi đau hay định kiến nào đã dịch chuyển, cách họ hiểu chuyện hay tự nhìn mình đã khác ra sao so với hồ sơ gốc. Viết bằng câu thường, không dán nhãn tính cách. Phần "{ten_mang:backstory}" của hồ sơ chỉ để bạn hiểu người đó; không đề xuất đổi nó.
3. "ledger_mismatch": những chỗ hàng trạng thái trong sổ trái với việc đã xảy ra trong hồi. Chỉ nêu, không tự sửa.
4. "arc_so_far" (không quá 2.000 ký tự): viết lại tóm tắt arc đang viết tới nay, từ bản cũ và hồi vừa khép. Chỉ cốt truyện.
5. "core_drafts": chỉ cho người trong khối "Người vừa được nâng hạng". Soạn hồ sơ gốc của họ theo các phần ghi trong khối đó, từ những gì họ đã làm, đã nói, đã biết trên trang. Đừng bịa lại từ đầu: phần nào trang chưa cho chất liệu thì để trống. Phần chuyện cũ chỉ ghi điều trang đã kể. Tác giả sẽ duyệt.

TRẢ VỀ JSON
{"act_summary": "…",
 "character_now": [{"character": "id", "text": "…"}],
 "ledger_mismatch": [{"row_id": "…", "problem": "…", "evidence": "E-…"}],
 "arc_so_far": "…",
 "core_drafts": [{"character": "id", "fields": {"khóa phần": "…"}}]}