# Bộ tình huống dev GD1 và lời dặn v0 (GD1-NV02, đóng băng — Q58)

Soạn bởi phiên Opus tổng thể, 04/11/2026, **trước** khi có luật kiểm văn; người soạn không mở ngữ liệu V6.3 và không đọc luật. Không sửa các file trong thư mục này; sửa thì ghi lý do vào `TIEN_DO.md` và băm lại trước khi đo.

- `dev/*.toml`: 6 tình huống. Khóa theo `06_QUY_UOC_DAT_TEN.md` §3.2. `characters.id` là mã chuỗi trong file, dùng cho `speaker_character_id`, `listener_character_id`, `pov_character_id`.
- `prompts_v0/*.md`: lời dặn cho `one_pass` (cách A), `outline`, `draft`, `critic`, `refine`.

## Cách ghép đầu vào (cho `make_inputs` / `next_step` ở GD1-NV04)

| Chỗ thay | Lấy từ |
| --- | --- |
| `{narrative_pov}` | `first_person` → "ngôi thứ nhất, người kể là nhân vật điểm nhìn" · `third_limited` → "ngôi thứ ba, bám theo nhân vật điểm nhìn: chỉ kể điều người đó thấy, nghe, nghĩ" · `third_omniscient` → "ngôi thứ ba toàn tri" |
| `{regional_voice}` | GD1 luôn là "tiếng Việt chuẩn miền Bắc" (`standard`, Q40). Giọng vùng riêng của nhân vật nằm trong `{context_pack}` |
| `{target_words}` | `target_words` |
| `{context_pack}` | mọi thứ trong file tình huống **trừ** `scenario_id` và `traps`: `genre`, `setting_profile` (tên nhân vật điểm nhìn thay cho mã), `fixed_facts`, `characters`, `address_terms` (ghi tên người nói → người nghe, xưng, gọi, hoàn cảnh). Viết thành chữ tiếng Việt dễ đọc; mọi tình huống và mọi cách dùng **cùng một khuôn** |
| `{direction}` | `direction` |
| `{outline}` | câu trả lời của bước `outline` |
| `{content}` | chương của bước trước (`draft` cho `critic` và `refine`) |
| `{findings}` | cho `critic`: phát hiện của `app.style_check`; cho `refine`: phát hiện của `app.style_check` + danh sách của `critic`. Mức ghi bằng chữ "chặn" (`block`) / "quan sát" (`observe`) |

**`traps` không bao giờ đưa vào đầu vào model**, chỉ để người kiểm đọc khi chấm. Lời dặn `draft` không có danh sách từ láy/thành ngữ (Q53).
