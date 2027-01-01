# Thiết kế giao diện "Non nước"

> **Khi đọc file này:** mã kiểu `Q97`, `GĐ7 7.6`, `GD5-NV08` là số quyết định, giai đoạn và nhiệm vụ trong sổ làm việc riêng của dự án. Một số dòng trỏ tới tài liệu làm việc không có trong repo này. "Phiên" là một phiên làm việc với công cụ AI.

Trang mẫu để dựng giao diện cũng là tài liệu làm việc riêng. Khi file này khác với app thì màn có những ô, nút, trạng thái nào là theo app.

Muốn đổi kiểu thì sửa file này trước, rồi mới sửa mã.

## 1. Tinh thần

**Một bức tranh, hai thế giới.** Mặt nước chia đôi màn hình: trên một buổi, dưới buổi kia. Giấy dó là ban ngày, trên có mặt trời, dưới nước là mặt trăng. Sơn mài là chính cảnh ấy về đêm, trên có mặt trăng, dưới nước là mặt trời. Hai vật cùng cỡ, thẳng hàng, cách mép nước bằng nhau.

| | **Giấy dó** (`light`) | **Sơn mài** (`dark`) |
| --- | --- | --- |
| Trên mặt nước | thủy mặc: mực nho trên giấy dó, sương sớm | nền then, núi vẽ bằng nét vàng, trăng vỏ trứng |
| Dưới mặt nước | cảnh đêm sơn mài | cảnh ngày thủy mặc |
| Tờ giấy chứa chữ | giấy ngà, mép xé tự nhiên | tấm then, mép có một đường vàng mảnh |

**Năm nguyên tắc:**

1. **Vùng đọc và viết phải yên.** Chữ truyện nằm trên giấy trơn, không họa tiết, không chuyển động.
2. **Cả app dùng chung một bức tranh.** Sang màn khác là máy quay đi tới chỗ khác trong tranh, không phải đổi ảnh nền.
3. **Chuyển cảnh được lộng lẫy, cảnh đứng yên thì tiết chế.** Càng nhiều chữ thì tranh càng nhỏ (§2.5).
4. **Mỗi hình có đúng một nghĩa** (§5). Muốn thêm hình thì phải có nghĩa mới, không thêm chỉ cho đẹp.
5. **Đọc được với mọi người:** tương phản chữ từ 4,5:1; không báo tin chỉ bằng màu hay chỉ bằng hình, luôn kèm chữ; hiệu ứng tắt được.

## 2. Bố cục

### 2.1. Khung chung

Một `canvas` duy nhất nằm dưới cùng, phủ cả cửa sổ, `aria-hidden`. Mọi màn đặt chữ và nút lên trên nó. Mọi màn đọc theo một thứ tự cố định:

1. **Trên trời:** đường dẫn, tên màn, thẻ giai đoạn, nút phụ của màn.
2. **Trên mặt nước:** dòng Việc tiếp theo với nút chính duy nhất. Ở Tổng quan, dòng này là một dải giấy vắt ngang mép nước.
3. **Tờ giấy:** vùng chính, từ mép nước xuống. Ở Tổng quan, một phần nội dung đặt thẳng dưới nước.

Mỗi màn trả lời đủ sáu câu (D632): đang xem gì, đang ở giai đoạn nào, việc chính, nên làm gì tiếp, máy đang làm gì và đã lưu chưa, thông tin phụ nằm đâu.

**Bốn luật bố cục chung (M2b):**

1. **Một danh sách, mỗi mục một dòng.** Bấm dòng nào thì mở ngay tại dòng ấy, mỗi lúc mở một dòng. Nút sửa, bỏ nằm trong dòng đang mở.
2. **Việc cần để ý đứng đầu.** Mục đã xong và thùng rác gập chung một nhóm ở cuối.
3. **Việc nào gọi AI thì nằm trong nút "Nhờ AI"** của màn, mỗi mục kèm một câu nói AI sẽ làm gì.
4. **Đang sửa dở mà đi chỗ khác thì hỏi trước:** ở lại sửa, hoặc bỏ và đi tiếp.

### 2.2. Thanh bên

- **Ở trong một cuốn sách:** rộng 212 px, có tên mục, chia ba nhóm. Nhóm đầu: Tổng quan, Viết, Kiểm tra. Nhóm "Sổ truyện": Nhân vật, Thế giới, Cốt truyện, Biên niên. Dưới cùng: Lần gọi AI, Thiết lập, Cài đặt, nút đổi nền. Trên cùng là Tủ sách để quay về và tên sách đang mở.
- **Chỉ còn biểu tượng, rộng 64 px:** ở Tủ sách và các màn ngoài sách, trang viết, trang đọc, và mọi màn khi cửa sổ hẹp hơn 1180 px. Rê chuột hoặc chọn bằng phím thì hiện tên mục.
- Nút Thu gọn, Mở rộng (`nav_collapse`, `nav_expand`) có ở trong sách. App nhớ riêng cho trang viết (`novelapp_rail_writing`) và cho các màn khác (`novelapp_rail`).
- **Mỗi việc chỉ đếm một lần.** Số việc chờ nằm ở Kiểm tra. Nhân vật có đề xuất chờ xem thì chỉ có một chấm, lời là `nav_char_dot`. Tổng ở thanh trên của màn hẹp cũng tính theo cách này.
- Mục đang mở có vạch ở mép trái; số việc chờ là ô son nhỏ, có chữ ẩn cho máy đọc màn hình. Ở Tủ sách thanh trong suốt trên tranh, các màn khác có nền giấy.
- Nút đổi nền nhãn `nav_theme_day`, `nav_theme_night`, đặt `novelapp_theme` thành `light` hoặc `dark`; muốn về "Theo máy" thì vào Cài đặt.
- Ngoài sách có Tủ sách, Công cụ, Thiết lập chung, Cài đặt và nút quay lại sách đang mở. Ẩn thanh ở màn đăng nhập và cảnh AI viết.

### 2.3. Từng loại màn

| Loại màn | Bố cục | Màn dùng |
| --- | --- | --- |
| **Một cột** | thanh bên · vùng màn | Tổng quan sách, Tủ sách, Cả dàn, Bối cảnh, Lịch sử sửa, bốn phần Cốt truyện, Thùng rác, Lần gọi AI, Thiết lập, Cài đặt, Công cụ |
| **Danh sách và chi tiết** | thanh bên · danh sách · chi tiết | Từng người, Sổ thiết lập, Kiểm tra (cột chương) |
| **Một cột và cột bên** | vùng chính · cột phụ bên phải | Biên niên, Duyệt dàn ý |
| **Trang viết** | tờ giấy ở giữa; mục lục và cột bên đóng sẵn, bấm mới mở | Trình sửa chương |
| **Trang đọc** | tờ giấy ở giữa, rộng đổi được ở nút Aa; mục lục là ngăn bên trái | Trang đọc |
| **Các bước** | khúc sông các bến ở đầu trang · phần đang làm · thanh đáy có nút lùi và nút đi tiếp | Sách mới (bốn bến), Thiết lập sách (sáu bến); Bắt đầu có ba bước, không có khúc sông |
| **Không thanh bên** | một khung giữa màn | Đăng nhập, cảnh AI viết |

### 2.4. Màn hẹp (chỉ cần dùng được, Q15)

- **760–1179 px:** thanh bên luôn thu gọn 64 px, không có nút Mở rộng. Dưới 1100 px: danh sách bên trái (danh sách nhân vật, cây mục, cột chương) và cột phải thành ngăn kéo, mở bằng nút trên thanh công cụ ("Danh sách", "Mục lục", "Lượt viết"). Thẻ phụ bên phải lên đầu vùng chính. Ô lượt viết thu thành một nút nhỏ có trạng thái trên thanh công cụ trang viết.
- **Dưới 760 px:** thanh bên ẩn sau nút trình đơn ở thanh trên cùng; một cột; bảng hai cột thành một cột; so hai bản xếp "Trước" rồi "Sau" ngay dưới từng đoạn. Đầu màn có lời nhắc tắt được "App làm cho màn máy tính". Vỏ điện thoại riêng để v2.0 (D555).
- Mọi bề rộng: không cuộn ngang cả trang; bảng rộng thì cuộn ngang trong khung của nó, cột đầu đứng yên.

### 2.5. Bốn mức tranh

| Mức | Phần tranh | Màn |
| --- | --- | --- |
| **Cả màn hình** | toàn bộ | mở app, Đăng nhập, Bắt đầu, Tủ sách, cảnh AI viết, các mốc |
| **Nửa màn hình** | 56% bề cao; cuộn xuống là đi xuống nước, tranh cuộn cùng tốc độ với trang | Tổng quan sách |
| **Đầu trang** | nửa bề cao, tối đa 470 px; tờ giấy che hết khi cuộn | Trang viết |
| **Dải mỏng** | 200 px: trời 130 px chứa tên màn, nước 70 px chứa việc tiếp theo | mọi màn còn lại |

- **"Mọi màn còn lại"** gồm cả Thiết lập sách. Ở Trang đọc, dải mỏng cuộn đi cùng trang rồi không hiện lại trong lúc đọc.
- **Trong tờ giấy của màn dày chữ** chỉ dùng dòng sông, hoa đăng, chân dung núi, khuyên son, trăng cạnh ngày. Không đóng khung từng mục, chỉ dùng đường kẻ mảnh.
- **Màn không còn việc nào** thì mặt trời chạm bóng của nó.

### 2.6. Trang viết, trang đọc và tên chương (Q246, Q268)

- Tên chương hiện một lần, trên tranh, là ô sửa được ngay tại chỗ. Lưu bằng `PATCH /api/chapters/{chapter_id}`, tách khỏi lưu chữ chương: không tạo phiên bản, không làm chương thành "cần lưu lại biên niên". Để trống thì giữ tên cũ và báo `ch_title_kept`.
- Khi cuộn qua phần tranh, và suốt lúc viết tập trung, thanh công cụ hiện `ed_chapter_head`.
- Thanh công cụ có nút **Lưu** cạnh dấu "đã lưu". Hộp "Đổi tên chương" ở trang sách vẫn giữ.
- **Một thanh, một hàng:** mục lục, công tắc Viết và Đọc, dấu "đã lưu", nút Lưu, nút Nhờ AI, nút cột bên, menu "…" cho việc phụ.
- **Công tắc Viết và Đọc** giữ đoạn đang xem khi đổi qua lại.
- **Mỗi lúc chỉ một khung báo** ở đầu tờ giấy, việc gấp nhất hiện trước.
- **Cột bên mỗi lúc nói một chuyện:** lượt viết, chương này, chỗ máy thấy, đoạn vừa sửa văn, hoặc đoạn đang chọn. Độ rộng kéo được và app nhớ.
- **Trang đọc:** cỡ chữ, dòng, bề rộng, cách trình bày, màu lời thoại, tên bên lề gom vào nút "Aa Chữ đọc".

### 2.7. Cảnh AI viết (Q246)

- Cả màn hình, thay ngăn kéo "Chữ đang hiện". Chỉ mở khi tác giả bấm; rời cảnh không làm dừng lượt viết.
- Có bốn chặng, số chữ, công tắc tự cuộn, nút Dừng, chữ đang nhận, nút quay về đúng nơi đã mở (giữ cả chỗ đang cuộn). Tải lại trang thì nối lại, thuyền đứng đúng chỗ chứ không đi lại từ đầu.
- Thuyền đi theo số chữ; mỗi cảnh xong thả một hoa đăng; **cả lượt viết xong** (sau bước Ghi vào sổ truyện) thì mặt trời chạm nước.
- **Dừng ở bước nào thì nói đúng bước ấy.** Đang nhận chữ mà dừng thì chữ trên màn chưa vào chương. Dừng ở các bước sau thì chữ đã vào chương rồi, không được nói là chưa.

## 3. Màu

Biến nằm trong `web/css/tokens.css`. Đổi nền bằng thuộc tính `data-theme` ở thẻ `<html>`.

### 3.1. Bảng biến

**Mã màn không được viết mã màu trực tiếp**, chỉ dùng biến. Tên biến cũ giữ nguyên và nhận giá trị mới; chữ đặt ngoài tờ giấy dùng ba nhóm biến mới.

| Biến trong app | Biến ở trang mẫu | Giấy dó | Sơn mài | Dùng cho |
| --- | --- | --- | --- | --- |
| `--paper` | `--nen` | `#e6e5dd` | `#0c0807` | nền sau tranh |
| `--card` | `--to` | `#ece9df` | `#1a110d` | tờ giấy, vùng chữ truyện |
| `--paper-2`, `--raised` | `--to-2` | `#e2dfd3` | `#261812` | cột phụ, lớp nổi, nền khi rê |
| `--ink` / `--ink-2` | `--to-chu` / `--to-phu` | `#171d1c` / `#4c5653` | `#f3e4c6` / `#c9b18a` | chữ trên giấy |
| `--line` / `--line-2` | `--to-vien` / `--to-ke` | `rgba(23,29,28,.38)` / `.16` | `rgba(224,178,96,.50)` / `.20` | viền / vạch chia |
| `--accent-text` | `--to-nhan` | `#a8281c` | `#eebf6a` | chữ nhấn, liên kết, viền tiêu điểm |
| `--accent` / `--accent-hover` / `--on-accent` | `--son` / `--son-dam` | `#a8281c` / `#8d1f15` / `#fff4de` | như bên | nút chính, số việc chờ, dấu Nv |
| `--sky-ink` / `--sky-ink-2` | `--troi-chu` / `--troi-phu` | `#141b1b` / `#2d3734` | `#f7e8c8` / `#d8bf94` | chữ trên trời |
| `--water-ink` / `--water-ink-2` | `--nuoc-chu` / `--nuoc-phu` | `#f6ead0` / `#d9c39a` | `#f4f0de` / `#cdd8cc` | chữ dưới nước |
| `--water-line` / `--water-fill` | `--nuoc-vien` / `--nuoc-nen` | `rgba(224,178,96,.55)` / `rgba(20,11,8,.55)` | `rgba(236,226,196,.46)` / `rgba(10,22,22,.50)` | viền, nền nút dưới nước |
| `--water-shade` | `--nuoc-bong` | `rgba(10,5,4,.76)` | `rgba(8,20,20,.42)` | lớp tối mờ sau chữ dưới nước |
| `--water-warn` | `--nuoc-bao` | `#ffb48e` | `#ffb9a0` | chữ báo lỗi dưới nước |

- Chữ theo chỗ nó nằm: trên trời, dưới nước, trên giấy. Đăng nhập có hai biến riêng cho hai nửa cửa, để trong CSS của màn đó.
- Lớp `--water-shade` cần `isolation:isolate` ở khối chứa nó, nếu không sẽ chìm sau tranh.
- Son `#a8281c` trên nền then chỉ đạt 2,6:1, nên ở Sơn mài son chỉ làm nền nút hay hình, **không làm màu chữ**.
- Tranh không lưu màu mà lưu chất liệu (mảng loang, nét, son hoặc đèn), nên vẽ một lần dùng cho cả hai nền.
- Tám màu `--cover-n` hết chỗ dùng khi mỗi cuốn là một hòn núi; bỏ ở 8c.13.

**Biến của bản GĐ8b giữ nguyên giá trị** (đã đo lại trên nền mới ở 8c.2; bảy màu ở §3.3 đã chỉnh):

| Biến | Giấy dó | Sơn mài | Dùng cho |
| --- | --- | --- | --- |
| `--ink-3` | `#6c6156` (đã chỉnh, §3.3) | `#948979` | chữ nhạt |
| `--seal` / `--on-seal` | `#b13925` (đã chỉnh, §3.3) / `#fdf6ea` | `#d8674f` / `#1c0d09` | dấu nhấn nhỏ |
| `--pearl` | không có | `#7cc4b4` | mức "Gợi ý", viền khối chữ trong truyện |
| `--danger` / `--danger-soft` | `#a1262a` / `rgba(161,38,42,.10)` | `#e58b7c` / `rgba(229,139,124,.14)` | xóa, lỗi |
| `--ok` / `--ok-soft` | `#3a6645` / `rgba(58,102,69,.12)` | `#8fbf95` / `rgba(143,191,149,.14)` | thành công |
| `--mark-block` / `--mark-observe` | `#a1262a` / `#855a00` (đã chỉnh, §3.3) | `#e58b7c` / `#e0b04a` | "Ưu tiên sửa" / "Nên xem" |
| `--scrim` | `rgba(33,29,26,.42)` | `rgba(0,0,0,.6)` | màn che sau hộp thoại, ngăn kéo |
| `--sp-c1` … `--sp-c8`, `--sp-bg1` … `--sp-bg8` | §7 | §7 | màu lời thoại |

`--accent-soft` và `--mark-suggest` là nền nhạt của màu nhấn, 8c.2 tính lại từ `--accent-text` mới. `--rail` và các biến chữ của nó theo `--paper-2`, `--ink`, `--ink-2`. Biến không theo nền (khoảng cách, cỡ chữ) giữ như trong `tokens.css`; độ bo theo trang mẫu.

### 3.2. Nút son

Mỗi màn đúng một nút son, là nút chính. Các nút khác viền mảnh hoặc không viền. Góc nút 2 px ở cả hai nền.

### 3.3. Các màu cũ phải đo và chỉnh lại

Tương phản đã được tính lại cho các màu GĐ8b trên hai nền giấy mới (22/12, công thức WCAG). Ở Sơn mài mọi màu đều đạt. **Ở Giấy dó có bảy màu không đạt 4,5:1;** 8c.2 đã chỉnh đậm hơn (24/12), giữ nguyên sắc, rồi đo lại:

| Màu | Cũ | Mới | trên `--card` | trên `--paper` | trên `--paper-2` |
| --- | --- | --- | --- | --- | --- |
| `--ink-3` | `#6f6458` | `#6c6156` | 4,97 | 4,77 | 4,52 |
| `--seal` | `#b23a26` | `#b13925` | 4,97 | 4,77 | 4,52 |
| `--mark-observe` | `#8a5f06` | `#855a00` | 5,00 | 4,80 | 4,55 |
| `--sp-c2` | `#856c02` | `#776000` | 5,00 | 4,81 | 4,55 |
| `--sp-c3` | `#017c17` | `#007314` | 4,99 | 4,80 | 4,54 |
| `--sp-c5` | `#bb0bbf` | `#af00b3` | 4,98 | 4,78 | 4,53 |
| `--sp-c7` | `#a44c06` | `#a14900` | 4,98 | 4,79 | 4,54 |

Chỉnh màu lời thoại thì giữ sắc và giữ tám màu phân biệt được với nhau; đo cả trên nền `--sp-bg`. Chữ trên nút son đạt 6,4:1, lúc rê chuột 8,2:1.

### 3.4. Cài đặt phông và hiệu ứng

- Cài đặt, mục **Giao diện**: ba lựa chọn **Theo máy** (mặc định) · **Giấy dó** · **Sơn mài**. Bên cạnh "Theo máy" ghi phông đang áp ("hiện là Giấy dó"). Bấm là đổi ngay.
- Nhớ bằng `localStorage` `novelapp_theme` = `system` | `light` | `dark`. Giá trị cũ: `sage` → `light`, `indigo` → `dark` (Q84 hết hiệu lực: bỏ hai bộ Trà xanh, Mực lam).
- Một đoạn mã rất ngắn đặt **trong `<head>`, trước các file CSS, không `defer`** đọc giá trị này và gán `data-theme` (với `system` thì theo `prefers-color-scheme`), để trang không nháy sai phông khi mở. Khi đang "Theo máy", nghe thay đổi của hệ điều hành để đổi theo.
- Mỗi khối biến đặt `color-scheme: light` hoặc `dark` để thanh cuộn và ô chọn của trình duyệt đổi theo.
- Công tắc **Hiệu ứng chuyển động** (mặc định bật), nhớ bằng `novelapp_motion` = `on` | `off`, gán `data-motion` ở `<html>`. Xem §6.
- Nút đổi nền còn có ở cuối thanh bên (§2.2).

## 4. Chữ

- Tên sách, tên chương, tên khối, con số lớn dùng **Literata**; còn lại dùng **Be Vietnam Pro**. Không thêm phông chữ.
- Tên sách ở Tổng quan và tên chương ở trang viết: `clamp(34px, 4vw, 62px)`. Tên màn ở dải mỏng: `clamp(27px, 2.7vw, 38px)`.
- **Bỏ nhãn viết hoa toàn bộ, giãn chữ** của bản GĐ8b; tên khối viết thường bằng Literata.
- Văn truyện giữ cỡ, dòng và ô chỉnh chữ như bản GĐ8b.
- Phông đi kèm trong `web/fonts/`, không tải từ mạng. Số trong danh sách dùng `font-variant-numeric: tabular-nums`.

## 5. Mỗi hình một nghĩa

| Hình | Nghĩa |
| --- | --- |
| Hòn núi | Một cuốn sách. Mỗi ngọn là một hồi, cao theo số chương |
| Chân dung một ngọn núi | Hồi ấy: ở đầu mỗi hồi trong Mục lục và Biên niên |
| Nét phác | Phần chưa có: chương chưa viết, màn trống, mục thiết lập còn thiếu, sách đang thiết lập |
| Mực lên dần | Phần chưa có đang thành có: khép hồi, tạo sách, từng phần của Thiết lập sách, con thuyền ở trang Sẵn sàng |
| Dòng sông | Thứ tự trước sau: chương, ngày truyện, bước của lượt viết, các phần khi tạo sách. Mỗi bến là một mục |
| Thuyền | Chỗ đang đứng: chương đang mở, bước AI đang làm, việc máy đang chạy |
| Hoa đăng | Việc đang chờ bạn. Ở cảnh AI viết, mỗi cảnh xong thả một hoa đăng vì chữ ấy chờ bạn đọc |
| Mặt trời xuống dần | Đi dần hết một chặng: các chương trong hồi, các cảnh trong chương |
| Mặt trời chạm bóng của nó | Xong chặng, chữ đã lưu đủ, hoặc màn không còn việc |
| Vòng tròn nửa mặt trời, nửa mặt trăng | Cánh cửa vào app. Hai nửa lệch nhau là mật khẩu sai hoặc hai ô chưa khớp |
| Giọt mực rơi gặp bóng của nó | App đang mở, hoặc đang chờ máy chủ |
| Sương dày, nước lặng | Việc đang chạy bị đứt giữa chừng |
| Khuyên son | Chữ máy thấy nên xem, như thầy đồ khoanh bài |
| Trăng cạnh ngày truyện | Trăng thật của đêm ấy, tính từ ngày dương lịch; sách không dùng lịch dương thì không vẽ |
| Cò trên trời, cá chép dưới nước | Nửa tranh ấy đang là ngày |
| Đom đóm, mái đình lên đèn | Nửa tranh ấy đang là đêm |
| Vành trống đồng | Một mốc vừa xong, đang mở sách, đang mở app. Chỉ hiện trong chuyển cảnh |

- **Ngày và đêm (Q247):** đổi nền thì cò, cá, đom đóm, đèn đổi theo đường ngày đêm quét tới đâu. Đom đóm vàng lục, chớp chậm; hoa đăng cam, hình bông sen, không thả cho đẹp vì hoa đăng nghĩa là việc chờ bạn. Trang viết và màn dày chữ không có con gì bay, chỉ có đình lên đèn.
- **Mọi hình tự vẽ bằng mã** (GLSL, canvas), không file ảnh, không lấy từ bản gốc. Biểu tượng nét mảnh trong `index.html` giữ nguyên.
- **Bỏ họa tiết của bản GĐ8b:** hoa chanh, kẻ đôi, khung nhãn, chỉ khâu gáy, triện "ĐÃ LƯU", vàng quỳ, khảm trai, bụi vàng.

## 6. Hiệu ứng

- **Mọi cảnh lớn đi qua một hàm chạy cảnh duy nhất** (`chay()` ở trang mẫu), nên tắt hiệu ứng, bỏ qua và ẩn cửa sổ xử lý ở một chỗ. Bấm chuột hay gõ phím là tới thẳng đích. Không dùng hoạt ảnh CSS cho cảnh lớn.
- **Thời lượng:** đổi màn 0,85–1,3 giây; đăng nhập xong vào app 1,9 giây; đổi nền 1,9 giây; mở sách 3,3 giây; mở app 3,5 giây; tạo sách 4,6 giây; khép hồi 7 giây.
- **Đổi màn thì chữ tới trước, cảnh theo sau:** màn mới bấm được ngay, không đợi máy quay dừng.
- **Tắt hiệu ứng hoặc Windows giảm chuyển động:** nhảy thẳng tới trạng thái cuối, vẫn đủ hình và đủ nghĩa.
- **Nghỉ khi không ai nhìn:** vào trang viết khoảng 6 giây, vào màn dày chữ khoảng 4 giây thì nước lặng và ngừng vẽ hẳn; cửa sổ ẩn thì dừng; phần tranh bị giấy che thì không vẽ. Rê chuột lên tranh thì nước chảy lại, trừ khi con trỏ đang ở trong chữ truyện.
- **Các mốc không đè lên trang viết.** Tác giả đang ở màn khác thì chỉ có lời báo nhỏ.
- **Cảnh khép hồi** phát một lần khi mở Tổng quan sau khi hồi vừa đóng.

**Dấu "đã lưu"** thay triện và thẻ sơn:

- Mặt trời là bản đang sửa, bóng dưới nước là bản đã lưu. Lưu xong thì bóng đầy và chạm mặt trời.
- Ở trang viết, tên chương và chữ chương lưu riêng nhưng chung một dấu. Dấu báo cái còn dở hơn, theo thứ tự: chưa lưu được, chưa lưu, đang lưu, đã lưu. Rê chuột vào thì thấy từng cái (`save_both`).
- Không lưu được thì chữ nói rõ cái nào hỏng (`save_failed`), nút Lưu thành "Lưu lại". Luôn có chữ đi kèm hình.

Sau khi đổi màn, đưa tiêu điểm bàn phím tới vùng nội dung của màn mới. Hộp thoại, ngăn kéo, ô nổi hiện mờ dần 150 ms.

## 7. Màu lời thoại theo nhân vật (thiết kế hiển thị; dữ liệu làm ở GĐ6)

**Ý của Chủ dự án:** mỗi nhân vật chính một màu, lời thoại của người đó mang màu ấy, để nhìn là biết ai nói. **Đã chốt:** màu là lớp hỗ trợ khi đọc; văn bản vẫn giữ lời dẫn ở mức cần thiết; bản lưu và file xuất không có ký hiệu màu.

**Hiển thị ở trang đọc:**

- Chỉ phần **trong ngoặc kép** của lời thoại đổi màu; ở Giấy dó phần đó có thêm **lớp nền rất nhạt** cùng họ màu (`--sp-bg…`, Q163); lời dẫn sau ngoặc giữ `--ink`, không nền. Suy nghĩ, tiếng động, chữ trong truyện, thông báo hệ thống không tô màu.
- Trên tờ giấy có hàng **"Ai đang nói"**: mỗi nhân vật có màu trong chương là một ô nhỏ (chấm màu + tên). Bấm một ô: lời của người đó giữ màu, lời người khác nhạt về `--ink-3` và mất lớp nền; bấm lại thì trở về.
- Công tắc **Màu lời thoại** (mặc định bật; tắt thì mọi lời thoại về `--ink`, không nền) và công tắc **Tên bên lề** (mặc định tắt; bật thì tên người nói hiện nhỏ ở lề trái mỗi đoạn có thoại). "Tên bên lề" là lối đọc không cần phân biệt màu; ở chế độ tương phản cao của Windows thì luôn bật.
- **Bấm vào một câu thoại** (hoặc Enter khi tiêu điểm ở câu đó): mở ô nổi "Ai nói câu này? Máy đoán, bạn sửa được." với danh sách nhân vật; chọn là đổi ngay và được nhớ là do tác giả sửa.
- Câu thoại chưa rõ người nói, hoặc của nhân vật không có màu: màu `--ink` như lời kể.
- Kiểu trình bày "Chữ trơn" của trang đọc tắt luôn màu lời thoại (cả chữ màu lẫn lớp nền).

**Tám màu sẵn — bản 18/11 (Q163; thay bảng Son, Gạch, Hoàng thổ… khó phân biệt).** Mỗi ô hai phông cùng họ màu; Giấy dó có thêm nền nhạt. Tương phản đo theo WCAG; khoảng cách màu OKLab nhỏ nhất (tính cả `--ink`): cụm chính Giấy dó 0,115, Sơn mài 0,152; cả 8 ô 0,093 / 0,152 (bảng cũ 0,06 / 0,05).

| Ô | Cụm | Giấy dó: tên | chữ `--sp-cN` | nền nhạt `--sp-bgN` | tương phản chữ/nền nhạt · chữ/`--card` | Sơn mài: tên | chữ `--sp-cN` | tương phản chữ/`--card` |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | chính | Đỏ | `#ba022f` | `#fedfdf` | 5,37 / 5,51 | Hồng | `#fe1f9d` | 5,22 |
| 2 | chính | Vàng | `#776000` | `#fdf2cc` | 5,42 / 5,00 | Vàng chanh | `#fff12f` | 15,82 |
| 3 | chính | Xanh lá | `#007314` | `#e2ffe0` | 5,66 / 4,99 | Xanh lá | `#10d231` | 9,10 |
| 4 | chính | Xanh dương | `#0554a3` | `#dfedff` | 6,31 / 6,17 | Xanh trời | `#16cafd` | 9,65 |
| 5 | chính | Tím hồng | `#af00b3` | `#fff0fe` | 5,51 / 4,98 | Tím nhạt | `#da9efe` | 9,12 |
| 6 | chính | Nâu cà phê | `#5b422a` | `#f1e6dc` | 7,57 / 7,66 | Vàng đất | `#a79209` | 5,98 |
| 7 | thêm | Cam | `#a14900` | `#ffebd5` | 5,22 / 4,98 | Đỏ cam | `#fd816e` | 7,56 |
| 8 | thêm | Xanh ngọc | `#005f5f` | `#c7f8f7` | 6,49 / 6,17 | Xanh ngọc đậm | `#0a9a96` | 5,38 |

- **Tám ô không tính từ công thức:** mã giữ bảng mã hex trên (từng ô, từng phông, kể cả nền nhạt). Tên ô hiện theo phông đang dùng.

- **Tác giả chỉ chọn một ô** (hoặc một sắc tùy ý); app có sẵn bản cho từng phông, nên "mỗi nhân vật hai màu" không bắt tác giả chọn hai lần.
- Sắc tùy ý: chữ tính trong hệ màu OKLCH với độ sáng 0,47 (Giấy dó) hoặc 0,80 (Sơn mài), độ đậm bắt đầu 0,13 hoặc 0,10, giảm từng 0,005 tới khi màu nằm trong gam sRGB; **nền nhạt Giấy dó** độ sáng 0,955, độ đậm bắt đầu 0,03, giảm từng 0,002 tới khi vào gam (Q163; 360 sắc đều cho tương phản chữ/nền nhạt ≥ 5,65). Đổi ra mã hex rồi mới dùng (không để trình duyệt tự ép gam). Sau đó đo tương phản; dưới 4,5 thì không cho chọn.
- Chỉnh tay màu chữ từng phông: cho phép, tương phản ≥ 4,5 — Giấy dó đo với **cả** nền nhạt của ô (hoặc của sắc tùy ý) **và** `--card`; Sơn mài đo với `--card` (Q163). Nền nhạt không chỉnh tay.
- **Tối đa 8 nhân vật có màu trong một sách**; **mọi hạng đều chọn được màu** (Q163). Đặt hạng Chính thì ô chọn màu chỉ **gợi ý** ô trống đầu tiên — cụm chính 1–6 trước, hết mới tới 7–8 — chưa lưu tới khi bấm Lưu. Hai nhân vật có màu trong cùng sách không dùng chung ô. Nhân vật vào thùng rác trả ô ngay; lấy lại mà ô đã có người dùng hoặc sách đủ 8 thì về không màu.
- Ô chọn màu nằm ở thẻ nhân vật (GĐ6): **cụm chính** sáu ô (1–6) một hàng, **cụm thêm** hai ô (7–8) tách riêng bên dưới; ô vuông (Giấy dó) hoặc tròn (Sơn mài) + "Không màu" + sắc tùy ý.

**Dữ liệu:** bảng `dialogue_speaker(chapter_version_id, dialogue_index, character_id, source)` do vai `summarize` điền, `source` = máy đoán hoặc tác giả sửa; trên `character` thêm ô màu (1–8 hoặc sắc tùy ý) và hai mã màu chỉnh tay có thể để trống. Hàm tách bảy phần văn bản (nhiệm vụ 4.7) cần **đánh số từng câu thoại theo thứ tự trong chương** để về sau gắn người nói mà không sửa văn bản.

**GĐ8c:** 8c.2 đã chỉnh ô 2, 3, 5, 7 ở Giấy dó theo §3.3; mọi số trong bảng đo trên nền mới. Công tắc của trang đọc nằm trong nút Aa (§2.6).

## 8. Trang đọc: bảy phần văn bản

Quy tắc tách phần và việc không hiện dấu quy ước giữ nguyên (Q89–Q92): vẽ bằng `textContent`, không `innerHTML`; sao chép ra chữ sạch; ô soạn vẫn là chữ trơn có dấu.

Bảng dưới giữ nghĩa và cách trình bày từng phần. **Hình trang trí theo trang mẫu GĐ8c** (`man=doc`): hoa chanh, khung nhãn, khảm trai, kẻ đôi ghi trong bảng là của bản GĐ8b, không dùng nữa (§5).

| Phần | Cả hai phông | Giấy dó | Sơn mài |
| --- | --- | --- | --- |
| Lời kể | Literata 18 px, dòng 1,8, `--ink` | | |
| Lời thoại | như lời kể, giữ ngoặc kép; phần trong ngoặc mang màu người nói (§7) | | |
| Suy nghĩ trực tiếp | bỏ `*`; nghiêng, `--ink-2`, cả khi giữa dòng | | |
| Nhấn mạnh | bỏ `**`; đậm 650 | | |
| Tiếng động | đoạn thường, căn trái, đậm 650 | | |
| Chữ trong truyện | bỏ `> `; Be Vietnam Pro 15 px, dòng 1,7, giữ xuống dòng | **mẩu giấy**: nền `--paper-2` có hạt giấy, viền `--line`, bóng cứng lệch 2–3 px, nghiêng −0,35° | **khay sơn lõm**: nền tối hơn thẻ, bóng trong, viền trái 2 px `--pearl`, bo 10 px |
| Thông báo hệ thống | bỏ `[ ]`; Be Vietnam Pro 14 px; nhãn nhỏ "Hệ thống" ở đầu | **khung nhãn** viền đôi màu chàm, nhãn màu `--accent-text` | nền `--raised`, viền 1 px chuyển từ vàng sang ngọc, nhãn màu `--accent`, bo 10 px |
| Ngắt cảnh `***` | căn giữa, hai vạch ngắn 46 px hai bên; có chữ ẩn "Ngắt cảnh" | một bông hoa chanh bốn cánh 24 px, màu `--ink-3` | ba hình thoi khảm trai 7 px |

Thanh công cụ trang đọc theo §2.6.

## 9. Thành phần dùng chung

Cách dùng, trạng thái và điều kiện của từng thành phần ở §9.1–§9.7. **Hình thì theo §9.0 và trang mẫu GĐ8c;** chỗ nào ở §9.1–§9.7 còn tả nền, viền, họa tiết của bản GĐ8b (triện, vàng quỳ, hạt trai, bóng cứng) thì §9.0 thắng.

### 9.0. Hình mới của GĐ8c

| Thành phần | Đổi thành |
| --- | --- |
| Nút chính | nút son, góc 2 px, không bóng cứng, không vệt sáng |
| Dòng Việc tiếp theo | chữ trên mặt nước, cạnh hoa đăng khi việc ấy đang chờ bạn |
| Thẻ (card) | tờ giấy chung; các khối ngăn bằng đường kẻ mảnh, không đóng khung từng khối |
| Thẻ sách ở Tủ sách | hòn núi của cuốn sách; chữ và nút giữ đủ như thẻ của 8b.9. Cách bày "Danh sách" vẫn có |
| Mục lục chương, sáu bước của lượt viết | dòng sông: bến là một mục, thuyền ở chỗ đang đứng, hoa đăng ở chỗ chờ bạn |
| Đánh dấu của máy kiểm | khuyên son quanh chữ ở màn Kiểm tra; ba mức vẫn khác hình và kèm chữ |
| Trống | đúng bốn thứ: một hình nét phác của thứ sẽ có, một câu nói đang trống gì, một câu nói làm sao để có, một nút |
| Xem chữ đang hiện | bỏ ngăn kéo, thành cảnh cả màn (§2.7); các ngăn kéo khác giữ |

**Hình của từng màn trống:** người trên thuyền (Nhân vật), mái đình (Sổ thiết lập), ngọn núi (Arc và hồi, Mục lục), khóm tre (Tuyến truyện), cá dưới nước (Mạch ngầm), đèn chưa thắp (Ai biết gì), vầng trăng (Biên niên), cánh cò (Lần gọi AI), sen (Thùng rác). Kiểm tra hết việc thì không phải màn trống: dùng hình mặt trời chạm bóng, đã lên màu.

### 9.1. Nút, ô, chọn

| Thành phần | Quy tắc | Có ở |
| --- | --- | --- |
| **Nút chính** | Mỗi lúc đúng **một** nút chính trên màn, nằm ở dòng "Việc tiếp theo". Khi đang sửa một khối thì nút Lưu của khối là nút chính, nút đầu màn lùi thành nút thường. Cao 34 px; kiểu theo phông ở §1 | T1 |
| **Nút phụ, nút mờ** | Nút phụ viền 1 px, nền trong; nút mờ không viền, chữ `--accent-text`, rê thì gạch dưới. Nút nhỏ cao 28 px | T1 |
| **Nút nguy hiểm** | Chỉ có viền và chữ `--danger`, **không tô đặc**, kèm biểu tượng; luôn hỏi lại bằng hộp thoại của app | T1 |
| **Nút biểu tượng** | Vuông 34 px (nhỏ 28 px; vùng bấm trên màn chạm 44 px); có tên đọc được khi rê chuột và cho máy đọc màn hình | T1 |
| **Nút khóa kèm lý do** | Không làm mờ rồi để người dùng đoán: câu lý do nằm ngay dưới nút, nói điều gì đang chặn và khi nào bấm được; bấm vào nút khóa thì câu lý do nhấp nhẹ. Trong menu ⋯, mục khóa có câu lý do nhỏ dưới tên | T1; menu ở `chung.css` mục 13 |
| **Menu ⋯** | Nút ba chấm mở danh sách việc phụ của màn, thẻ hay dòng (rộng từ 220 px). Mục nguy hiểm chữ `--danger` | T1 |
| **Ô nhập và nút "i"** | Nhãn ngắn, cạnh nhãn là nút "i" tròn 19 px; bấm mở ô nổi hai đến bốn câu: ô để làm gì, dùng thế nào, ví dụ nếu cần (chữ nằm ở `web/js/ui_text.js`). **Không có chú thích dài dưới ô.** Ô một dòng cao 36 px; ô nhiều dòng tự cao theo chữ, không có thanh cuộn trong ô. Bộ đếm chỉ đổi màu và thêm dấu tam giác khi vượt mức nên có; vượt mức vẫn lưu được. Lỗi nằm ngay dưới ô, nói điều sai và cách sửa | T1 |
| **Chọn một trong vài** | Hai đến bốn lựa chọn loại trừ nhau: nút chọn liền khối | T1 |
| **Công tắc** | 36 × 20 px, Giấy dó góc vuông, Sơn mài tròn, bật là nền `--accent`; **luôn kèm chữ "Bật" hoặc "Tắt"**. Mỗi điều chỉ có một chỗ chỉnh: không đặt công tắc trùng với ô tích ở màn khác. Công tắc nằm cạnh dòng gập, không lồng trong nút gập | T1 |
| **Ô chọn bật ra** | Danh sách dài (người, nhãn, luật) không bày hết lên màn: đã chọn hiện thành thẻ nhỏ bỏ được; muốn thêm thì bấm, gõ để lọc, chọn trong danh sách bật ra | T1 |
| **Ô chọn màu lời thoại** | Như §7; ô người khác đang dùng có gạch chéo và nói tên người dùng khi rê chuột | T1 |

### 9.2. Nhãn, mức, số đếm

| Thành phần | Quy tắc | Có ở |
| --- | --- | --- |
| **Nhãn (tag)** | Cao 22 px, chữ 11,5 px đậm, viền `--line`; nhãn nhấn viền `--accent`, nhãn xong viền `--ok`, nhãn lỗi viền `--danger`. Ba hạng nhân vật: chính là nhãn nhấn, phụ và thoáng qua là nhãn thường. Mục bạn vừa nhận từ đề xuất có nhãn nhỏ "vừa nhận" cạnh chữ (viền liền, `--ok`) | T1, T2 |
| **Dấu app tự ghi** | Một dấu đồng hồ nhỏ, màu `--ink-3`, ở cuối dòng mà app tự ghi từ chữ chương; rê chuột thì hiện "máy ghi sau chương N", máy đọc màn hình đọc cùng câu ấy. Có ở thẻ nhân vật và Ai biết gì. Ở thẻ nhân vật, đường sang Sổ đã đổi nằm trong menu ⋯ của dòng. Thay nhãn chữ của D650 theo góp ý của Chủ dự án (23/12/2026) | `dba8619` |
| **Ba mức** | **Ưu tiên sửa** ô vuông đặc `--mark-block`; **Nên xem** tam giác `--mark-observe`; **Gợi ý** vòng tròn rỗng `--accent-text` (Sơn mài `--pearl`). Khác cả hình lẫn chữ, luôn đi kèm chữ. Dùng cho phát hiện của máy kiểm và mọi chỗ cần xếp mức (việc chờ bạn, mạch ngầm sắp tới hạn) | T1 |
| **Số đếm việc** | Ô son nhỏ ở cả hai nền; luôn có chữ ẩn cho máy đọc màn hình ("2 việc cần xem"). Nút "Kiểm tra" khi có việc: viền đậm, chữ đậm, số đếm; không có việc thì là nút thường | T1 |
| **Ký hiệu trạng thái khác hình** | Trạng thái đủ, thiếu hay theo mức luôn khác hình và kèm chữ: Sẵn sàng (Còn thiếu ô vuông đặc, Chờ bạn hình thoi rỗng, Nên làm sớm tam giác, Đủ dấu tích); Ai biết gì (bốn mức biết bốn hình); gieo và giải của mạch ngầm (ô đặc, ô rỗng) | T2 |
| **Dải vạch** | Mỗi chương một vạch theo thứ tự, vẽ bằng SVG co giãn theo bề rộng ô (bọc trong khối `width:0; min-width:100%`), mỗi vạch không rộng quá 7 px. Vạch khác nhau bằng hình, không chỉ bằng màu (cao, thấp, chấm, sát đáy, trống). Dùng ở Nhân vật theo chương và Tuyến truyện, nên truyện vài trăm chương vẫn vừa một hàng | T2 |

### 9.3. Khung chứa

| Thành phần | Quy tắc | Có ở |
| --- | --- | --- |
| **Đầu màn, dòng "Việc tiếp theo"** | Như §2.1. Dòng Việc tiếp theo: nền `--card` (Sơn mài `--raised`), dấu nhấn ô son hoặc hình thoi trai bên trái, nhãn nhỏ "Việc tiếp theo", một câu, một nút chính | T1 |
| **Thẻ (card)** | Nền `--card`, viền `--line`, bo `--radius`; tên thẻ là nhãn nhỏ (§4) | T1 |
| **Thẻ chọn (tab)** | Cao 40 px, chữ thường, không nền; mục đang chọn đậm và gạch dưới 2 px (`--seal` / vàng quỳ), gạch kéo từ trái sang khi đổi | T1 |
| **Hàng thẻ con** | Thẻ chọn đặt ngay dưới đầu màn của khu có nhiều phần; mỗi thẻ con là một màn có đường dẫn riêng | T2 |
| **Danh sách bên trái** | Nhóm theo hạng hoặc theo loại, nhóm thoáng qua hay đã xong gập; dòng cuối dẫn tới thùng rác. Dưới 1100 px thành ngăn kéo mở bằng nút "Danh sách" (nút chỉ có ở màn có danh sách) | T1 |
| **Bảng** | Đầu cột là nhãn nhỏ, dưới có đường kẻ; dòng cách nhau bằng `--line-2`; rê thì nền `--accent-soft`; không kẻ dọc. Bảng rộng cuộn ngang trong khung (khung `position:relative`), cột đầu đứng yên. Lưới chứa bảng dùng `minmax(0,1fr)` | T2 |
| **Lưới thẻ** | Thẻ rộng ít nhất `min(360px, 100%)` (`minmax(min(360px,100%),1fr)`), không dùng lưới giữ cột trống làm thẻ hẹp | T2 |

### 9.4. Bày khối dài

| Thành phần | Quy tắc | Có ở |
| --- | --- | --- |
| **Khối gập một dòng** | Thay `<details>` và khối "Nâng cao" của bản cũ (ghi chú 7, 22). Dòng gập gồm tên, loại, một câu, đủ để hiểu mà không cần mở; chữ quá dài cắt bằng dấu ba chấm. Mở ra mới hiện trọn. Mọi khối dài trên mọi màn gập theo cách này: đề xuất của AI, hồi, tuyến, mạch ngầm, sự kiện, vai AI, luật, dòng lịch sử. Mục đang cần làm (hồi đang viết, đề xuất đầu tiên chưa xem) mở sẵn. Mỗi lúc một dòng mở (§2.1) | T1 |
| **Danh sách theo nhóm** | Mọi danh sách dài: nhóm "cần để ý" trên đầu, nhóm thường ở giữa, nhóm đã xong cùng thùng rác gập ở cuối | T2 |
| **Chữ dài** | Hiện ba dòng đầu và "Xem thêm", bấm mới đọc trọn | T1 |
| **Mục sửa tại chỗ** | Bấm "Sửa": ô sửa thay đúng chỗ phần xem (không mở thêm bên dưới), tự cao theo chữ, có bộ đếm. Lưu xong trở về phần xem và đóng dấu "đã lưu" ở đầu thẻ. Vẽ lại màn không làm mất chữ đang gõ | T1 |
| **Đề xuất của AI** | Dòng gập: nằm ở đâu, loại gì, một câu. Mở ra: "Đang có" bên trái, "Sau khi nhận" bên phải (phần thêm gạch dưới kèm chữ [thêm], không chỉ dựa vào màu), dòng "Vì sao", ba nút Bỏ qua / Sửa rồi nhận / Nhận. "Sửa rồi nhận" thay chỗ phần xem. Nhận xong đổi thành "Trước khi nhận / Đã ghi vào sổ" và hiện chữ tác giả đã sửa | T1 |
| **Câu trích trong chương** | Câu làm chứng không hiện cho tác giả ở thẻ nhân vật, Chờ duyệt và Sổ đã đổi; dữ liệu vẫn lưu cho app dùng (Chủ dự án, 23/12/2026). Mạch ngầm và Biên niên vẫn có nút mờ "Xem câu trong chương", mặc định ẩn (ghi chú 23) | T1, `dba8619` |
| **So hai bản theo đoạn** | Mặc định đi từng đoạn đổi, có nút và phím mũi tên sang chỗ trước, chỗ sau; xem cả chương thì hai cột gióng hàng theo đoạn; đoạn thêm hay bỏ vẫn giữ hàng, bên kia ghi "Không có đoạn này"; đoạn giống nhau gập thành một dòng bấm mở. Chữ bỏ gạch ngang, chữ thêm gạch dưới, cả hai có nền (Sơn mài đậm hơn). Dưới 760 px xếp "Trước" rồi "Sau" ngay dưới từng đoạn | T2 |
| **Chọn nhiều và thanh nổi** | Mục nhận được một lần có ô tích; nút "Chọn n mục…" chọn cả nhóm; khi có mục được chọn, thanh nổi ở đáy ghi số mục và nút làm việc đó. Thẻ Phát hiện của trang Kiểm tra dùng cùng cách: ô tích ở từng dòng, nút "Chọn tất cả (k)", thanh đáy có nút "Bỏ qua k chỗ"; dòng báo sau đó có "Mở lại" cho cả lượt | T2, `2e9e97c` |
| **Thanh lưu dính đáy** | Màn có nhiều ô cùng lưu một lần (Thiết lập): khi có thay đổi, thanh dính đáy ghi "n thay đổi chưa lưu", nút "Bỏ thay đổi" và "Lưu"; dấu "đã lưu" ở đầu màn để trống | T2 |

### 9.5. Báo tin và lớp nổi

| Thành phần | Quy tắc | Có ở |
| --- | --- | --- |
| **Tin báo** | Nhắc (vòng tròn chữ i), cảnh báo (tam giác, viền `--mark-observe`), lỗi (viền `--danger`, nền `--danger-soft`), xong (viền `--ok`). Mỗi tin một câu tiêu đề và một câu nói việc nên làm, kèm nút nếu có việc. Lỗi: câu người đọc hiểu, nói chữ có mất không; chuỗi lỗi gốc nằm trong "Chi tiết kỹ thuật" gập | T1 |
| **Khung báo trên tờ giấy** | Tình huống của chương (nháp chưa lưu, bản mới vừa lưu ở chỗ khác, máy đang chạy, chương không phải mới nhất): tin báo nằm đầu tờ giấy, có nút xử lý ngay trong khung | T2 |
| **Dải "đang xem lúc khác"** | Viền chấm quanh vùng đang xem ở một mốc khác (xem như sau chương N): nói rõ đang xem lúc nào, cái gì bị giấu, vùng chỉ để xem; nút "Về lúc này" | T2 |
| **Danh sách "Nên xem lại"** | Sau khi sửa một chỗ mà chỗ khác dựa vào: mỗi chỗ một dòng có nút mở và "Đánh dấu đã xem" (nhân vật), hoặc nhãn "Cần xem lại" với "Giữ như cũ" và "Sửa" (kế hoạch hồi). App không tự sinh lại | T2 |
| **Thông báo nổi** | Ở đáy giữa màn, tự tắt sau 6 giây; có "Hoàn tác" khi việc vừa làm hoàn tác được. Giấy dó nền mực chữ giấy; Sơn mài nền `--raised` viền vàng mờ | T1 |
| **Trống** | Luôn có một câu nói vì sao trống và một việc để làm tiếp. Nếu việc đó là việc tiếp theo của cả màn thì nút nằm ở dòng Việc tiếp theo, ở đây chỉ là nút thường | T1 |
| **Đang tải, tải lỗi** | Đang tải: khung xương đúng hình nội dung sắp hiện, không vòng xoay. Tải lỗi: giữ nội dung cũ, báo một dòng phía trên ("Đang hiện bản lúc 21:30"), nút "Tải lại"; không xóa trắng màn | T1 |
| **Hộp thoại** | Rộng tối đa 520 px (rộng 640 px khi có bảng nhỏ). Chỉ để hỏi lại hoặc nhập vài ô ngắn: tiêu đề là câu hỏi, thân nói hậu quả, nút xác nhận gọi đúng tên việc ("Bỏ vào thùng rác", không phải "Đồng ý"), nút mặc định là "Thôi". Thay mọi hộp hỏi gốc của trình duyệt (trừ hộp khi đóng hẳn tab, trình duyệt không cho đổi) | T1 |
| **Hộp tác động** | Hộp thoại trước khi lưu một chỗ mà chỗ khác dựa vào (hồ sơ nhân vật, kế hoạch hồi, số chương dự kiến): liệt kê bằng mã những chỗ bị ảnh hưởng, không dùng AI, không chỗ nào tự đổi | T2 |
| **Ngăn kéo** | Trượt từ phải, rộng tối đa 580 px, để xem dài mà vẫn thấy màn phía sau: phiên bản chương, "Xem AI sẽ nhận gì", chi tiết một lần gọi | T1 |
| **Ô nổi** | Lời nút "i", "Ai nói câu này?", ô chữ đọc: rộng tối đa 340 px, nền `--raised` | T1 |
| **Bàn phím** | Esc đóng hộp thoại, ngăn kéo, ô nổi, menu; tiêu điểm trở về nút đã mở. Viền tiêu điểm 2 px cách 2 px: `--accent` (Giấy dó), `--pearl` (Sơn mài); không bao giờ bỏ | T1 |

### 9.6. Mảnh riêng của trang viết và tủ sách

| Thành phần | Quy tắc | Có ở |
| --- | --- | --- |
| **Ô lượt viết** | Ở cột phải trang viết. Câu đầu nói máy đang làm gì hoặc bạn cần làm gì; dưới là sáu bước một chương đi qua (Lập dàn ý, Bạn duyệt dàn ý, Chuẩn bị cảnh, Viết chương, Kiểm và sửa văn, Ghi vào sổ truyện), bước xong có dấu tích, bước chờ bạn có dấu riêng, bước lỗi có tam giác. Không có phần trăm bịa; chỉ có "cảnh 2 trong 4" và thời gian đã chạy. Nút "Dừng" nằm ngay trong ô "đang chạy", là chuyển động lặp duy nhất của app (§6). Lỗi: phần đã viết được giữ, "Chạy tiếp" ở dòng Việc tiếp theo, chi tiết kỹ thuật gập | T1 |
| **Tờ giấy soạn** | Nền `--card`, rộng tối đa 780 px; số đoạn ở lề trái, chấm ba mức cạnh số đoạn (bấm thì cột phải sang "Chỗ máy kiểm thấy"); dòng trạng thái dưới tiêu đề: số chữ, dấu "đã lưu" | T1, T2 |
| **Thanh nổi khi bôi chữ** | Chỉ việc không gọi AI: "Thêm vào danh sách tránh", "Chép" | T2 |
| **Mục lục chương** | Nhóm theo hồi; mỗi chương một dòng: số, tên, trạng thái (ở Tổng quan các việc chờ gộp thành một con số "n việc") (Chưa viết, Dàn ý chờ bạn duyệt, Lượt viết đang chạy, Lượt viết dừng vì lỗi, Đã viết, n việc cần xem, Bạn đã sửa tay); hồi chưa có dàn ý vẫn hiện chương dự kiến | T2 |
| **Nút "Chương mới"** | Ở thanh công cụ trang viết và đầu Mục lục của Tổng quan. Bấm thì mở menu "AI viết chương N…" và "Tạo chương trống". Không phụ thuộc còn lỗi hay việc chờ; riêng mục AI viết bị khóa kèm lý do khi sách còn lượt viết chưa xong | `2e9e97c` |
| **Sách ở Tủ sách** | Hòn núi của cuốn sách, bên cạnh là tên, giới thiệu hai dòng, "8 / 12 chương có chữ", hồi đang ở, sửa lần cuối, một dòng việc đang chờ và nút gọi đúng việc đó. Cách bày thứ hai là "Danh sách" | GĐ8c |

### 9.7. Mảnh riêng của Thiết lập sách (GĐ8d, Q255)

Hình ở trang mẫu GĐ8c, màn `tao-ai`. Bố cục sửa theo M2b lượt 5 (Q270); quy tắc và điều kiện vẫn của GĐ8d.

| Thành phần | Quy tắc |
| --- | --- |
| **Khung một phần** | Đầu màn: đường dẫn "Tủ sách / tên sách", tên màn "Thiết lập sách", nhãn "Phần n trong 6", dấu "đã lưu". Sáu phần là sáu bến trên khúc sông ở đầu trang: bến đặc là xong và bấm về được, nét phác là chưa tới, thuyền là phần đang làm. Thanh đáy luôn thấy, có nút lùi, "Để đó, về Tủ sách", "Vào viết luôn" (trừ phần cuối) và nút đi tiếp; ở nơi này nút chính thường nằm tại thanh đáy, lúc ấy dòng Việc tiếp theo chỉ có câu dẫn hoặc một nút thường. Mỗi lúc vẫn chỉ một nút chính |
| **Ô lựa chọn có lời giải thích** | Cả ô bấm được, bên trong là ô chọn thật (chọn một hoặc chọn nhiều), tên đậm và một câu giải thích. Đang chọn thì viền `--accent`, nền `--accent-soft`. Xếp hai cột, riêng Cách viết ba cột; dưới 760 px còn một cột |
| **Câu hỏi gập có câu trả lời** | Khối gập một dòng (§9.4), câu hỏi bên trái, câu trả lời ở cột phải: chưa chọn thì chữ mờ, đã chọn thì đậm. Dùng cho bốn câu bối cảnh; câu nào cũng có "Chưa biết, để AI gợi ý" chọn sẵn |
| **AI hỏi từng câu** | Khối "AI hiểu ý bạn thế này" ở trên, dưới là một câu hỏi với các phương án, "Để AI chọn giúp" và ô nói thêm. Câu đã trả lời xếp gọn ở dưới, câu của lượt đang hỏi sửa lại được. Câu nào cũng có "Đủ rồi, xem ba hướng truyện". Ô ý tưởng để trống thì thay bằng màn chọn một trong bốn cảnh (chữ cảnh dùng phông đọc), màn này không có nút "Đủ rồi" |
| **Chờ AI** | Viên "đang chạy" ghi số giây và nút Dừng, dưới là khung xương. Dòng Việc tiếp theo nói thường mất bao lâu; chân màn có "Để đó, về Tủ sách". Rời màn thì AI vẫn chạy, quay lại thì đếm tiếp. Việc chạy trong một thẻ (hồ sơ nhân vật, chia chặng) không khóa phần còn lại của màn |
| **Thẻ hướng truyện** | Ba hướng đứng cạnh nhau, mỗi hướng có tên, tóm tắt và điểm khác. Bấm "Đọc kỹ hơn" thì phần còn lại (gồm "AI tự chọn N điều", "Kiểm tra lại N điều", rỗng thì không hiện) mở ngay bên dưới, mỗi lúc một hướng. Đổi hướng đã chọn thì hỏi trước. Ở dòng của từng người, sau câu giới thiệu có thêm "Về sau: …" khi AI đã dự định chuyện cho người ấy; phần này chỉ để đọc lúc chọn hướng, không chép vào hồ sơ (Q264) |
| **Mục gợi ý** | Ô tích đứng cạnh dòng gập, không lồng trong nút gập. Cuối dòng là nhãn nguồn: "ý của bạn", "từ hướng truyện", "AI thêm". Mục thường tích sẵn, nhận hết bằng một nút ở chân màn có ghi số mục. Mục AI nhớ từ nguyên tác đứng đầu, có nút Nhận, Bỏ ngay trên dòng, không tính vào nút nhận chung |
| **Dòng người và hồ sơ** | Mỗi người một dòng: tên, tuổi, giới tính, là gì của nhân vật chính, một câu kể. Nhận người trước; sau đó hồ sơ hiện ngay dưới tên từng người, nhân vật chính có ba cách hiểu để chọn một. Xưng hô mỗi cặp một dòng; cặp app đoán theo tuổi đứng trước, cặp không có nhân vật chính gom sau một nút. Chỉ xếp lại khi vẽ lại màn |
| **Chặng của kế hoạch** | Danh sách đánh số, mỗi chặng một câu kể và khoảng chương, nhãn "Bước ngoặt" nếu có; sửa, bỏ, thêm tại chỗ; dưới cùng là tổng số chương. Bảng "Sách của bạn đã có" liệt kê năm phần, phần thiếu nói rõ hậu quả và có nút "Làm phần này" |
| **Phần trước đã đổi** | Tin cảnh báo ở đầu phần sau: nói phần nào đã đổi, có nút làm lại và nút giữ nguyên. App không tự làm lại, không tự xóa điều đã nhận |
| **Hàng sách đang thiết lập** (Tủ sách) | Là ngọn núi nét phác, xong phần nào thì mực lên thêm phần ấy. Tên sách, hoặc "Sách chưa đặt tên" kèm câu đầu của ô ý tưởng; "Phần n trong 6: tên phần"; giờ sửa; một dòng việc đang chờ, khác nhau bằng dấu và chữ (AI đang chạy kèm số giây, chờ bạn, lỗi). Nút "Làm tiếp" và menu ⋯ |
| **Lời báo khi AI xong** (Q270) | Tác giả đang ở màn khác mà AI xong hoặc hỏng một việc của Thiết lập sách thì có thông báo nổi `bs_notice` kèm nút "Làm tiếp". |

## 10. Cách ráp màn

Thi công là dựng đúng màn ở trang mẫu GĐ8c bằng các thành phần §9, theo bố cục §2.

### 10.1. Luật chung khi ráp

- Mỗi màn qua đủ **mười điều kiểm** sau đây: một nút chính; đầu màn cho biết đang ở đâu; ba mức khác hình; trống có lý do và việc làm tiếp; chữ dài ba dòng, ô tự cao; mỗi ô có nút "i"; câu trích ẩn; nút khóa có lý do; lỗi bằng câu người kèm việc nên làm; rộng 700 px không cuộn ngang và dùng được bằng bàn phím.
- **Chữ trên màn là lời người đọc:** không hiện mã (`C-1`, mã luật), tên trường, tên vai tiếng Anh, chữ giải thích thiết kế. Tên người thay mã `C-<id>` ở mọi chỗ tác giả đọc chữ sự kiện (ghi chú 16).
- **Thứ chưa dùng được không lên màn:** không còn thẻ "Sắp có", không còn công tắc mờ "Sắp có". Chức năng chưa có thì không bày; nếu cần nói thì một câu ở nút "i" của khối gần nhất.
- **Đường dẫn mang trạng thái màn** (D323): sách, chương, màn con, ngăn đang mở nằm trong địa chỉ, tải lại trang về đúng chỗ.
- **Màn thêm sau GĐ8b:** ráp từ §9 theo một loại màn ở §2.3; cần thành phần chưa có ở §9 thì dừng lại hỏi, không tự nghĩ kiểu mới.

### 10.2. Bảng màn

Cột "Trang mẫu" là giá trị của `man` trong địa chỉ `index.html?man=…&sach=ben-do&vao-ngay=1`.

| Màn | Nhiệm vụ | Trang mẫu | Loại (§2.3) | Điểm riêng |
| --- | --- | --- | --- | --- |
| Mở app, Đăng nhập | 8c.3 | `dang-nhap` | Không thanh bên | Hai nửa cửa trời và trăng; đủ tình huống: lần đầu, đăng nhập, sai, tạm khóa, chờ lâu, lỗi |
| Bắt đầu | 8c.3 | `bat-dau` | Các bước | Tự hiện tới khi có sách đầu tiên. Cuốn đang thiết lập dở thì dẫn về đúng phần đang làm (Q260) |
| Tủ sách | 8c.3 | không cần `man`; `sach-co=tl` có sách đang thiết lập | Một cột | Mỗi cuốn một hòn núi. Danh sách chia Đang thiết lập, Đang viết. Hai nút Tạo sách cùng AI, Tự tạo sách; việc còn dở là một hộp mở từ dòng Việc tiếp theo |
| Tổng quan sách | 8c.4 | `tong-quan` | Một cột | Mỗi chương một con số việc; việc chờ gom theo loại; hồi dài gập các chương trước; menu "…" của từng chương; cảnh khép hồi |
| Trình sửa chương | 8c.5 | `viet` | Trang viết | §2.6 |
| Trang đọc | 8c.5 | `doc` | Trang đọc | §2.6, §8 |
| Cảnh AI viết | 8c.6 | `ai-viet` | Không thanh bên | §2.7 |
| Duyệt dàn ý | 8c.7 | `dan-y` | Một cột và cột bên | Các lời nhắc gộp một khung, mở ra xem từng chỗ; cặp chưa có xưng hô gom một nhóm; nút duyệt ở thanh đáy; đang sửa thì không có nút Duyệt |
| Kiểm tra | 8c.7 | `kiem` | Danh sách và chi tiết | Cột chương chỉ hiện chương có việc; bốn thẻ Phát hiện, Chờ duyệt, Sổ đã đổi, So hai bản; chọn nhiều chỗ là chế độ bật tắt; các chỗ lặp cùng cụm từ gộp một dòng |
| Lần gọi AI | 8c.7 | `lan-goi` | Một cột | Chỉ để xem; gom theo lượt viết, lỗi chưa xử lý đứng đầu; số token không có thì ghi "chưa biết" |
| Từng người | 8c.8 | `nhan-vat` | Danh sách và chi tiết | Ba thẻ con: Lúc này, Hồ sơ, Quan hệ và xưng hô; đề xuất và Thiết kế nhân vật mở từ nút Nhờ AI. Bấm "chương N" ở thẻ Lúc này để xem như sau chương khác |
| Cả dàn | 8c.8 | `dan-nv` | Một cột | Thay Nhân vật theo chương và Vai trong hồi: cả sách là các dải vạch, mở một hồi thì thấy bốn nhóm vai và sửa tại đó |
| Thùng rác nhân vật | 8c.8 | `rac-nv` | Một cột |  |
| Cốt truyện: Arc và hồi, Tuyến truyện, Mạch ngầm, Ai biết gì | 8c.9 | `cot-truyen`, `phan=tuyen`, `ngam`, `biet` | Một cột | Hồi đang viết mở sẵn; đề xuất của AI nằm ngay ở hồi, arc của nó; hộp tác động khi sửa kế hoạch hồi. Chặng và điểm ngoặt chỉ thay áo (Q263) |
| Thế giới: Bối cảnh, Sổ thiết lập, Lịch sử sửa | 8c.10 | `the-gioi`, `phan=so`, `lich-su` | Một cột; Sổ thiết lập là danh sách và chi tiết | Sổ có ô tìm và bốn bộ lọc |
| Biên niên | 8c.10 | `bien-nien` | Một cột và cột bên | Sách dài hiện 12 chương gần nhất trước; mặt trăng cạnh ngày khi sách dùng lịch dương |
| Thiết lập: Sẵn sàng, Cách viết, Vai AI, Bộ luật máy, Danh sách tránh | 8c.11 | `san-sang`, `phan=cach`, `vai`, `luat`, `tranh` | Một cột, thanh lưu dính đáy | Năm thẻ trong một màn; đổi model ngay trên dòng của vai nhưng vẫn phải Lưu; luật xếp chín nhóm |
| Thiết lập chung | 8c.11 | `tl-chung` | Một cột, thanh lưu dính đáy | Dùng chung Cách viết, Vai AI, Bộ luật máy với Thiết lập của sách |
| Cài đặt | 8c.11 | `cai-dat` | Một cột | Mỗi nhà cung cấp một dòng, bấm mới thấy ô; model đang dùng hiện sẵn, model chưa vai nào dùng gập lại; Giao diện (§3.4), Thông báo, Tài khoản |
| Công cụ | 8c.11 | `cong-cu` | Một cột | Sao lưu, lần gọi AI của mọi sách, giới thiệu |
| Sách mới | 8c.12 | `sach-moi` | Các bước | Bốn bến; nháp tự lưu trên trình duyệt; mở bằng "Tự tạo sách" |
| Thiết lập sách: Ý tưởng, AI hỏi | 8c.12 | `tao-ai`, `tt=viet`, `hoi`, `canh` | Các bước | Mở mà chưa viết, chưa chọn gì thì chưa tạo sách; AI hỏi tối đa hai lượt |
| Thiết lập sách: Hướng truyện | 8c.12 | `tao-ai`, `tt=huong`, `chon` | Các bước | Ba hướng cạnh nhau; xin ba hướng khác, xem lại các lần trước |
| Thiết lập sách: Thế giới | 8c.12 | `tao-ai`, `tt=tg`, `tg-xong` | Các bước | Tóm tắt và mức sức mạnh cạnh nhau; điều AI nhớ lại đứng đầu; đổi mức thì hỏi có gợi ý lại riêng phần đó không |
| Thiết lập sách: Nhân vật | 8c.12 | `tao-ai`, `tt=ng`, `ng-xong` | Các bước | Nhận người trước, AI viết hồ sơ sau; xưng hô không gọi AI |
| Thiết lập sách: Cách viết, Kế hoạch mở đầu | 8c.12 | `tao-ai`, `tt=cv`, `kh` | Các bước | Mọi thứ ở Cách viết có mặc định, không gọi AI; bắt đầu viết thì mở trang Sẵn sàng. Kế hoạch mở đầu chỉ thay áo (Q263) |

Màn "Trò chuyện" không có trên thanh bên (Q236 (3)).

### 10.3. Nguyên liệu thiết kế bỏ hoặc chuyển

Những phần từng có trong bản phác mà thiết kế bỏ hay chuyển chỗ.

| Mã | Phần bỏ hay chuyển | Lý do |
| --- | --- | --- |
| D389 | Khóa chương: bỏ | Chức năng mới, app không có |
| D387 | Phần AI của thanh nổi khi bôi chữ: bỏ | Cần lần gọi AI mới (Q234 (3)); phần không gọi AI giữ |
| D331, D724 | "Sửa dàn ý cùng AI" ở màn Duyệt dàn ý: bỏ | Cần lần gọi AI mới; ba nút duyệt giữ |
| D143 | Lối AI soạn hộ nhân vật mới: bỏ | Cần lần gọi AI mới; hai lối tạo bằng tay giữ |
| D515 | Hàng đợi duyệt đoạn chữ sau khi sửa hồ sơ: thay bằng danh sách "Nên xem lại" | Không tự đổi chữ, không cần AI |
| D520 | Hai làn kế hoạch và thực tế: gộp vào một bảng | Chương đã viết là thực tế, chương chưa viết là kế hoạch |
| D042 | Nhóm "Theo kế hoạch, chờ chữ xác nhận" ở Chờ duyệt: bỏ nếu mã không có loại đề xuất đó | Đối chiếu khi soạn 8b.7 |
| D508 | Bản đồ, đồ thị phe, cây sức mạnh: chuyển v2.0 | Đã quyết ở bước 8 GĐ5b |
| D527 | Phần "khoang lái AI" của tủ sách: bỏ | Thuộc đạo diễn tự động |
| D723 | Hộp chọn cây thể loại có "AI tự chọn": bỏ | App không có cây thể loại; "AI tự chọn" cần lần gọi AI mới |
| D267 | Luật tạm và xem bản sửa cục bộ: bỏ | Luật tạm là chức năng mới; bản sửa cần AI. Thử bộ luật trên đoạn dán giữ |
| D677 | "Bằng chứng JSON" của trang Sẵn sàng: thay bằng "App xét thế nào" viết bằng lời người | Không đưa lên màn thứ chỉ máy cần |
| D218 | Bốn lớp hướng dẫn lần đầu: gộp thành trang Bắt đầu, hộp kết nối nhanh và trang Sẵn sàng | Ít màn hơn, cùng ý |
| D555 | Vỏ điện thoại: chuyển v2.0 | Màn hẹp chỉ cần dùng được (Q15); có lời nhắc dùng máy tính |
| D435 | An toàn khi bấm ở trang Lần gọi AI: chuyển 8b.2 | Trang Lần gọi AI chỉ để xem |
| D350 | Tô hai cụm trọng điểm của tóm tắt: bỏ nếu không chọn chắc được bằng mã | Luật chọn quyết khi soạn 8b.8 |

## 11. Không làm

Đặt hình hay chuyển động sau chữ truyện. Thêm hình không có nghĩa. Thả hoa đăng cho đẹp. Hiện trống đồng ngoài lúc chuyển cảnh. Bắt tác giả chờ cảnh chạy xong. Viết mã màu trực tiếp trong mã màn. Dùng son làm màu chữ ở Sơn mài. Bỏ ô, nút, câu báo mà app đang có. Nút nguy hiểm tô đặc. Emoji, chữ Hán, file ảnh, thứ gì tải từ mạng. Mô típ cổ trang Trung Quốc.

## 12. Cách kiểm khi thi công

- **Tương phản:** đo trên ảnh chụp thật, vì chữ nằm trên tranh, không tính từ mã màu được. Đo trên hai nền, sáu cỡ 700×800, 900×600, 1366×640, 1366×768, 1536×730, 1920×950, cả tranh thật lẫn tranh tĩnh, đủ mọi tình huống của màn. Đo xen kẽ từng bỏ sót bốn chỗ, nên đo đủ.
- **Tốc độ:** cảnh động từ 40 khung/giây trên máy Chủ dự án; màn để yên thì ngừng vẽ thật (đếm số lần vẽ, không nhìn bằng mắt).
- **Tắt hiệu ứng, giảm chuyển động, không có WebGL, ngắt card đồ họa giữa chừng:** đi hết các màn, mọi nút vẫn dùng được.
- **Rộng 700 px và 900 px:** không cuộn ngang. Dùng hết màn bằng bàn phím; mọi nút và ô có tên cho máy đọc màn hình.
- **Chế độ tương phản cao của Windows:** chữ, viền ô, mục đang chọn vẫn thấy.
- **Không mất gì:** đối chiếu từng ô, nút, trạng thái của màn với app cuối GĐ8b.
- Lớp vẽ tranh tĩnh phải giữ cùng tên hàm và trạng thái với lớp tranh thật; thêm gì ở một bên thì xem lại bên kia.
- Tìm trong `web/css/app.css` và `web/js/`: không có mã màu `#…` hay `rgb(` ngoài `tokens.css`, `decor.css` và file vẽ tranh.
