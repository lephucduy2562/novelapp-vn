/* ==========================================================================
   Bảng chữ giao diện GĐ8b (bước T3)
   --------------------------------------------------------------------------
   Một file cho mọi chữ người đọc thấy mà không phải nhãn cố định của nút:
   - info:     lời của nút "i" cạnh tên mỗi ô, mỗi khối. Mỗi khóa là [tên, lời].
               Lời dài hai đến bốn câu: ô để làm gì, dùng thế nào, ví dụ nếu cần.
   - messages: câu cho trạng thái, chỗ trống, hộp hỏi lại, thông báo và lỗi.
               Mỗi mục có title (câu chính) và, khi có việc nên làm, body (câu nói
               việc đó) và button (chữ trên nút). Chữ gốc của lỗi máy không nằm ở
               đây: app hiện nó trong khối gập "Chi tiết kỹ thuật".
   - next:     luật chọn dòng "Việc tiếp theo" của từng màn. Mỗi màn là một danh
               sách xét từ trên xuống; điều kiện đầu tiên đúng thì dùng câu và nút
               của nó, các dòng sau bỏ qua. Điều kiện viết bằng lời trên dữ liệu
               app đã có, mã tính được, không gọi AI (D500, D546).
   Chỗ {tên} trong câu là chỗ app điền giá trị lúc hiện: {name} tên nhân vật
   đang mở, {other} một người khác, {n} số chương, {k} số đếm, {next} chương
   sắp viết, {field} tên mục, {time} giờ.
   Trang mẫu nạp file này để thay lời nháp; app nạp ở 8b.1 (web/js/ui_text.js).
   Lượt 1 (16/12/2026): thẻ nhân vật, gồm cả phần vẽ bổ sung (thẻ đôi, mục tiêu,
   hiểu biết đời thường, hồ sơ soạn sẵn, Thiết kế nhân vật).
   Lượt 2 (17/12/2026): trang viết (Tổng quan sách, Duyệt dàn ý, Trình sửa
   chương, Trang đọc, Lần gọi AI, ô lượt viết).
   Lượt 3 (17/12/2026): các màn còn lại của trang Nhân vật (Nhân vật theo
   chương, Vai trong hồi, Xưng hô, Thùng rác) và trang Kiểm tra (Phát hiện,
   Chờ duyệt, Sổ đã đổi, So hai bản).
   Lượt 4a (17/12/2026): khu Thế giới (Bối cảnh, Sổ thiết lập, Lịch sử sửa) và
   Biên niên.
   Lượt 4b (17/12/2026): khu Cốt truyện (Arc và hồi, Tuyến truyện, Mạch ngầm,
   Ai biết gì).
   Lượt 5a (17/12/2026): Tủ sách, Sách mới, Đăng nhập, Bắt đầu, Cài đặt, Công cụ
   (gồm hộp việc bị gián đoạn khi mở lại app).
   Lượt 5b (17/12/2026): năm trang của Thiết lập (Sẵn sàng, Cách viết, Vai AI,
   Bộ luật máy, Danh sách tránh) và các tình huống lưu, việc dở của 8b.2 (bản
   nháp trên trình duyệt, hai nơi cùng sửa, sửa tay lúc máy chạy, rời trang).
   Lượt 6 (18/12/2026): câu cho các lỗi còn lại trong mã (khóa er_* và vài
   khóa theo màn), bảng đối chiếu ở LOI_MA_DOI_CHIEU.md.
   ========================================================================== */
const UI_TEXT = {
  version: 1,

  /* ------------------------------------------------------------------------
     NÚT "i"
     ------------------------------------------------------------------------ */
  info: {
    /* Thẻ nhân vật: các phần */
    s_now: ['Lúc này',
      'Nhân vật đang ra sao tính tới chương mới nhất. Đoạn văn đầu do app viết lại mỗi khi gộp xong một hồi; các dòng bên dưới (nơi ở, sức khỏe, tâm trạng…) bước Cập nhật sổ truyện tự ghi sau mỗi chương, bấm vào một dòng thì thấy dòng ấy do ai ghi. Muốn xem lại hay hoàn tác thì mở Sổ đã đổi ngay ở dòng ấy. Bạn sửa được từng dòng, có hiệu lực từ chương sắp viết. Khi điều ở đây khác với hồ sơ, AI theo điều ở đây.'],
    s_goals: ['Đang theo đuổi',
      'Những việc nhân vật đang nhắm tới lúc này, thường xong hoặc bỏ dở trong vài chương. Bước Cập nhật sổ truyện tự thêm và tự đóng mục tiêu theo chữ chương; bạn cũng thêm được bằng tay. Điều theo đuổi cả đời thì ghi ở hồ sơ, mục Tính nết và điều theo đuổi.'],
    s_knowhow: ['Hiểu biết đời thường',
      'Những việc đời thường mà chữ chương đã cho thấy nhân vật biết hay không biết, ví dụ không biết bơi, đọc được chữ Nôm. Bước Cập nhật sổ truyện ghi lại để các chương sau không viết trái. Bí mật và tình tiết cốt truyện thì không ghi ở đây mà ở màn Ai biết gì.'],
    s_rel: ['Quan hệ',
      'Mỗi thẻ đôi ghi hai người là gì của nhau, chuyện chung giữa họ, mỗi người nhìn người kia thế nào và cách xưng hô. AI nhận thẻ đôi khi cả hai cùng tham gia chính trong một cảnh. Chỉ cần lập cho những cặp có dây dưa trực tiếp trong truyện.'],
    s_hist: ['Lịch sử sửa',
      'Mỗi lần thẻ đổi, do bạn sửa hay do bạn nhận đề xuất của AI, app giữ bản trước và bản sau. Mở một dòng để so hai bản; bấm "Khôi phục bản trước" nếu muốn lấy lại. Khôi phục cũng là một lần sửa mới, nên không bản nào bị mất.'],
    s_prop: ['Đề xuất của AI',
      'Sau mỗi chương, bước Cập nhật sổ truyện tự ghi những đổi thay nhỏ như tâm trạng hay nơi ở. Những đổi thay lớn hơn, như sửa hồ sơ, thẻ đôi mới hay cách xưng hô mới, thì nằm ở đây chờ bạn xem. Bạn nhận, sửa rồi nhận, hoặc bỏ qua từng chỗ; chỗ nào chưa xem thì thẻ giữ nguyên.'],
    s_core_draft: ['Hồ sơ soạn sẵn',
      'Khi bạn nâng một người thoáng qua lên Phụ hay Chính, lần gộp hồi kế tiếp AI soạn sẵn hồ sơ cho người ấy từ những gì truyện đã viết. Bạn xem và sửa từng phần rồi bấm "Lưu hồ sơ"; chưa lưu thì hồ sơ chưa đổi.'],
    s_profile: ['Hồ sơ',
      'Phần bền của nhân vật, ít đổi theo chương. Mỗi mục được gửi cho AI vào những lúc khác nhau, ghi ở nút "i" của mục đó. Chữ dài hiện ba dòng; bấm "Xem thêm" để đọc trọn, bấm "Sửa" để sửa ngay tại chỗ.'],

    /* Thẻ nhân vật: các mục hồ sơ */
    f_identity: ['Thông tin cơ bản',
      'Những điều vẫn còn đúng khi truyện đã đi xa: họ tên, tuổi, nghề hay thân phận, nhịp sống thường ngày. AI nhận mục này mỗi khi nhân vật tham gia một cảnh. Chỗ ở và chuyện vừa xảy ra lúc mở truyện thì ghi ở phần Lúc này.'],
    f_knowledge: ['Vốn sống và cách thể hiện',
      'Những gì người ngoài thấy được: lớn lên ở đâu, học tới đâu, làm nghề gì và giỏi tới mức nào, cách nói năng. Viết cách nói thành thói quen, ví dụ "thường đáp một hai câu, dễ cáu khi bị hỏi dồn", không viết câu thoại mẫu. AI nhận mục này mỗi khi nhân vật tham gia một cảnh.'],
    f_inner: ['Tính nết và điều theo đuổi',
      'Viết liền một đoạn về bên trong nhân vật: điều thật sự bận tâm, điều theo đuổi lâu dài, nỗi sợ lớn nhất, tự coi mình là người thế nào, một hai tật xấu đời thường. AI chỉ nhận nguyên văn mục này khi cảnh được kể qua mắt nhân vật này. Ở các cảnh khác, bước Chuẩn bị cảnh đọc mục này rồi chỉ đưa cho AI những gì người kể nhìn thấy được.'],
    f_look: ['Ngoại hình',
      'Tả bằng điều mắt thấy: vóc dáng, khuôn mặt, cách ăn mặc, một chỗ riêng để nhận ra. Tránh lời khen chê chung chung như "đẹp", "xấu". Bước Chuẩn bị cảnh chỉ gửi mục này khi cần tả người: lần đầu xuất hiện, vắng lâu, vừa đổi diện mạo hay có ai nhìn kỹ. Nhân vật nữ có chỗ dài hơn để tả chân dung và cách ăn mặc theo hoàn cảnh.'],
    f_past: ['Chuyện cũ',
      'Một đến ba chuyện xảy ra trước khi mở truyện mà tới giờ còn để lại dấu, viết thành việc đã xảy ra với ai, lúc nào. Được để trống. Bước Chuẩn bị cảnh chỉ gửi mục này khi cảnh chạm tới chuyện xưa. Bí mật định để lộ ở hồi sau thì ghi ở màn Ai biết gì, để AI không nhắc tới sớm.'],
    f_note: ['Ghi chú riêng',
      'Chỗ để bạn ghi nhớ cho riêng mình, ví dụ ý định cho các hồi sau. AI không đọc mục này, nên ghi gì ở đây cũng không lọt vào truyện.'],
    f_sketch: ['Phác họa ngắn',
      'Nhân vật thoáng qua chỉ cần ba ý ngắn: người này là ai và đang làm gì lúc xuất hiện, một hai nét dáng vẻ nhìn thấy ngay, cách nói năng. AI nhận phác họa này khi người ấy có mặt trong cảnh. Nếu người này quay lại nhiều lần, đổi hạng thành Phụ để có hồ sơ đủ phần.'],

    /* Thông tin đầu thẻ (hộp "Sửa thông tin", hộp "Thêm nhân vật") */
    f_name: ['Tên',
      'Tên AI dùng khi viết và tên hiện ở mọi màn, ghi đúng như người kể gọi trong văn. Đổi tên ở đây không sửa chữ các chương đã viết. Những cách gọi khác thì ghi ở ô Tên gọi khác.'],
    f_alias: ['Tên gọi khác',
      'Những tên người trong truyện dùng để gọi nhân vật này, cách nhau bằng dấu phẩy. App dựa vào đây để nhận ra nhân vật trong chữ chương, không tạo nhầm thành người mới. Hai người trùng tên thì thêm cho mỗi người một cách gọi riêng để AI phân biệt.'],
    f_gender: ['Giới tính',
      'Giới tính cho AI biết dùng đại từ nào, và quyết định độ dài nên có của mục Ngoại hình: nhân vật nữ có chỗ tả chân dung và cách ăn mặc kỹ hơn. Chưa rõ thì để "Chưa chọn".'],
    f_age: ['Tuổi',
      'Tuổi được gửi cho AI cùng thông tin của nhân vật, giúp chọn cách nói năng hợp lứa tuổi. App cũng dựa vào tuổi để gợi ý cách xưng hô giữa hai người. Ghi một con số, ví dụ 24; để trống nếu chưa rõ.'],
    f_tier: ['Hạng',
      'Chính là người truyện xoay quanh, có hồ sơ đủ phần và dài nhất. Phụ là người quay lại nhiều lần, cùng các mục hồ sơ như Chính nhưng ngắn hơn. Thoáng qua là người chỉ ghé vài cảnh, app chỉ giữ một phác họa ngắn. Hạng đổi được bất cứ lúc nào ở "Sửa thông tin".'],
    f_color: ['Màu lời thoại',
      'Lời thoại của nhân vật hiện bằng màu này ở trang đọc, để nhìn là biết ai đang nói. Màu chỉ để đọc, không có trong chữ đã lưu hay file tải về. Mỗi sách có tối đa tám màu; màu đã có người dùng thì có gạch chéo và hiện tên người đó khi rê chuột.'],

    /* Thẻ đôi (tạo, sửa) */
    rel_history: ['Điểm xuất phát và lịch sử chung',
      'Hai người quen nhau từ đâu và chuyện gì đã thật sự xảy ra giữa họ tới nay. Mới biết mặt, chưa có chuyện riêng thì ghi đúng như vậy, để AI không tự dựng ra một quá khứ chung. Chuyện cũ của riêng một người thì ghi ở hồ sơ của người đó.'],
    rel_role: ['Quan hệ và vai vế',
      'Người này là gì của người kia, ví dụ mẹ và con, chủ nợ, bạn cũ của cha; ai ở thế trên, ai mang ơn hay nể ai. Phần này bền, ít đổi, nên chỉ bạn sửa; app không tự ghi đè.'],
    rel_attitude: ['Thái độ và khúc mắc',
      'Đứng trước người kia thì người này lộ mặt nào: thương, giận, nể hay sợ ra sao, đang vướng mắc hay giấu nhau chuyện gì. Mỗi chiều ghi riêng, hai ba câu. Khi chữ chương cho thấy thái độ đã đổi, bước Cập nhật sổ truyện ghi bản mới và giữ bản cũ trong lịch sử.'],

    pair_other: ['Người kia',
      'Người còn lại của cặp. Danh sách chỉ có những người chưa có thẻ đôi với nhân vật này; cặp đã có thẻ thì mở thẻ đó ra sửa. Cả hai người phải đã có trong sách.'],

    /* Mục tiêu (thêm bằng tay) */
    f_goal: ['Mục tiêu',
      'Một câu nói nhân vật đang muốn đạt điều gì, càng cụ thể càng dễ biết lúc nào xong, ví dụ "trả xong món nợ trước Tết". App ghi chương bắt đầu là chương mới nhất. Khi chữ chương cho thấy mục tiêu đã đạt, hỏng hay bị bỏ, bước Cập nhật sổ truyện tự đóng nó.'],

    /* Thêm nhân vật */
    nv_add_who: ['Người này là ai trong truyện',
      'Một hai câu nói người này là ai. Câu này thành đoạn mở đầu của mục Thông tin cơ bản. Để trống cũng được, điền sau trong thẻ.'],
    nv_lift: ['Nâng người thoáng qua',
      'Chọn một người đang ở hạng thoáng qua để nâng lên Phụ hay Chính. Người ấy giữ mọi cảnh, lời thoại và màu đã có; phác họa ngắn thành đoạn mở đầu của hồ sơ, bạn điền tiếp phần còn lại. Lần gộp hồi kế tiếp, AI soạn sẵn hồ sơ cho người vừa nâng hạng để bạn xem và sửa.'],

    /* Người mới, gộp */
    nv_new: ['Người mới trong chữ',
      'Khi chữ chương có một cái tên chưa có trong sách và người đó nói hay làm gì trên trang, app tạo người ấy ở hạng thoáng qua để lượt viết đi tiếp. Bạn chọn: là người đã có (gộp vào), giữ làm người mới, hoặc xóa nếu tên ấy không phải một người. Chưa chọn thì mục này nằm lại ở Chờ duyệt của chương.'],
    nv_merge: ['Gộp nhân vật',
      'Dùng khi một người bị ghi thành hai tên. Mọi cảnh, lời thoại, sự kiện, tình trạng, quan hệ, xưng hô, mục tiêu của người bị gộp chuyển sang người được chọn, rồi người bị gộp vào Thùng rác. Việc này không hoàn tác được, nên xem kỹ danh sách trước khi gộp.'],
    nv_merge_to: ['Gộp vào',
      'Người sẽ nhận mọi thứ của người bị gộp. Tên, hồ sơ và màu lời thoại của người nhận giữ nguyên; lời thoại cũ của người bị gộp đổi sang màu của người nhận.'],

    /* Xem như sau chương N, sửa từ chương N, tác động khi sửa hồ sơ */
    nv_asof: ['Xem như sau chương nào',
      'Cho thẻ hiện nhân vật đúng như lúc hết một chương cũ: tình trạng, mục tiêu, quan hệ lúc ấy. Những gì xảy ra ở các chương sau bị giấu, để bạn đọc lại mà không lẫn với tình tiết sau. Ở chế độ này thẻ chỉ để xem; bấm "Về lúc này" để sửa.'],
    f_state_attr: ['Mục',
      'Loại tình trạng muốn sửa: nơi ở, sức khỏe, vật mang theo, tâm trạng, mối bận tâm, thân phận, diện mạo, thói quen, kỹ năng, hiểu biết đời thường, hoặc Khác. Mỗi loại một dòng; chọn "Thêm mục mới" nếu nhân vật chưa có dòng loại đó.'],
    f_state_value: ['Nội dung',
      'Viết ngắn điều đang đúng lúc này. Không cần kể lý do; chuyện đã xảy ra nằm ở biên niên.'],

    /* Thiết kế nhân vật (công cụ có sẵn của app; chỗ đặt trên thẻ chờ Chủ dự án quyết) */
    cs_tool: ['Thiết kế nhân vật',
      'Dán ghi chú hay bản phác của bạn, AI xếp thành ba hướng hồ sơ và một khung mỏng chỉ dùng đúng chữ bạn đã viết. Chọn một hướng để điền vào các ô hồ sơ trên màn, sửa rồi mới bấm Lưu; chưa lưu thì hồ sơ chưa đổi. Chữ bạn dán chỉ gửi cho lần này, app không lưu lại.'],
    cs_input: ['Ghi chú hoặc bản phác của bạn',
      'Gõ vài dòng hay dán cả bản phác dài đều được: tuổi, xuất thân, nghề, tính nết, quan hệ với người khác, chuyện vừa xảy ra lúc mở truyện. App không lưu chữ này; nhật ký gọi AI chỉ ghi số ký tự.'],
    cs_filtered: ['Chất liệu đã lọc',
      'Những chi tiết dễ làm nhân vật lặp lại một kiểu, như cử chỉ đóng đinh, kịch bản phản ứng, chi tiết vụn, đã được AI bỏ hoặc viết lại. Mỗi dòng có chữ gốc của bạn để so; thấy cần thì chép lại vào hồ sơ bằng tay.'],
    cs_routed: ['Mục tách sang sổ khác',
      'Những chi tiết không thuộc hồ sơ gốc, như tình trạng hiện tại, mục tiêu, bí mật, chi tiết cài hay quan hệ với người khác, được tách ra đây. Bỏ đánh dấu mục chưa muốn lấy, sửa chữ ngay trong ô nếu cần, rồi nhận một lượt; chi tiết sửa sau ở màn của từng sổ.'],

    /* ---- Lượt 2: trang viết (index.html màn write, viet-chuong.html) ---- */

    /* Khung trang viết, ô lượt viết */
    w_toc: ['Mục lục',
      'Các chương xếp theo hồi. Dấu bên phải mỗi chương cho biết chương đang ở đâu: chưa viết, dàn ý chờ bạn duyệt, lượt viết đang chạy hay dừng vì lỗi, đã viết, bạn đã sửa tay, hoặc còn mấy việc cần xem. Bấm tên hồi để gập hoặc mở, bấm một chương để mở chương đó.'],
    w_check: ['Kiểm tra',
      'Số trên nút là số việc của chương này còn chờ bạn: những chỗ máy kiểm tra thấy mà bạn chưa xử lý, và những đề xuất đổi sổ truyện bạn chưa nhận hay bỏ qua. Bấm để mở trang Kiểm tra của chương. Hết việc thì nút trở về bình thường, không còn số.'],
    w_run: ['Lượt viết',
      'Mỗi lượt viết ra một chương và đi qua sáu bước. AI lập dàn ý theo định hướng của bạn rồi dừng chờ bạn duyệt; duyệt xong thì AI chuẩn bị từng cảnh, viết chương, kiểm tra và sửa văn, rồi ghi chương vào sổ truyện. Trong lúc lượt viết chạy, bạn vẫn đọc và sửa được các chương khác.'],
    w_direction: ['Định hướng cho chương',
      'Một hai câu nói chương này cần đi tới đâu. AI lập dàn ý theo câu này. Ô này bắt buộc, dài tối đa 2.000 ký tự.'],

    /* Tổng quan sách */
    ov_todo: ['Việc chờ bạn',
      'Mọi việc trong sách đang cần bạn xem, xếp theo ba mức: việc chặn AI viết tiếp ở trên cùng, rồi việc nên xem, cuối cùng là gợi ý. Bấm nút trên từng dòng để tới đúng chỗ. Việc nào xong thì tự rời khỏi danh sách.'],
    ov_bg: ['Máy đang làm',
      'Những việc AI đang làm hay vừa làm cho sách mà bạn không cần đứng chờ: các bước cuối của lượt viết như ghi biên niên và cập nhật sổ truyện, hay việc gộp hồi bạn đã bấm. Trong lúc đó bạn vẫn đọc và sửa chữ bình thường. Việc nào dừng vì lỗi thì có nút chạy lại ngay trên dòng, kèm đường tới lần gọi AI để xem vì sao.'],
    ov_nums: ['Sách đang ở đâu',
      'Ba con số đếm từ dữ liệu đã lưu: số chương đã có chữ, tổng số chữ của các bản đang dùng, và lượt viết gần nhất. App không tính phần trăm hoàn thành, vì số chương dự kiến của các hồi sau còn đổi được.'],
    ov_cost: ['AI đã dùng cho sách',
      'Tổng số lần app gọi AI cho sách này và số token đã gửi đi, nhận về. Lần nào cổng AI không báo số token thì không cộng vào tổng, và app nói rõ có bao nhiêu lần như vậy. Bấm Xem chi tiết để xem theo từng lượt viết và từng bước.'],
    f_ch_title: ['Tên chương',
      'Tên hiện ở mục lục, trang đọc và file tải về. Đổi lúc nào cũng được; đổi tên không đổi chữ của chương và không đụng tới sổ truyện.'],

    /* Duyệt dàn ý */
    ol_goal: ['Chương này cần đi tới đâu',
      'Mục tiêu của chương, AI viết từ định hướng bạn gõ lúc bắt đầu: chương phải đưa truyện tới đâu. AI lấy câu này làm đích khi viết mọi cảnh. Sửa câu này là cách nhanh nhất để đổi hướng cả chương, nhưng các cảnh bên dưới không tự đổi theo, nên xem lại các cảnh sau khi sửa.'],
    ol_time: ['Thời gian',
      'Chương này cách cuối chương trước bao lâu, tính bằng ngày, tháng hoặc năm, và khoảng cách ấy là chắc chắn hay ước chừng. Không chắc thì để ước chừng.'],
    ol_scene: ['Cảnh',
      'Mỗi cảnh ghi nơi, buổi, ngày, ai có mặt, cảnh kể qua mắt ai và việc cảnh phải làm được. Các nhịp bên dưới là từng bước của cảnh: tình huống xảy ra và kết quả của nó. Nhịp có kết quả là nhịp chốt, AI phải viết tới đúng kết quả đó; nhịp để trống kết quả là nhịp mở, AI tự quyết.'],
    ol_aim: ['Cảnh này để làm gì',
      'Một câu nói việc cảnh phải làm được cho truyện. AI viết cảnh để đi tới đúng việc này. Cảnh không trả lời được câu này thường là cảnh thừa.'],
    ol_where: ['Nơi',
      'Cảnh diễn ra ở đâu. Ghi cụ thể tới căn nhà, góc phố thì AI tả được không gian; ghi chung chung như "trong làng" thì AI phải tự đoán.'],
    ol_when: ['Buổi',
      'Cảnh rơi vào buổi nào trong ngày. AI dựa vào đây để tả ánh sáng và việc người ta đang làm lúc ấy, và để các cảnh trong cùng một ngày nối nhau không trái giờ.'],
    ol_day: ['Ngày thứ',
      'Cảnh rơi vào ngày thứ mấy của truyện, tính ngày mở đầu truyện là ngày 1. Các cảnh mạch chính trong chương đi theo thứ tự ngày; cảnh nhớ lại chuyện cũ thì ghi ngày của chuyện cũ ở ô Ngày hồi tưởng.'],
    ol_pov: ['Điểm nhìn',
      'Cảnh kể qua mắt ai. AI chỉ viết những gì người này thấy, nghe và nghĩ được, và nhận thêm những mục hồ sơ chỉ gửi khi kể qua mắt người này.'],
    ol_cast: ['Có mặt',
      'Những người có mặt trong cảnh. AI nhận hồ sơ của họ khi viết cảnh, và thẻ đôi của những cặp cùng tham gia chính. Người chưa có trong sách thì nhận ở phần Đề xuất của AI hoặc thêm ở màn Nhân vật.'],
    ol_lore: ['Thông tin thế giới dùng ở cảnh này',
      'Những mục của Sổ thiết lập mà AI đọc trọn nội dung khi soạn bản giao và viết chương này. Bước Lập dàn ý đã chọn sẵn; bấm Sửa cảnh để bỏ bớt hoặc thêm. Mục bật "Luôn đưa vào AI" thì chương nào AI cũng nhận nên không có ở đây.'],
    ol_sit: ['Tình huống',
      'Điều xảy ra ở đầu nhịp, viết thành một việc cụ thể.'],
    ol_res: ['Kết quả',
      'Nhịp kết thúc ra sao. Có kết quả thì là nhịp chốt, AI phải viết tới đúng kết quả đó; để trống là nhịp mở, AI tự quyết. Nhịp làm lộ một sự thật, giải một chi tiết cần nhớ hay đẩy một tuyến truyện thì bắt buộc có kết quả.'],
    ol_end: ['Chương kết ở đâu',
      'Khoảnh khắc cuối của chương và kiểu kết: bỏ lửng ở một câu hỏi, khép lại một việc vừa xong, hay dừng ở một bước ngoặt. AI viết đoạn cuối của chương theo dòng này.'],
    ol_props: ['Đề xuất của AI',
      'Khi lập dàn ý, AI có thể đề xuất người mới, tuyến mới, chi tiết cần nhớ, sự thật mới, hay đóng hồi sau chương này. Mỗi mục có công tắc nhận và các ô sửa được. Chỉ những mục bạn nhận mới vào sổ truyện, vào lúc bạn bấm Duyệt và viết; sau đó sửa hay bỏ ở màn của từng thứ.'],
    ol_p_person: ['Cách nhận',
      'Tạo người mới thì nhân vật được thêm vào sách với tên và phác họa ngắn bên dưới. Là người cũ nghĩa là AI tưởng đây là người mới nhưng thật ra là người đã có; dàn ý sẽ ghi người đã có ấy. Không nhận thì người này không vào sổ nhân vật.'],
    ol_p_old: ['Là ai trong sách',
      'Chọn người đã có mà AI đang nhắc tới. Dàn ý ghi người này thay cho tên AI đặt, và AI viết theo hồ sơ của họ.'],
    ol_th_name: ['Tên tuyến',
      'Tên ngắn để bạn nhận ra tuyến ở màn Cốt truyện.'],
    ol_th_q: ['Câu hỏi của tuyến',
      'Câu hỏi mà tuyến này phải trả lời trước khi truyện hết. AI nhận câu này ở các chương sau, khi tuyến còn mở.'],
    ol_th_level: ['Mức',
      'Chính là tuyến đi suốt truyện, Phụ là tuyến nhỏ có thể khép lại trong vài chương. AI đề xuất tuyến chính thì công tắc để tắt sẵn; bật lên nếu bạn muốn nhận.'],
    ol_th_weight: ['Độ nặng',
      'Tuyến này hệ trọng tới đâu với nhân vật. Độ nặng được ghi kèm tên tuyến mỗi khi gửi cho AI.'],
    ol_db_label: ['Nhãn',
      'Tên ngắn của chi tiết, để bạn nhận ra ở màn Mạch ngầm. Hai chi tiết trong sách không trùng nhãn.'],
    ol_db_content: ['Nội dung',
      'Chi tiết cần nhớ là gì và phải quay lại ra sao. AI nhận dòng này ở các chương sau cho tới khi chi tiết được giải.'],
    ol_db_kind: ['Loại',
      'Chi tiết cài là đồ vật hay việc nhỏ phải xuất hiện lại. Câu hỏi mở là điều người đọc đang chờ được trả lời. Hậu quả phải thấy là việc đã làm thì phải để lại dấu ở các chương sau.'],
    ol_fc_label: ['Nhãn',
      'Tên ngắn của sự thật, để bạn nhận ra ở màn Ai biết gì.'],
    ol_fc_content: ['Nội dung',
      'Sự thật là gì, viết như một việc đã xảy ra. Nhận thì sự thật vào sổ Ai biết gì; ai đã biết, ai chưa biết thì bạn ghi ở màn đó.'],

    /* Trình sửa chương */
    ed_ctx: ['Bối cảnh của chương',
      'Ngày của truyện, nơi chốn, không khí, tầng truyện và những ai có mặt trong chương. AI nhận phần này khi viết chương và khi sửa văn; máy kiểm tra xưng hô dựa vào danh sách người có mặt. Ngày 1 là ngày mở đầu truyện.'],
    ed_day_start: ['Ngày truyện bắt đầu',
      'Chương mở đầu vào ngày thứ mấy của truyện, ngày mở truyện là ngày 1. Để trống nếu chưa biết.'],
    ed_day_end: ['Ngày truyện kết thúc',
      'Chương kết thúc vào ngày thứ mấy. Chương diễn ra trong một ngày thì ghi cùng số với ô ngày bắt đầu.'],
    ed_place: ['Nơi chốn',
      'Nơi chính của chương. Chương đi qua nhiều nơi thì ghi nơi mở đầu; nơi của từng cảnh đã có trong dàn ý.'],
    ed_mood: ['Không khí',
      'Chương diễn ra ở chỗ riêng tư hay chốn trang trọng, đông người. AI nhận dòng này khi viết, để lời nói và cách xưng hô hợp chỗ. Để Chưa chọn nếu không rõ, hay chương có cả hai.'],
    ed_layer: ['Tầng truyện',
      'Chương kể truyện chính, hay một tầng khác lồng trong truyện: truyện lồng, đóng phim, trò chơi nhập vai, giấc mơ hoặc hồi tưởng. Chọn tầng khác Truyện chính thì AI nhận thêm một dòng nói rõ tầng ấy, để không lẫn với chuyện đang diễn ra.'],
    ed_cast: ['Nhân vật có mặt',
      'Những ai có mặt trong chương. AI nhận hồ sơ của họ khi viết, và máy kiểm tra xưng hô dựa vào danh sách này. Người đang ở thùng rác vẫn hiện tên kèm ghi chú, để bạn biết mà gỡ.'],
    ed_avoid: ['Danh sách tránh của sách',
      'Những cụm chữ bạn không muốn thấy trong sách này, kèm cách nói thay nếu có. Bước Sửa văn đọc danh sách này mỗi lần sửa và ưu tiên nó hơn các ví dụ chung. Bôi một đoạn trong chương rồi bấm "Thêm vào danh sách tránh" để ghi; mỗi sách giữ tối đa 12 cặp.'],
    ed_chron: ['Sổ truyện của chương',
      'Biên niên và các dòng sổ (tình trạng, quan hệ, ai biết gì) mà máy ghi từ chữ của chương này. Sửa tay chữ chương thì sổ vẫn theo bản cũ; bấm "Lưu lại biên niên" để máy đọc lại chữ bạn vừa sửa, lấy đó làm bản chính và ghi sổ theo. Chỉ chương mới nhất mới lưu lại biên niên được.'],
    ed_pack: ['AI sẽ nhận gì',
      'Nguyên văn những phần app gửi cho AI ở một bước của chương này: mỗi phần bao nhiêu ký tự, phần nào bị cắt bớt cho vừa trần. Gói dựng từ dữ liệu đã lưu, nên vừa sửa chương hay bối cảnh thì bấm Lưu trước.'],
    ed_pack_step: ['Ở bước',
      'Mỗi bước của lượt viết nhận một gói khác nhau. Bước Chuẩn bị cảnh và Viết chương chỉ xem được khi chương đã có dàn ý được duyệt.'],
    ed_pack_cap: ['Trần ký tự',
      'Số ký tự tối đa app gửi cho AI ở bước này, đặt ở Thiết lập. Phần nào vượt thì bị cắt bớt theo thứ tự đã định; phần bắt buộc không bao giờ bị cắt.'],
    ed_live: ['Chữ đang hiện',
      'Chữ AI đang gửi về, hiện dần đúng như lúc nhận. Đây chỉ là bản xem; chương chỉ đổi khi bước Viết chương xong và đã qua kiểm tra. Rời màn này không làm dừng lượt viết.'],

    /* Trang đọc */
    rd_set: ['Chữ đọc',
      'Cỡ chữ, khoảng cách dòng, bề rộng trang đọc và cách hiện lời thoại. Chỉ lưu cho trình duyệt này, không đổi gì trong sách.'],
    rd_size: ['Cỡ chữ',
      'Từ 15 đến 24 px. Đổi ở đây chỉ áp cho trang đọc, không đổi chữ của trang viết.'],
    rd_lh: ['Khoảng cách dòng',
      'Khít đọc được nhiều chữ hơn trên một màn, Thoáng dễ theo dòng hơn khi đọc lâu.'],
    rd_width: ['Bề rộng trang',
      'Độ rộng của cột chữ. Cột hẹp thì mắt ít phải đưa xa; màn lớn mà thấy chữ dồn vào giữa thì chọn Rộng.'],

    /* Lần gọi AI */
    ai_page: ['Lần gọi AI',
      'Trang này chỉ để xem: mỗi lần app gọi AI, ở bước nào, mất bao lâu, tốn bao nhiêu token, kết thúc ra sao. Muốn chạy tiếp, dừng hay đổi model thì làm ở trang viết và Thiết lập.'],
    ai_tokens: ['Token',
      'Đơn vị AI dùng để đếm chữ; một chữ tiếng Việt thường tốn một đến hai token. Suy nghĩ là phần AI tự nghĩ trước khi trả lời. Bộ đệm là phần đầu vào AI đã nhớ từ lần trước, thường được tính rẻ hơn. Lần nào cổng AI không báo số thì ghi "chưa biết".'],

    /* ---- Lượt 3: các màn còn lại của trang Nhân vật, trang Kiểm tra ---- */
    /* Nhân vật theo chương */
    mx_page: ['Cách đọc bảng',
      'Mỗi hàng là một người, mỗi cột là một hồi. Số trong ô là số chương người đó có mặt trên số chương đã viết của hồi; dải vạch bên dưới là từng chương theo thứ tự, nên thấy ngay người đó vắng ở đoạn nào. Bảng lấy từ các cảnh mà bước Biên niên ghi cho chương đã viết và từ dàn ý của chương chưa viết; bảng chỉ để bạn xem, AI không nhận. Bấm tên hồi để xem từng chương, bấm tên người để xem dòng thời gian.'],
    mx_focus: ['Trọng tâm của hồi',
      'Ô có nền nhạt và vạch đậm bên trái là hồi mà người này được xếp trọng tâm. Người trọng tâm có mặt dưới bốn phần mười số chương đã viết của hồi, hoặc vắng mười chương liền tính tới chương mới nhất, thì ô có dấu nhắc; hồi mới viết dưới bốn chương thì chưa xét. Dấu nhắc chỉ để bạn biết, nếu đúng ý bạn thì cứ để vậy.'],

    /* Vai trong hồi */
    vh_page: ['Vai trong hồi',
      'Mỗi hồi chia người trong sách thành ba nhóm: trọng tâm, có thể xuất hiện, vắng mặt cả hồi; ai chưa xếp thì nằm ở "Chưa xếp". AI dùng danh sách này khi lập dàn ý từng chương của hồi, để biết hồi xoay quanh ai và nên gửi hồ sơ của ai. Hồi chưa có danh sách thì lúc lập dàn ý AI chỉ biết nhân vật chính và những người mới xuất hiện trong khoảng mười lăm chương gần đây. Kế hoạch hồi do AI soạn ở màn Cốt truyện cũng đề xuất danh sách này để bạn nhận.'],
    vh_focus: ['Trọng tâm',
      'Người mà hồi này xoay quanh. Khi lập dàn ý mỗi chương của hồi, AI nhận hồ sơ đầy đủ của những người này cùng người kể, kể cả khi họ đã vắng mặt nhiều chương. Bảng Cả dàn nhắc khi một người trọng tâm có mặt quá ít.'],
    vh_may: ['Có thể xuất hiện',
      'Người có thể ghé vào hồi. Khi lập dàn ý, AI chỉ nhận tên và tên gọi khác của họ, đủ để cho họ vào một cảnh khi cần, chứ không nhận hồ sơ. Dàn ý cho họ vào cảnh nào thì khi chuẩn bị và viết cảnh ấy, AI nhận thông tin của họ như mọi người có mặt.'],
    vh_absent: ['Vắng mặt cả hồi',
      'Người không xuất hiện trong hồi này, ví dụ đã đi xa hay đang nằm viện. Khi lập dàn ý, AI không nhận người này; nếu dàn ý vẫn đưa họ vào một cảnh thì app báo ở bước Duyệt dàn ý để bạn sửa. Người kể luôn có mặt nên không xếp vào nhóm này được.'],

    /* Xưng hô */
    xh_page: ['Xưng hô',
      'Cách từng người tự xưng và gọi người khác, mỗi chiều ghi riêng, vì cách người này gọi người kia thường khác chiều ngược lại. Khi viết, AI nhận cách xưng gọi của những người cùng có mặt, kèm cách khác và ghi chú cách dùng; máy kiểm tra báo khi lời thoại lệch bảng này. Bước Cập nhật sổ truyện cũng tự ghi cách gọi mới mà nó thấy trong chữ, dòng ấy có nhãn "AI ghi".'],
    xh_miss: ['Cặp thiếu một chiều',
      'Một người đã có cách gọi người kia mà chiều ngược lại chưa có. Khi viết lời thoại theo chiều còn thiếu, AI phải tự đoán cách gọi.'],
    xh_self: ['Tự xưng',
      'Người nói gọi chính mình là gì khi nói với người nghe, ví dụ "em", "cháu" hay "tôi". Ghi cách xưng thường ngày, tối đa 30 ký tự.'],
    xh_call: ['Gọi người kia',
      'Người nói gọi người nghe là gì, ví dụ "anh", "u" hay "bác". Ghi cách gọi thường ngày, tối đa 30 ký tự; cách gọi lúc khác ghi ở ô Cách gọi khác.'],
    xh_self_alt: ['Cách xưng khác',
      'Những cách tự xưng khác mà người nói đôi khi dùng với người này, cách nhau bằng dấu phẩy, ví dụ "tao, tớ". AI nhận cả danh sách này, và máy kiểm tra không coi là lệch khi lời thoại dùng một trong các cách ấy.'],
    xh_call_alt: ['Cách gọi khác',
      'Những cách khác mà người nói đôi khi gọi người này, cách nhau bằng dấu phẩy, ví dụ "ông, bác". AI nhận cả danh sách này, và máy kiểm tra không coi là lệch khi lời thoại dùng một trong các cách ấy.'],
    xh_note: ['Ghi chú cách dùng',
      'Ghi bằng lời lúc nào thì đổi cách xưng gọi. AI nhận ghi chú này cùng cách xưng gọi. Tối đa 400 ký tự.'],
    xh_day: ['Ngày truyện', 'Cách gọi mới có hiệu lực từ ngày này của truyện. Cảnh xảy ra từ ngày này trở đi thì AI dùng cách mới; cảnh trước ngày này, kể cả hồi tưởng, vẫn dùng cách cũ.'],
    xh_from: ['Bắt đầu từ',
      'Chương đầu tiên hai người gọi nhau theo cách này. Chọn "Từ đầu truyện" nếu họ gọi nhau như vậy ngay từ khi gặp.'],
    xh_reason: ['Lý do',
      'Vì sao cách gọi đổi. Phải có lý do mới lưu được, tối đa 200 ký tự; lý do hiện cạnh cách gọi để sau này bạn nhớ.'],

    /* Thùng rác */
    tr_page: ['Thùng rác',
      'Người bỏ vào đây rời khỏi danh sách nhân vật, và AI thôi nhận hồ sơ của họ khi viết; chữ các chương không đổi. Lấy lại thì người đó trở về như cũ, trừ màu lời thoại nếu màu ấy đã có người khác dùng. Xóa hẳn thì mất cả tình trạng, mục tiêu, quan hệ, xưng hô và lời thoại đã gán của người đó, không lấy lại được.'],

    /* Trang Kiểm tra */
    kt_page: ['Kiểm tra',
      'Mọi việc máy và AI làm với một chương sau khi viết, gom một chỗ để bạn xem: chỗ máy kiểm tra thấy trong chữ, thay đổi sổ truyện chờ bạn duyệt, những gì sổ đã tự ghi, và bản trước, bản sau của bước Sửa văn. Chọn chương ở cột trái.'],
    kt_rate: ['Mật độ lỗi văn',
      'Số chỗ máy dò thấy trên mỗi 1.000 chữ của bản đang dùng, tính riêng mức Ưu tiên sửa và mức Nên xem. Dùng để so các chương với nhau, hay so trước và sau khi sửa văn. Máy dò bằng luật, không dùng AI.'],
    kt_refine: ['Sửa văn',
      'AI viết lại cả chương cho bớt lỗi văn, giữ nguyên nội dung, có đọc danh sách tránh của sách. Bản sửa phải qua các cửa kiểm (độ dài, tên riêng và con số, số lời thoại, số lỗi văn); không qua thì chương giữ bản đang dùng. Bản đang dùng vẫn còn trong Phiên bản của chương. Chỉ chương có chữ mới nhất được cho AI sửa lại; chương cũ hơn thì sửa tay.'],
    kt_chs: ['Chương cần xem',
      'Mọi chương đã viết, kèm số việc còn mở ở mỗi chương. Lọc "Cần sửa lại" để chỉ thấy chương sửa văn chưa đạt hay còn chỗ Ưu tiên sửa. Chương chưa có chữ thì chưa có gì để kiểm tra.'],
    kt_batch: ['Nhận nhiều mục một lần',
      'Chọn những mục không phụ thuộc nhau rồi nhận cùng lúc; mỗi mục vẫn ghi một dòng riêng vào Sổ đã đổi. Người mới, hồ sơ soạn sẵn và gói cập nhật sổ luôn duyệt riêng, vì cần bạn quyết từng cái. Nhận nhầm thì hoàn tác cả lượt ở Sổ đã đổi.'],
    kt_ledger: ['Sổ đã đổi',
      'Mọi dòng sổ truyện đổi theo chương này: phần bước Cập nhật sổ truyện tự ghi sau khi viết, và phần bạn nhận ở Chờ duyệt. Hoàn tác được từng dòng hay cả một lượt nhận. Dòng nào đã đổi tiếp sau đó, do bạn sửa tay hay do sổ của chương sau ghi đè, thì không hoàn tác được nữa.'],
    kt_cmp: ['So hai bản',
      'Bản trước và bản sau bước Sửa văn đặt cạnh nhau theo từng đoạn; đoạn bị bỏ hay được thêm vẫn giữ hàng để hai bên không lệch. Trả lại một đoạn hay dùng lại cả bản trước thì app lưu thành một bản mới của chương, bản sửa văn vẫn còn trong Phiên bản. Ở đây không gọi AI.'],
    pd_bundle: ['Gói cập nhật sổ',
      'Khi bước Sửa văn chưa đạt, chương giữ bản nháp và bước Cập nhật sổ truyện không tự ghi vào sổ mà gom mọi thay đổi của chương thành một gói chờ bạn. Nhận thì sổ ghi cả gói một lần; bỏ thì sổ giữ như trước chương ấy, và AI viết chương sau theo sổ cũ. Gói chỉ nhận hoặc bỏ cả gói; muốn đổi một dòng thì nhận rồi hoàn tác dòng đó ở Sổ đã đổi.'],
    pd_keep_alias: ['Giữ tên làm tên gọi khác',
      'Khi gộp người mới vào người đã có, tích ô này thì cái tên AI vừa thấy trong chữ thành một tên gọi khác của người được gộp vào. AI và máy kiểm tra nhờ đó nhận ra người này khi chữ gọi bằng tên ấy. Không tích thì tên ấy bỏ đi cùng người mới.'],
    pd_edit: ['Sau khi nhận, sửa nếu cần',
      'Chữ trong ô sẽ ghi vào sổ khi bạn bấm "Lưu và nhận"; sửa thẳng trong ô. Sửa được đề xuất về hồ sơ, xưng hô và thẻ đôi. Bỏ chi tiết cần nhớ, đóng tuyến hay gói cập nhật sổ thì chỉ nhận hoặc bỏ qua.'],

    /* ---- Lượt 4a: Thế giới (Bối cảnh, Sổ thiết lập, Lịch sử sửa) và Biên niên ---- */
    /* Hồ sơ bối cảnh */
    pf_page: ['Hồ sơ bối cảnh',
      'Những lựa chọn cho cả cuốn: người trong truyện sống theo nếp nơi nào, vào thời nào, thế giới có sức mạnh khác thường không, truyện có điều gì đặc biệt, kể bằng ngôi nào. App đổi các lựa chọn này thành vài câu dặn gửi cho các bước Lập dàn ý, Chuẩn bị cảnh, Viết chương, Sửa văn và Chia chặng, để AI xưng hô và dùng từ cho hợp. Đổi một ô thì từ lần gọi AI sau, AI theo hồ sơ mới; chữ các chương đã viết không đổi.'],
    pf_culture: ['Con người và nếp sống',
      'Người trong truyện sống giống nơi nào: tên gọi, món ăn, phong tục, cách cư xử. Câu này hỏi nếp sống chứ không hỏi địa danh, nên một vùng đất bịa ra mà người ở đó sống theo lối Trung Hoa thì vẫn chọn Trung Hoa. App dựa vào đây để gợi ý xưng hô và dặn AI chọn từ. Lời văn thì luôn là tiếng Việt tự nhiên.'],
    pf_era: ['Thời',
      'Truyện diễn ra vào thời nào. Đây là bối cảnh, không phải thể loại: truyện tu tiên vẫn có thể diễn ra ở thời nay. Truyện Việt Nam không chọn được Cận đại. Truyện Việt Nam thời xưa là hư cấu: tên nước, triều đình, kinh thành đều do bạn đặt, không dùng triều đại hay nhân vật có thật.'],
    pf_law: ['Sức mạnh khác thường',
      'Thế giới của truyện có phép tắc lạ hay không. Truyện có hai loại sức mạnh thì chọn loại chi phối cả thế giới, loại kia ghi ở Sổ thiết lập. Phép tắc riêng của truyện, ví dụ tu luyện tới đâu thì làm được gì, cũng ghi ở đó.'],
    pf_elements: ['Điều đặc biệt',
      'Những điều làm truyện khác một truyện thường ở cùng bối cảnh. Chọn được nhiều. AI nhận thêm lời dặn riêng cho từng điều, ví dụ truyện có hệ thống thì AI viết thông báo trong ngoặc vuông; máy kiểm tra cũng bớt báo lỗi ở những chữ mà loại truyện ấy được phép dùng. Để trống thì app coi như không có.'],
    pf_pov: ['Ngôi kể',
      'Truyện kể bằng ngôi nào. Ngôi thứ nhất thì người kể xưng "tôi"; ngôi thứ ba theo một nhân vật thì truyện bám theo một người, người đọc chỉ biết những gì người ấy thấy và nghĩ. AI nhận ngôi kể khi lập dàn ý và khi chuẩn bị cảnh.'],
    pf_narr: ['Người kể',
      'Nhân vật mà truyện bám theo khi kể ở ngôi thứ nhất hay ngôi thứ ba theo một nhân vật; ngôi thứ hai không dùng ô này. AI nhận tên người này cùng với ngôi kể. App cũng dựa vào đây để nhận ra sự kiện song song, tức cảnh kể qua mắt người khác trong lúc người kể vắng mặt.'],
    pf_cal: ['Lịch',
      'Cách app ghi ngày của truyện. "Không lịch" chỉ đếm ngày truyện 1, 2, 3. "Dương lịch" thì mỗi ngày truyện đổi được ra thứ, ngày, tháng, năm thật, AI nhận cả ngày tháng ấy, và cần điền Ngày mở đầu. Đổi về "Không lịch" thì khi lưu, app bỏ ngày mở đầu và năm tự đặt.'],
    pf_day1: ['Ngày mở đầu',
      'Ngày xảy ra chương đầu tiên theo dương lịch, tính là ngày truyện 1, ví dụ 3/8/1971. Các ngày sau tính từ đây: ngày truyện 10 là 12/8/1971. Ngày 0 và số âm là những việc trước khi mở truyện. Ô này chỉ dùng khi Lịch là Dương lịch.'],
    pf_year: ['Năm tự đặt',
      'Năm của ngày mở đầu theo cách đếm riêng của truyện, ví dụ 3 nếu truyện mở đầu vào "năm Thiên Bảo thứ 3"; các năm sau app tự cộng tiếp. Điền ô này thì điền cả ô "Cách ghi năm"; để trống cả hai thì app dùng năm dương lịch. Thứ, ngày, tháng vẫn theo dương lịch.'],
    pf_year_tpl: ['Cách ghi năm',
      'Câu dùng để gọi năm, có đúng một chỗ {n} cho số năm, tối đa 60 ký tự, ví dụ "năm Thiên Bảo thứ {n}". Sang năm sau của truyện, app ghi "năm Thiên Bảo thứ 4".'],

    /* Điều luôn đúng */
    cn_page: ['Điều luôn đúng',
      'Những câu đúng suốt cả cuốn mà AI không được viết trái. Bước Lập dàn ý và bước Viết chương của mọi chương đều nhận danh sách này. Điều đánh dấu bí mật thì Lập dàn ý vẫn nhận để dàn ý đi đúng, còn Viết chương không nhận, để chữ không lỡ để lộ. Điều chỉ cần ở vài chương thì ghi vào Sổ thiết lập; mỗi điều tối đa 500 ký tự.'],

    /* Sổ thiết lập */
    lr_page: ['Sổ thiết lập',
      'Nơi ghi nơi chốn, nếp sống, đồ vật, phép tắc của truyện, mỗi điều một mục, xếp thành cây sâu tối đa năm tầng. Mục bật "Luôn đưa vào AI" được gửi ở mọi chương; mục tắt chỉ được gửi khi một cảnh cần tới. Bước Thiết kế nhân vật đọc cả sổ khi bạn dùng nó. Khi Biên niên thấy một nơi chốn mới trong chữ chương, app tự thêm một mục cho nơi đó, để tắt "Luôn đưa vào AI".'],
    lr_title: ['Tiêu đề',
      'Tên của mục. AI nhận tiêu đề cùng với nội dung, nên đặt đúng cái tên mà truyện dùng. Tối đa 200 ký tự.'],
    lr_content: ['Nội dung',
      'Những gì AI cần biết về mục này, viết như ghi chú cho chính mình, tối đa 10.000 ký tự. Mục bật "Luôn đưa vào AI" gửi nguyên nội dung ở mọi chương, nên viết gọn những điều cần giữ đúng. Với mục tắt, bước Lập dàn ý nhìn tên và câu đầu để biết cảnh nào cần, nên câu đầu nói rõ mục này về điều gì. Chuyện dài thì tách thành mục con.'],
    lr_parent: ['Mục cha',
      'Mục này nằm dưới mục nào, để bạn xếp cho dễ tìm. Bước Lập dàn ý và Viết chương không nhận cây mục, chỉ nhận từng mục riêng. Không chọn được chính mục này hay một mục con của nó làm mục cha.'],
    lr_tpl: ['Khuôn gợi ý',
      'Chèn sẵn vài câu hỏi vào ô Nội dung để bạn điền tiếp, ví dụ với "Nơi chốn": ở đâu, trông thế nào, ai qua lại. Không dùng AI; câu nào không cần thì xóa đi.'],
    lr_ai: ['Luôn đưa vào AI',
      'Bật thì AI nhận mục này ở mọi chương. Tắt thì AI chỉ nhận khi một cảnh cần tới; bạn xem và đổi được ở màn Duyệt dàn ý. Nên bật cho điều phải đúng ở mọi chương, còn chi tiết về một nơi, một phép tắc hay một bậc sức mạnh thì để tắt.'],
    lr_secret: ['Bí mật của tác giả',
      'Bật cho điều chưa được lộ trên trang. Bước Viết chương không nhận mục bí mật, để chữ không lỡ để lộ. Bước Lập dàn ý vẫn nhận nếu mục bật "Luôn đưa vào AI", để dàn ý đi đúng hướng. Mục bí mật mà tắt "Luôn đưa vào AI" thì cả hai bước đều không nhận.'],

    /* Lịch sử sửa thế giới */
    hs_page: ['Lịch sử sửa',
      'Mỗi lần bạn sửa hồ sơ bối cảnh, một điều luôn đúng hay một mục Sổ thiết lập, app giữ bản trước và bản sau, kể cả lúc bỏ vào thùng rác và lấy lại. Bấm vào một dòng để so hai bản, rồi "Khôi phục bản trước" nếu muốn quay lại; lần khôi phục cũng được ghi, nên luôn đổi ngược được. Nơi chốn do Biên niên tự thêm thì xem và hoàn tác ở trang Kiểm tra, thẻ Sổ đã đổi.'],

    /* Biên niên */
    bn_page: ['Biên niên',
      'Những việc đã xảy ra trong truyện, xếp theo ngày truyện. Sau mỗi chương, bước Biên niên đọc chữ và ghi các việc của chương; bạn thêm, sửa, ghim hay bỏ được từng việc. Trước khi viết chương mới, bước Chuẩn bị cảnh chọn từ đây những việc liên quan tới cảnh sắp viết (người có mặt, việc gần, việc quan trọng, việc đã ghim) để nhắc bước Viết chương, nhờ vậy chữ không viết trái việc cũ.'],
    bn_bound: ['Ranh giới của chương',
      'Ba điều chương sắp viết nên giữ: chương trước dừng ở đâu để chương này đón tiếp, kế hoạch của hồi định gì cho chặng này, và điều chưa được để xảy ra theo luật của mạch ngầm. Thẻ này để bạn xem trước khi lập dàn ý; app lấy từ chương trước, kế hoạch hồi và mạch ngầm, không gọi AI.'],
    bn_mark: ['Mốc lịch',
      'Gắn một cái tên cho một ngày truyện, ví dụ "Tết", để dễ tìm; AI nhận tên mốc đi kèm ngày ấy. Mỗi ngày chỉ có một mốc, nhãn tối đa 100 ký tự.'],
    bn_what: ['Việc gì đã xảy ra',
      'Một câu kể việc đã xảy ra, ghi kèm nơi chốn nếu cần. Viết như một dòng sổ, không cần câu văn hay; tối đa 3.000 ký tự.'],
    bn_day: ['Ngày truyện',
      'Việc xảy ra vào ngày thứ mấy của truyện. Ngày 1 là ngày mở đầu; 0 và số âm là trước khi mở truyện. Không biết ngày thì để trống ô này và chọn độ chắc "Không rõ".'],
    bn_sure: ['Độ chắc của ngày',
      '"Chắc chắn" khi chữ nói rõ ngày; "Khoảng" khi chỉ đoán được, ví dụ "dăm hôm sau"; "Không rõ" khi không đoán được, lúc ấy để trống ô Ngày truyện. Việc không rõ ngày vẫn được dùng, xếp theo chương của nó.'],
    bn_part: ['Buổi',
      'Việc xảy ra vào buổi nào trong ngày. App dùng buổi để xếp các việc cùng ngày cho đúng thứ tự, và để AI nói "tối qua", "sáng nay" cho khớp. Không rõ thì để "Chưa rõ".'],
    bn_chapter: ['Chương',
      'Việc này xảy ra trong chương nào. Việc không gắn chương là việc bạn tự ghi thêm, hoặc việc ngoài trang. Việc gắn với chương đang ở thùng rác thì AI không dùng, cho tới khi chương được lấy lại.'],
    bn_imp: ['Mức quan trọng',
      'Bước Biên niên tự đặt mức cho mỗi việc; bạn đổi thì dòng ghi thêm "do bạn đặt". Việc quan trọng được ưu tiên khi bước Chuẩn bị cảnh chọn việc cũ để nhắc. Việc phụ lâu không được dùng tới (mặc định 20 chương) thì tạm quên, nhưng cảnh nào nhắc tới thì vẫn tìm lại được.'],
    bn_pin: ['Ghim',
      'Việc đã ghim không bị tạm quên, không bị gộp vào tóm tắt hồi, và được cộng điểm khi bước Chuẩn bị cảnh chọn việc cũ để nhắc. Ghim cho việc phải nhớ suốt truyện.'],
    bn_who: ['Nhân vật liên quan',
      'Những người có mặt hay dự phần trong việc này. Khi một cảnh sau có những người này, bước Chuẩn bị cảnh dễ chọn việc này để nhắc; người có mặt ở cảnh mà không có trong việc thì được nhắc là chưa hay biết.'],
    bn_spy: ['Người biết lén',
      'Người nghe lén hay thấy lén việc này mà không có mặt trong việc. Khi bước Chuẩn bị cảnh nhắc việc này, người biết lén được tính là đã biết, không bị nhắc như người chưa hay. Không chọn người đã có trong "Nhân vật liên quan".'],
    bn_offstage: ['Việc ngoài trang',
      'Việc có thật trong truyện nhưng không viết ra trên trang. Việc ngoài trang không gắn chương và phải gắn một mục mạch ngầm, để AI biết việc ấy nằm sau mục nào. Bật lên thì ô Chương bỏ trống và hộp hiện ô chọn mục.'],
    bn_fs_link: ['Gắn với mục mạch ngầm',
      'Mục mạch ngầm mà việc ngoài trang này nằm sau. Chọn được một phục bút, hoặc một bí mật hay hiểu lầm ở màn Ai biết gì. Việc ngoài trang phải gắn đúng một mục.'],

    /* ---- Lượt 4b: Cốt truyện (Arc và hồi, Tuyến truyện, Mạch ngầm, Ai biết gì) ---- */
    /* Arc và hồi */
    ah_arc: ['Arc',
      'Một chặng lớn của truyện gồm nhiều hồi. Bước Lập dàn ý nhận tên và mục đích của arc đang viết. Arc đóng được khi mọi hồi trong đó đã đóng; đóng xong, bấm "Gộp arc" để AI tóm lại cả arc cho các arc sau đọc.'],
    ah_name: ['Tên',
      'Tên ngắn để bạn và AI nhận ra arc hay hồi này; bước Lập dàn ý nhận tên ở mọi chương của hồi. Để trống thì app gọi theo số thứ tự, ví dụ "Hồi 2". Tối đa 200 ký tự.'],
    ah_sofar: ['Tóm tắt tới nay',
      'Hai đoạn tóm tắt AI viết lại khi gộp. "Arc tới nay" tóm các hồi đã gộp của arc đang viết, viết lại mỗi lần bạn gộp một hồi; "Toàn truyện tới nay" tóm các arc đã xong, viết lại mỗi lần gộp một arc. Bước Lập dàn ý đọc cả hai trước khi lập dàn ý từng chương, để biết truyện đã đi tới đâu mà không phải đọc lại từng chương.'],
    ah_sum: ['Tóm tắt hồi',
      'Bản tóm tắt AI viết khi bạn bấm "Gộp hồi" sau khi đóng hồi. Viết các chương sau, bước Lập dàn ý đọc tóm tắt của hồi vừa đóng thay cho chữ từng chương. Nếu tóm tắt một chương của hồi đổi sau lần gộp (thường vì chương được sửa rồi lưu lại biên niên), dòng hồi báo "Cần gộp lại".'],
    ah_aim: ['Mục đích',
      'Hồi này có mặt để làm gì cho cả truyện, một hai câu là đủ. Bước Lập dàn ý nhận mục đích ở mọi chương của hồi; bước Chia chặng và bước Gộp hồi cũng đọc.'],
    ah_open: ['Mở đầu ở tình thế',
      'Lúc hồi bắt đầu, mọi thứ đang ra sao. Ô này để bạn tự định hướng: AI không nhận ô này của hồi. Ô cùng tên của arc thì bước Chia chặng có đọc khi chia arc thành hồi.'],
    ah_end: ['Kết ở tình thế',
      'Lúc hồi kết thúc, mọi thứ phải đã đổi thành ra sao. Bước Chia chặng dựa vào đây để chia hồi thành chặng, và bước Gộp hồi đối chiếu với chữ khi tóm lại hồi. Bước Lập dàn ý cũng nhận ô này ở mọi chương của hồi, để đi dần tới đó và biết lúc nào nên khép hồi. Đổi phần kết thì nhớ xem lại các chặng.'],
    ah_turn: ['Điểm ngoặt',
      'Việc làm hồi rẽ hướng. Bước Lập dàn ý nhận điểm ngoặt ở mọi chương của hồi, nên AI biết hồi đang dồn về đâu.'],
    ah_stage: ['Chặng',
      'Các bước nhỏ trong một hồi, mỗi dòng một chặng, xếp theo thứ tự. Bước Lập dàn ý nhận cả danh sách chặng cùng vị trí của chương trong hồi (chương thứ mấy trên số chương dự kiến), để biết chương sắp viết nên ở chặng nào. Sửa kế hoạch hồi thì chặng dựa trên phần cũ được đánh dấu "Cần xem lại"; app không tự viết lại chặng nào. Ghi số chương ở đầu dòng, ví dụ "Chặng 1 (3 chương): …", thì app biết chặng nào ứng với chương nào.'],
    ah_count: ['Số chương dự kiến',
      'Hồi định dài bao nhiêu chương. Bước Lập dàn ý nhận "chương này là chương thứ mấy trên khoảng bao nhiêu chương của hồi" để liệu nhịp. Để trống thì app coi như 15 chương. Hồi đã đủ số chương này mà chưa đóng thì dòng hồi nhắc bạn xem lại, rồi nhắc lại sau mỗi 5 chương.'],
    ah_cast: ['Vai trong hồi',
      'Ai là trọng tâm, ai có thể xuất hiện, ai vắng mặt cả hồi. Bước Lập dàn ý dùng danh sách này: người trọng tâm nhận hồ sơ đầy đủ, người có thể xuất hiện chỉ nhận tên, người vắng mặt không được đưa vào cảnh. Sửa ở màn Cả dàn của khu Nhân vật.'],
    ah_major: ['Mạch ngầm chính của hồi',
      'Những mục mạch ngầm mức Chính gắn với hồi này, thường do bạn nhận từ đề xuất của AI cho hồi. App đếm số mục đã giải để gợi ý đóng hồi: giải được từ bốn phần năm số mục trở lên thì dòng hồi báo "có thể đóng hồi". Mục chạy qua nhiều hồi không tính vào đây.'],
    ah_prop: ['Đề xuất của AI',
      'Bấm "AI chia chặng" thì bước Chia chặng đọc kế hoạch hồi, tóm tắt các hồi trước và sổ truyện rồi đề xuất: các chặng, danh sách vai, mạch ngầm chính nên mở hay nên giải trong hồi, mục cũ không còn hợp, và chỗ nên sửa trong kế hoạch hồi. Chưa có gì được ghi cho tới khi bạn bấm Nhận ở từng phần. Nhận các chặng thì toàn bộ chặng đang có được thay.'],
    ah_sync: ['Đổi số chương dự kiến',
      'Đổi số này chỉ đổi con số app và AI dùng để biết chương đang ở đâu trong hồi. Không chương nào bị tạo hay xóa: chương thật vẫn được tạo khi bạn viết, chương đã có chữ giữ nguyên.'],
    ah_split_arc: ['Đề xuất chia hồi',
      'Bấm "AI chia hồi" ở một arc thì bước Chia chặng đề xuất các hồi cho arc, mỗi hồi có tên, số chương dự kiến, mục đích, phần kết, điểm ngoặt, các chặng và danh sách vai, kèm tuyến và mạch ngầm nên khép trong arc. Nhận hồi nào thì app tạo hồi ấy ở trạng thái Dự định; mạch ngầm của một hồi chỉ nhận được sau khi đã nhận hồi đó.'],
    ah_nlf: ['Không còn hợp',
      'Mục mạch ngầm đang mở mà AI thấy không còn hợp với kế hoạch hồi, kèm lý do. "Bỏ mục này" chuyển mục sang Đã bỏ, AI thôi nhận; mở lại được ở nhóm cuối của màn Mạch ngầm. "Giữ lại" thì mục không đổi.'],
    ah_revise: ['Đề xuất sửa hồi',
      'AI đề xuất sửa một ô trong kế hoạch hồi (mục đích, phần kết hay điểm ngoặt), kèm chữ đang có, lý do và chỗ dựa. Nhận thì ô được thay như khi bạn tự sửa kế hoạch hồi, nên chặng dựa trên phần cũ cũng được đánh dấu "Cần xem lại".'],

    /* Tuyến truyện */
    th_watch: ['Cần để ý',
      'Tuyến đang viết mà lâu không tiến, hoặc đã quá chương đóng bạn định mà chưa xong. "Không tiến" là dàn ý các chương gần đây không nhắc tới tuyến: tuyến chính quá 8 chương (truyện có mật độ "Dồn dập" là 4, "Đời thường" là 12; chọn ở Thiết lập), tuyến phụ quá 40 chương. Khi tuyến chính đứng yên như vậy, bước Lập dàn ý được dặn đẩy tuyến ở chương sắp viết.'],
    th_title: ['Tiêu đề',
      'Tên ngắn để bạn và AI nhận ra tuyến. Tối đa 200 ký tự.'],
    th_parent: ['Tuyến cha',
      'Tuyến này là một nhánh của tuyến nào. Để trống nếu là tuyến gốc. Cây tuyến sâu tối đa 5 tầng; bỏ tuyến cha vào thùng rác thì các tuyến con đi theo.'],
    th_state: ['Trạng thái',
      '"Dự định" là tuyến chưa lên trang: AI vẫn nhận tuyến kèm chữ "dự định", và khi dàn ý đầu tiên nhắc tới tuyến thì app tự chuyển sang "Đang viết". "Đang viết" thì bước Lập dàn ý nhận tuyến ở mọi chương. "Tạm gác" và "Đã xong" thì AI thôi nhận tuyến; mở lại được bất cứ lúc nào.'],
    th_lvl: ['Mức',
      'Tuyến chính là xương sống của truyện, tuyến phụ đi kèm. Tuyến chính đứng yên lâu thì bước Lập dàn ý được dặn đẩy tuyến; tuyến phụ chỉ được nhắc là đã lâu chưa tiến. Nên giữ không quá 3 tuyến chính và 8 tuyến phụ đang viết cùng lúc; quá thì app báo.'],
    th_weight: ['Độ nặng',
      'Tuyến này hệ trọng tới đâu với người trong truyện: thấp, vừa hay cao. AI nhận độ nặng kèm tên tuyến để liệu cách viết. Độ nặng không đổi lúc app báo tuyến đứng yên; việc đó theo Mức.'],
    th_open: ['Chương mở',
      'Chương tuyến bắt đầu lên trang. Để trống thì app tự ghi chương đầu tiên có dàn ý nhắc tới tuyến.'],
    th_close: ['Chương đóng',
      'Chương bạn định khép tuyến. Quá chương này mà tuyến vẫn đang viết thì tuyến vào nhóm "Cần để ý". Để trống nếu chưa định.'],
    th_q: ['Câu hỏi của tuyến',
      'Câu hỏi người đọc mang theo suốt tuyến. Bước Lập dàn ý nhận câu hỏi kèm tuyến; tuyến khép khi câu hỏi có lời đáp. Tối đa 1.000 ký tự.'],
    th_content: ['Nội dung',
      'Tuyến này kể chuyện gì, đã tới đâu, định đi về đâu. Bước Lập dàn ý nhận nội dung kèm tên tuyến ở mọi chương, nên viết gọn vài câu. Tối đa 10.000 ký tự.'],
    th_strip: ['Tuyến tiến ở chương nào',
      'Mỗi vạch là một chương của sách: vạch cao là chương có dàn ý nhắc tới tuyến, hoặc là chương gần nhất mà tuyến có tiến; vạch sát đáy là chương đã viết mà không thuộc hai loại ấy; chương chưa viết để trống. Vạch mảnh dọc ngăn các hồi. Truyện dài mấy trăm chương thì dải vạch vẫn vừa một hàng.'],

    /* Mạch ngầm */
    mn_kind: ['Các loại mạch ngầm',
      'Phục bút là chi tiết cài trước, giải sau. Câu hỏi và hậu quả là câu hỏi để ngỏ, hoặc hậu quả phải hiện ra trên trang. Hai loại này bạn thêm ở đây. Bí mật và Hiểu lầm là sự thật ở màn Ai biết gì (có người giấu, có người tin sai): chúng hiện ở đây để bạn xem mọi mạch ngầm một chỗ, còn sửa thì ở Ai biết gì.'],
    mn_type: ['Loại',
      'Phục bút cho chi tiết cài trước rồi giải sau. Câu hỏi mở cho điều người đọc muốn biết. Hậu quả phải thấy cho việc đã xảy ra mà hậu quả phải hiện ra trên trang. Bí mật hay hiểu lầm thì thêm ở màn Ai biết gì.'],
    mn_name: ['Tên gọi',
      'Tên để bạn và AI nhận ra mục, viết sao cho không lộ lời giải. Khi mục chưa tới lúc được giải, AI chỉ nhận tên gọi này.'],
    mn_truth: ['Nội dung thật',
      'Điều thật đằng sau mục này. Bước Lập dàn ý chỉ nhận nội dung thật khi mục đã tới lúc được giải (qua cổng và đủ luật nuôi); trước đó chỉ nhận tên gọi kèm lời dặn "chưa được giải". Bước Chuẩn bị cảnh đưa tên các mục chưa giải vào danh sách điều chưa được lộ của từng cảnh.'],
    mn_answer: ['Lời giải dự kiến',
      'Bạn định giải ra sao, ở đâu. Bước Lập dàn ý nhận cùng nội dung thật khi mục đã tới lúc giải. Không bắt buộc; nhưng mục phụ do AI thêm mà không có lời giải dự kiến thì app tự bỏ khi 60 chương không được nhắc.'],
    mn_bearer: ['Người mang hậu quả',
      'Người sẽ chịu khi mục được giải. Bước Lập dàn ý nhận tên người này kèm mục, để giữ mục gắn với người đó.'],
    mn_fact: ['Nối với sự thật',
      'Mục này gắn với một sự thật ở màn Ai biết gì, để xem ngay ai đang biết, ai đang ngờ, ai tin sai. Chọn khi sửa mục; mỗi mục nối được một sự thật.'],
    mn_lvl: ['Mức',
      'Mục chính được theo sát hơn: mặc định cần gieo ít nhất 3 lần, nuôi ít nhất 8 chương mới được giải, và nên nhắc lại mỗi 15 chương. Mục phụ: gieo 1 lần, nuôi 2 chương, nhắc mỗi 30 chương. Nên giữ không quá 5 mục chính đang mở.'],
    mn_check: ['Bạn đặt và trên trang',
      'Cột trái là luật bạn đặt cho mục, hoặc mặc định theo mức; cột phải là app đếm trên các chương đã viết, không dùng AI. Chỉ lần gợi có câu trích mới được tính là một lần gieo. Mục chưa đủ luật nuôi thì AI chưa được giải, kể cả khi đã sắp tới hạn.'],
    mn_touch: ['Lần chạm trên trang',
      'Mỗi lần mục được đưa lên trang: gợi, nhắc, giải một phần hay giải, ở chương nào, bằng cách nào, kèm câu trích. App ghi từ dàn ý đã duyệt và từ bước Cập nhật sổ truyện sau mỗi chương; bạn ghi thêm hay xóa được. Ghi một lần "Giải" thì mục chuyển sang Đã giải.'],
    mn_gate: ['Không giải trước chương',
      'Trước chương này, AI chỉ nhận tên gọi của mục, không nhận nội dung thật, nên không giải được. Dùng cho điều phải giữ tới một lúc nhất định.'],
    mn_due: ['Nên giải trước chương',
      'Hạn bạn định cho mục. Còn 2 chương tới hạn thì mục báo "sắp tới hạn", quá hạn thì báo "ưu tiên sửa"; còn 5 chương thì bước Lập dàn ý được nhắc là nên giải sớm. Mục chính gieo lần đầu cách hạn dưới 5 chương thì app nhắc, vì người đọc khó kịp nhớ.'],
    mn_every: ['Nhắc mỗi mấy chương',
      'Bao lâu thì nên nhắc lại một lần để người đọc không quên. Quá số chương này kể từ lần chạm gần nhất thì mục vào nhóm "Cần để ý ngay" và bước Lập dàn ý được dặn nhắc. Để trống thì theo mức: mục chính 15 chương, mục phụ 30.'],
    mn_min: ['Gieo ít nhất mấy lần',
      'Số lần gợi có câu trích cần có trước khi mục được giải. Để trống thì theo mức: mục chính 3 lần, mục phụ 1 lần.'],
    mn_feed: ['Nuôi ít nhất mấy chương',
      'Số chương tối thiểu tính từ lần gieo đầu tới lúc mục được giải. Để trống thì theo mức: mục chính 8 chương, mục phụ 2.'],
    mn_way: ['Cách gieo hoặc giải',
      'Chi tiết được đưa lên trang bằng cách nào, ví dụ một chi tiết lướt qua, lời một người thứ ba, một vật chứng. Bước Lập dàn ý nhận những cách đã dùng gần đây để đổi cách, khỏi lặp. Cách gieo dùng cho lần gợi và nhắc; cách giải dùng cho lần giải.'],
    mn_status: ['Trạng thái',
      '"Đang mở" là mục còn treo; "Giải một phần" là đã hé một phần. "Đã giải" và "Đã bỏ" là mục đã khép, AI thôi nhận. Ghi lần chạm "Giải" thì app tự chuyển mục sang Đã giải và ghi chương giải.'],
    mn_long: ['Chạy qua nhiều hồi',
      'Mục kéo dài qua nhiều hồi, ví dụ một bí ẩn của cả truyện. Mục này không tính vào số mạch ngầm chính của từng hồi khi app gợi ý đóng hồi. Nên giữ không quá 2 mục chạy qua nhiều hồi cùng lúc.'],
    mn_planted: ['Chương gieo',
      'Chương mục được gieo lần đầu. App tự ghi ở lần gợi đầu tiên; mục chưa có lần chạm nào thì app tính từ chương này khi xét mục đã lâu chưa nhắc.'],
    mn_resolved: ['Chương giải',
      'Chương mục được giải. App tự ghi khi có lần chạm "Giải"; bạn sửa được.'],
    mn_after_act: ['Không giải trước khi mở hồi',
      'Mục chỉ được giải khi hồi bạn chọn đã mở viết; hồi ấy còn Dự định thì AI chỉ nhận tên gọi của mục. Dùng khi chưa biết chính xác chương.'],
    tc_chapter: ['Ở chương',
      'Chương có lần chạm này. Câu trích, nếu ghi, phải có thật trong chữ của chương ấy.'],
    tc_act: ['Việc của lần chạm',
      '"Gợi" và "Nhắc" đưa mục lên trang mà chưa giải; chỉ lần gợi có câu trích mới được tính là một lần gieo. "Giải một phần" hé ra một phần, mục chuyển sang Giải một phần. "Giải" khép mục, mục chuyển sang Đã giải.'],
    tc_quote: ['Câu trong chương',
      'Chép đúng một câu trong chương. App kiểm tra câu có trong chữ chương rồi mới lưu. Không bắt buộc, tối đa 500 ký tự; nhưng lần gợi không có câu trích thì không được tính là một lần gieo.'],

    /* Ai biết gì */
    ab_page: ['Ai biết gì',
      'Mỗi sự thật kèm bảng ai biết, ai ngờ, ai tin sai. Bước Lập dàn ý nhận mọi sự thật cùng bảng này để cho từng người nói và làm đúng điều người đó biết; bước Chuẩn bị cảnh liệt kê cho từng cảnh những điều người điểm nhìn chưa biết. Bước Cập nhật sổ truyện tự ghi thêm khi chữ chương cho thấy có người vừa biết.'],
    ab_label: ['Tên gọi',
      'Tên ngắn để bạn và AI nhận ra sự thật, viết sao cho không lộ nội dung. Bước Lập dàn ý nhận tên gọi cùng nội dung; bước Chuẩn bị cảnh chỉ dùng tên gọi khi liệt kê điều người điểm nhìn chưa biết. Tối đa 200 ký tự.'],
    ab_truth: ['Nội dung thật',
      'Sự thật đầy đủ, như bạn biết. Bước Lập dàn ý nhận nội dung này kèm bảng ai biết. Tối đa 4.000 ký tự.'],
    ab_reader: ['Người đọc',
      'Người đọc được biết sự thật này từ chương nào. App tự ghi lần đầu bước Cập nhật sổ truyện thấy có người biết điều này qua một việc diễn ra trên trang, nên bạn không cần điền. Muốn người đọc biết trước nhân vật thì bật "Cho người đọc biết trước" khi sửa sự thật.'],
    ab_who: ['Ai biết',
      'Biết là biết đúng. Ngờ là nghi mà chưa chắc. Tin sai là tin một điều khác sự thật; điều người đó tin ghi ở cột cuối. Người không có trong bảng là chưa biết. Dòng do bước Cập nhật sổ truyện ghi sửa được như dòng bạn ghi.'],
    ab_day: ['Từ ngày truyện',
      'Người này biết từ ngày nào của truyện. Nếu dàn ý cho người này dựa vào điều này ở một cảnh trước ngày đó, máy kiểm tra dàn ý báo để bạn xem lại. Để trống thì coi như đã biết từ trước.'],
    kn_who: ['Người',
      'Chọn người cần ghi. Danh sách chỉ có những người chưa có dòng trong bảng; người đã có thì bấm Sửa ở dòng của họ.'],
    kn_level: ['Biết tới đâu',
      'Biết là biết đúng; Ngờ là nghi mà chưa chắc; Tin sai là tin một điều khác sự thật, khi đó phải ghi điều người đó tin. Muốn người này trở lại chưa biết thì bấm "Đặt về Chưa biết".'],
    kn_how: ['Cách biết',
      'Người này biết bằng cách nào: tận mắt, được kể, tự suy ra hay bị lừa. Khi cảnh có nhắc tới sự thật này, AI nhận cả cách biết để viết cho khớp, ví dụ người được kể thì không tả lại như người tận mắt. Không bắt buộc.'],
    kn_belief: ['Điều người đó tin',
      'Với mức Tin sai, ghi điều người này đang tin thay cho sự thật. Bước Lập dàn ý nhận câu này để lời và việc của người đó theo đúng điều họ tin. Bắt buộc khi chọn Tin sai, tối đa 1.000 ký tự.'],
    ab_secret: ['Bí mật',
      'Có người cố giấu điều này. Ở cảnh mà người điểm nhìn chưa biết, bước Chuẩn bị cảnh ghi kèm những người có mặt đang giữ bí mật, để AI viết họ né tránh cho đúng.'],
    ab_author_only: ['Chỉ tác giả thấy',
      'Điều chỉ bạn biết, chưa nhân vật nào biết. Bước Lập dàn ý vẫn nhận để không viết trái; bước Chuẩn bị cảnh luôn xếp điều này vào danh sách chưa được lộ ở mọi cảnh.'],
    ab_common: ['Ai cũng biết',
      'Điều mọi người trong truyện đều biết. Bật thì không cần ghi từng người vào bảng ai biết, và máy kiểm tra dàn ý không báo khi một người dựa vào điều này. Sự thật chuyển xuống nhóm cuối của màn.'],
    ab_reader_first: ['Cho người đọc biết trước',
      'Cho phép dàn ý để người đọc biết điều này qua một sự kiện song song (cảnh kể qua mắt người khác) trong khi nhân vật điểm nhìn vẫn chưa biết, để tạo hồi hộp.'],

    /* ---- Lượt 5a: Tủ sách, Sách mới, Đăng nhập, Bắt đầu, Cài đặt, Công cụ ---- */
    /* Tủ sách */
    sh_page: ['Tủ sách',
      'Mọi cuốn sách của bạn, mỗi cuốn là một hòn núi. Viết thêm chương thì núi cao lên, sang hồi mới thì có thêm một ngọn. Mỗi cuốn giữ riêng nhân vật, thế giới, cốt truyện và các chương. Số "chương có chữ" chỉ đếm chương đã có chính văn; chương mới có tên hay mới có dàn ý thì chưa tính. Dòng dưới mỗi cuốn nói việc đang chờ bạn ở sách đó, bấm nút bên dưới là tới đúng chỗ. Cuốn vừa sửa đứng đầu hàng.'],
    sh_pre: ['Đang thiết lập',
      'Những cuốn bạn đang cùng AI dựng ý tưởng, thế giới và nhân vật, chưa viết chương nào. Làm tiếp hôm khác cũng được. Khi bạn bấm vào viết, sách sang nhóm Đang viết.'],
    sh_trash: ['Thùng rác',
      'Sách bỏ vào thùng rác không hiện ở tủ sách nhưng còn nguyên mọi chương và sổ truyện. Lấy lại thì sách về tủ như cũ. Xóa hẳn thì sách mất khỏi app và không lấy lại được, trừ khi bạn khôi phục một bản sao lưu có sách đó.'],

    /* Thiết lập sách */
    cb_page: ['Thiết lập sách',
      'Bạn nói điều mình muốn viết, AI đưa ra hướng truyện, bối cảnh, nhân vật và kế hoạch phần đầu để bạn chọn và sửa. Làm dở lúc nào cũng được, app giữ lại để hôm khác làm tiếp.'],
    cb_idea: ['Ý tưởng của bạn',
      'Viết như đang kể cho bạn bè nghe, không cần đủ ý. Có thể là một câu, một người, một cảnh, một kiểu truyện bạn thích đọc. Điều không muốn có trong truyện cũng nên ghi.'],
    cb_ctx: ['Bối cảnh',
      'Câu nào bạn đã chọn thì AI theo đúng, không tự đổi. Câu nào để AI gợi ý thì AI sẽ chọn dựa trên phần bạn viết, và bạn vẫn đổi lại được.'],
    cb_ask: ['Nói thêm, hoặc trả lời theo ý riêng',
      'Chọn một ô rồi viết thêm vào đây cũng được, hoặc không chọn ô nào mà chỉ viết ý của bạn. AI đọc cả hai.'],
    cb_note: ['Thêm hoặc đổi',
      'AI đọc phần này cùng hướng bạn chọn. Đây cũng là chỗ để trộn hướng: ghi điều bạn thích ở hướng khác, hoặc chỗ bạn muốn làm khác đi.'],
    cb_name: ['Tên sách',
      'App lấy tạm tên của hướng bạn chọn. Sửa lúc nào cũng được, cả sau khi đã viết.'],
    cb_more: ['Xin ba hướng khác',
      'AI nhận lại ý tưởng, câu trả lời của bạn và các hướng đã đưa, để không đưa lại hướng cũ. Ba hướng lần trước vẫn xem lại và chọn được.'],
    cb_pow: ['Mức sức mạnh',
      'Tính cả võ công, phép thuật, hệ thống hay ký ức đời trước. "Có, không xếp bậc" là có người làm được điều khác thường nhưng truyện không chia cấp. Chọn "Không có" thì AI không tự thêm cảnh giới hay cấp bậc.'],
    cb_chk: ['AI nhớ lại, cần bạn kiểm tra',
      'Truyện dựa trên một tác phẩm có sẵn, hay một thời có thật, thì AI phải nhớ lại chi tiết và có thể nhớ nhầm. Các mục này không nằm trong nút nhận chung ở dưới cùng màn hình.'],
    cb_fact: ['Điều luôn đúng',
      'Những điều không bao giờ thay đổi trong truyện. AI đọc các điều này trước mỗi chương, nên chỉ giữ điều thật sự quan trọng.'],
    cb_lore: ['Các mục của thế giới',
      'Khi nhận, các mục này vào Sổ thiết lập của sách. Bấm vào từng dòng để đọc đủ. Sau này thêm, sửa, bỏ lúc nào cũng được.'],
    cb_who: ['Những người trong truyện',
      'Mới chỉ là những người cần có ở phần đầu. Người khác thêm dần khi truyện cần tới. Ai bạn nhận thì vào mục Nhân vật của sách.'],
    cb_prof: ['Hồ sơ nhân vật',
      'AI đọc hồ sơ này mỗi khi viết chương có người ấy, nên người ấy nghĩ và nói nhất quán. Nhân vật chính nên có; người khác lúc nào cần thì nhờ AI viết.'],
    cb_addr: ['Xưng hô',
      'Cách từng người tự xưng và gọi người kia. AI theo đúng bảng này khi viết lời thoại. Sau này hai người đổi cách gọi thì ghi thêm ở mục Nhân vật, kèm chương bắt đầu đổi.'],
    cb_pov: ['Ngôi kể',
      'Người kể đứng ở đâu trong truyện. Đổi giữa chừng được, nhưng các chương đã viết không tự đổi theo.'],
    cb_pace: ['Mật độ cốt truyện',
      'Mỗi chương có bao nhiêu phần là chuyện chính, bao nhiêu phần là đời sống của nhân vật. AI dựa vào đây khi lập dàn ý từng chương.'],
    cb_len: ['Độ dài chương',
      'Số từ AI nhắm tới cho mỗi chương, từ 500 đến 20.000. Chương thật thường dài hơn hay ngắn hơn một chút.'],
    cb_voice: ['Giọng kể',
      'Giọng của lời kể trong cả cuốn, tối đa 1.000 ký tự. Cách nói của từng nhân vật thì ghi ở hồ sơ của người ấy.'],
    cb_act: ['Phần đầu truyện',
      'App gọi phần này là hồi 1. Chỉ lập kế hoạch cho hồi 1 thôi; các hồi sau lập khi viết tới, dựa trên những gì truyện đã có.'],
    cb_stage: ['Chặng',
      'Mỗi chặng là vài chương nói về một chuyện. AI bám theo chặng đang viết để biết chương này cần đi tới đâu. Sửa được cả khi đang viết.'],
    cb_cast: ['Ai có mặt',
      'Người trọng tâm thì AI đọc hồ sơ đầy đủ ở mọi chương của phần này. Người có thể ghé vào thì chỉ đọc khi chương ấy có họ.'],
    cb_thread: ['Những điều đang giấu',
      'App gọi là mạch ngầm. Điều nào bạn chọn thì được ghi vào mục Cốt truyện, để AI nhớ gài chi tiết và nhớ giải ra sau này.'],

    /* Sách mới */
    wz_name: ['Tên sách',
      'Tên hiện ở tủ sách và ở đầu mọi màn của sách. Đây là ô duy nhất bắt buộc; đổi lại lúc nào cũng được ở menu ⋯ của sách trong tủ. Trùng tên một cuốn đã có thì app nhắc nhưng vẫn cho tạo.'],
    wz_desc: ['Giới thiệu ngắn',
      'Một hai câu giúp bạn nhận ra sách khi nhìn tủ sách. AI không đọc ô này khi lập dàn ý hay viết chương, nên điều AI cần biết thì ghi ở Thế giới hoặc trên thẻ nhân vật.'],
    wz_world: ['Bối cảnh',
      'Bốn câu về bối cảnh, ngôi kể và lịch của truyện. AI dựa vào đây để chọn cách xưng hô, đồ vật và phong tục; máy kiểm tra dựa vào đây để báo chữ lệch thời. Bỏ qua bước này thì các ô để trống, bạn điền sau ở Thế giới, mục Bối cảnh.'],
    wz_style: ['Cách viết',
      'Độ dài chương, mật độ cốt truyện và văn phong riêng của sách này. Ô nào để trống thì sách theo Thiết lập chung, và khi bạn đổi Thiết lập chung thì sách cũng đổi theo. Sửa lại lúc nào cũng được ở Thiết lập của sách.'],
    tl_len: ['Độ dài chương',
      'Số từ bước Viết chương nhắm tới cho mỗi chương, từ 500 đến 20.000. Đây là đích để AI liệu sức, không phải giới hạn: chương viết ra thường dài hay ngắn hơn một chút. Đổi số này không làm các chương đã viết dài ra hay ngắn đi.'],
    tl_density: ['Mật độ cốt truyện',
      'Mỗi chương nên có bao nhiêu chuyện xảy ra so với đời thường và chuyện riêng của nhân vật. "Đời thường" cho phép có chương không có biến cố nào; "Dồn dập" thì gần như chương nào cũng đẩy cốt truyện đi. Bước Lập dàn ý và Chia chặng nhận lựa chọn này, và máy kiểm tra dàn ý dựa vào nó để báo khi dàn ý lệch nhịp.'],
    tl_style: ['Văn phong',
      'Giọng lời kể của cả cuốn, tối đa 1.000 ký tự. Bước Viết chương và Sửa văn nhận ô này ở mọi chương. Cách nói riêng của từng nhân vật thì ghi trên thẻ nhân vật. Ví dụ: kể chậm, câu ngắn, ít tính từ.'],

    /* Đăng nhập */
    dn_pw: ['Mật khẩu',
      'Mật khẩu bạn tạo lần đầu mở app. Đăng nhập xong, trình duyệt này nhớ bạn trong 30 ngày. Sai 8 lần trong 10 phút thì app tạm khóa đăng nhập 10 phút.'],
    dn_new: ['Mật khẩu mới',
      'Ít nhất 8 ký tự. Mật khẩu giữ sách của bạn khi người khác dùng chung máy hay mở app qua mạng. Quên thì đặt lại được bằng một lệnh trong thư mục app, sách không mất.'],
    dn_new2: ['Nhập lại mật khẩu',
      'Gõ lại đúng mật khẩu ở ô trên để chắc bạn không gõ nhầm.'],

    /* Bắt đầu */
    st_page: ['Bắt đầu',
      'Ba việc để viết được chương đầu tiên: kết nối AI, tạo sách, chuẩn bị chương 1. Trang này tự hiện khi bạn mở app mà chưa có sách nào, và thôi hiện khi đã có sách đầu tiên. Chưa kết nối AI thì vẫn tạo sách và viết tay được.'],

    /* Cài đặt */
    cd_page: ['Cài đặt',
      'Những gì dùng chung cho cả app: kết nối AI, phông, thông báo, mật khẩu. Cách viết, model của từng vai và bộ luật của từng sách nằm ở Thiết lập.'],
    cd_provider: ['Kết nối AI',
      'Nơi app gửi yêu cầu tới AI: một nhà cung cấp (địa chỉ và khóa API) cùng các model của nhà cung cấp đó. Khóa API lưu trong tệp cấu hình trên máy chạy app, chỉ gửi tới chính nhà cung cấp, và được che khi hiện.'],
    cd_kind: ['Nhà cung cấp',
      'Chọn Google Gemini thì app điền sẵn địa chỉ. Nhà cung cấp khác dùng được nếu họ nhận kiểu gọi giống OpenAI; chọn "Nhà cung cấp khác" rồi dán địa chỉ họ ghi ở trang hướng dẫn.'],
    cd_name: ['Tên gọi',
      'Tên để bạn nhận ra nhà cung cấp trong danh sách model. Không ảnh hưởng gì tới kết nối.'],
    cd_url: ['Địa chỉ',
      'Địa chỉ gốc của API, lấy ở trang hướng dẫn của nhà cung cấp, thường kết thúc bằng "/v1" hoặc "/openai". Sai một ký tự là app không gọi được, nên dán nguyên văn rồi thử kết nối.'],
    cd_key: ['Khóa API',
      'Chuỗi bí mật nhà cung cấp cấp cho bạn, dùng để tính tiền và giới hạn lượt gọi. Đã lưu thì ô để trống và chỉ hiện mấy ký tự cuối; dán vào khi muốn đổi khóa, để trống thì giữ khóa cũ.'],
    cd_model: ['Model',
      'Model app dùng để gọi AI. Chọn trong danh sách nhà cung cấp gửi về, hoặc gõ đúng tên như họ ghi, ví dụ gemini-2.5-flash. Model này thành model mặc định; muốn thêm model khác thì vào Cài đặt.'],
    cd_models: ['Model',
      'Các model app được dùng, mỗi model thuộc một nhà cung cấp. Ở Thiết lập, mỗi vai AI chọn một model trong danh sách này, hoặc để trống để dùng model mặc định. Số chữ ra tối đa là giới hạn của model, tính bằng token, ghi đúng như nhà cung cấp công bố.'],
    cd_default: ['Model mặc định',
      'Model cho mọi vai không chọn model riêng ở Thiết lập. Đổi model này thì các vai đó dùng model mới từ lần gọi AI sau.'],
    cd_theme: ['Phông',
      'Giấy dó là nền giấy sáng, Sơn mài là nền tối. "Theo máy" thì app đổi theo chế độ sáng hay tối của máy tính. Lựa chọn lưu trên trình duyệt này, nên mở app ở trình duyệt khác thì chọn lại.'],
    cd_motion: ['Hiệu ứng chuyển động',
      'Tắt thì app không chạy hiệu ứng trang trí, ví dụ dấu "đã lưu" đóng xuống; mọi chức năng vẫn như cũ và dấu vẫn hiện. Máy đã bật chế độ giảm chuyển động thì app tự tắt. Lựa chọn lưu trên trình duyệt này.'],
    cd_notify: ['Báo ra màn hình khi máy dừng chờ bạn',
      'Bật thì khi lượt viết dừng chờ bạn duyệt dàn ý hay dừng vì lỗi, máy tính hiện một thông báo dù bạn đang ở cửa sổ khác. Lần đầu bật, trình duyệt hỏi bạn có cho phép không.'],
    cd_pw_old: ['Mật khẩu cũ',
      'Mật khẩu bạn đang dùng để đăng nhập. Nhập sai cũng tính vào số lần sai như khi đăng nhập: sai 8 lần trong 10 phút thì app tạm khóa 10 phút.'],

    /* Công cụ */
    cc_backup: ['Sao lưu và khôi phục',
      'Mỗi bản sao lưu là một tệp chứa mọi sách, chương, sổ truyện, Thiết lập và mật khẩu đăng nhập. Kết nối AI ở Cài đặt nằm trong tệp cấu hình riêng nên không có trong bản sao lưu, trừ khi bạn bật "Kèm khóa API". Khôi phục thay toàn bộ dữ liệu hiện tại bằng bản đã chọn, sau khi app tự sao lưu bản hiện tại.'],
    cc_withkey: ['Kèm khóa API',
      'Bật thì bản sao lưu chứa thêm tệp cấu hình (nhà cung cấp, model, khóa API) để bạn chép sang máy khác. Khôi phục trong app không thay tệp cấu hình đang dùng, nên kết nối AI hiện tại giữ nguyên. Chỉ bật khi bạn cất bản sao lưu ở nơi người khác không mở được.'],
    cc_calls: ['Lần gọi AI của mọi sách',
      'Số lần app gọi AI trong 30 ngày qua theo từng sách, kể cả lần lỗi. Bấm Mở để xem từng lần gọi của sách đó: bước nào, model nào, mất bao lâu, bao nhiêu token.'],

    /* ---- Lượt 5b: Thiết lập (Sẵn sàng, Cách viết, Vai AI, Bộ luật máy, Danh sách tránh) ---- */
    tl_page: ['Thiết lập',
      'Cách app viết cho sách này: độ dài chương, văn phong, các bước máy tự làm, model của từng vai AI, bộ luật máy và danh sách tránh. "Thiết lập chung" là giá trị cho mọi sách; ô nào bạn đặt riêng cho một sách thì sách đó dùng giá trị riêng, các ô khác vẫn theo Thiết lập chung. Đổi ở đây có hiệu lực từ lần gọi AI sau; chương đã viết không đổi.'],
    rd_page: ['Sẵn sàng',
      'App xét xem sách đã đủ để viết chương sắp tới chưa, bằng mã, không gọi AI. Chỉ "Còn thiếu" mới làm lượt viết chưa chạy được, và hiện chỉ có một điều như vậy: chưa kết nối AI. "Nên làm sớm" không chặn nhưng giúp AI viết đúng hơn; "Chờ bạn" là việc đang đợi bạn quyết. Bấm một dòng để xem app xét thế nào và đi tới đúng chỗ sửa.'],
    tl_steps: ['Các bước máy tự làm',
      'Ba bước của lượt viết mà bạn bật hay tắt được cho từng sách: Sửa văn sau khi viết, Chuẩn bị cảnh, Cập nhật sổ truyện. Lập dàn ý, Viết chương và Biên niên luôn chạy. Đổi công tắc không làm lại các chương đã viết.'],
    tl_autorefine: ['Tự sửa văn sau khi viết',
      'Bật thì viết xong bản nháp, bước Sửa văn tự chạy theo những chỗ máy kiểm tra thấy rồi mới sang Biên niên. Tắt thì lượt viết giữ bản nháp; muốn sửa thì bấm Sửa văn ở trang Kiểm tra, việc này chỉ làm được với chương có chữ mới nhất.'],
    tl_refine_unit: ['Cách sửa văn',
      '"Viết lại cả chương": AI viết lại toàn bộ chương theo những chỗ máy kiểm tra thấy và danh sách tránh. "Vá từng chỗ": AI chỉ chỉ ra từng chỗ cần sửa, phần còn lại giữ nguyên từng chữ; cách này còn đang thử. Cách nào cũng tạo một phiên bản mới, bản trước vẫn nằm trong Phiên bản của chương.'],
    tl_brief: ['Chuẩn bị cảnh trước khi viết',
      'Bật thì trước bước Viết chương, vai Chuẩn bị cảnh đọc dàn ý đã duyệt cùng sổ truyện rồi soạn bản giao cho từng cảnh, chọn những gì vai Viết chương cần biết. Tắt thì app tự ghép bản giao bằng mã từ dàn ý, hồ sơ nhân vật và chuyện cũ liên quan, không gọi AI ở bước này, nên lượt viết bớt một lần gọi.'],
    tl_update: ['Cập nhật sổ truyện sau mỗi chương',
      'Bật thì sau Biên niên, AI ghi tình trạng, quan hệ, mục tiêu và ai biết gì của nhân vật sau chương; điều cần bạn quyết, như sửa hồ sơ hay xưng hô mới, vào Chờ duyệt. Tắt thì app vẫn ghi Biên niên, vẫn đánh dấu tuyến truyện tiến và lần chạm mạch ngầm bằng mã, còn sổ nhân vật chỉ đổi khi bạn sửa tay.'],
    rl_model: ['Model',
      'Model làm việc của vai này, chọn trong danh sách model ở Cài đặt. Để mặc định thì vai dùng model mặc định ở Cài đặt; ở Thiết lập của sách, để trống thì vai theo Thiết lập chung. Vai viết chữ dài như Viết chương và Sửa văn thường cần model mạnh hơn.'],
    rl_fallback: ['Model dự phòng',
      'Model để dùng khi lượt viết dừng vì lỗi ở bước của vai này, ví dụ khi model chính quá tải. App không tự đổi: trang viết hiện nút "Chạy tiếp bằng model dự phòng", và model này chỉ dùng cho lần chạy tiếp đó. Chỉ sáu vai của lượt viết có ô này; để "Không có" thì nút không hiện.'],
    rl_temp: ['Nhiệt độ',
      'Một số từ 0 đến 2. Thấp thì AI bám sát tài liệu, ít bịa; cao thì chữ đa dạng hơn nhưng dễ lạc ý. Để trống là theo model. Biên niên, Cập nhật sổ truyện và Gộp hồi mặc định 0,2 vì cần ghi đúng điều đã xảy ra.'],
    rl_out: ['Số chữ ra tối đa',
      'Giới hạn độ dài câu trả lời của vai này, tính bằng token. Để trống thì theo giới hạn của model ở Cài đặt; không đặt được cao hơn giới hạn đó. Đặt thấp quá thì câu trả lời có thể bị cắt giữa chừng, nhất là ở Viết chương.'],
    rl_think: ['Mức suy nghĩ',
      'Một số model nghĩ trước khi trả lời. Nghĩ nhiều thì chậm và tốn token hơn nhưng thường chắc hơn ở việc cần cân nhắc như lập dàn ý. "Theo model" là để model tự quyết.'],
    rl_budget: ['Ngân sách đầu vào',
      'Số ký tự tối đa app gửi cho vai này mỗi lần gọi, từ 1.000 đến 500.000. Vượt thì app cắt hay bỏ bớt phần ít quan trọng trước; trang Lần gọi AI của bước đó cho biết phần nào đã bị cắt hay bỏ. Số mặc định là mức tạm, chỉnh được.'],
    rl_extra: ['Lời dặn thêm cho vai này',
      'Ý riêng của bạn cho vai này, tối đa 4.000 ký tự. App gửi ô này ngay sau lời dặn gốc của vai, mỗi lần vai được gọi. Ví dụ cho vai Viết chương: lời thoại ngắn, không giải thích cảm xúc thay nhân vật.'],
    rl_notes: ['Ghi chú cho mọi vai',
      'Điều bạn muốn mọi vai AI cùng biết, tối đa 4.000 ký tự, gửi kèm lời dặn của cả chín vai mỗi lần gọi. Điều chỉ một vai cần thì ghi ở ô Lời dặn thêm của vai đó, cho các vai khác đỡ phải đọc.'],
    rl_testall: ['Thử mọi model',
      'App gửi một câu ngắn tới từng model các vai đang dùng, mỗi model một lần dù nhiều vai cùng dùng, rồi báo kết nối được không và trả lời sau bao lâu. Lần thử không đổi gì trong sách.'],
    lu_keys: ['Riêng của truyện này',
      'Ô cho những truyện mà một luật chung bắt nhầm chữ bạn cố ý viết. Mỗi sách đặt riêng; ở Thiết lập chung là giá trị cho các sách chưa đặt. Chỉ đổi khi chữ bị bắt đúng là chữ bạn muốn giữ.'],
    lu_ngke: ['Bắt lỗi người kể nhắc tới chính câu chuyện',
      'Mặc định máy báo các câu như "như đã kể", "câu chuyện của chúng ta", vì văn AI hay chêm những câu này. Tắt khi người kể trong truyện của bạn đúng là người đang kể chuyện, ví dụ một nhân vật viết hồi ký. Tắt thì máy không báo và vai Sửa văn không nhận những chỗ này.'],
    lu_list: ['Các luật',
      'Mỗi luật bắt một kiểu chữ hay gặp ở văn AI, chạy bằng mã mỗi lần chương được lưu. "Ưu tiên sửa" là lỗi rõ; "Nên xem" có thể đúng tùy văn cảnh. Dòng của mỗi luật ghi vai Sửa văn làm gì với chỗ đó. Tắt một luật thì máy không báo và vai Sửa văn không nhận chỗ đó nữa.'],
    lu_test: ['Thử bộ luật trên một đoạn',
      'Dán một đoạn bất kỳ để xem máy bắt những gì với các luật đang bật, trước khi quyết bật hay tắt luật. Không gọi AI, không ghi gì vào sách. Hai luật chỉ xét được trên cả chương (chương dừng giữa câu, chương ngắn bất thường) thì không chạy ở đây.'],
    av_page: ['Danh sách tránh',
      'Những chữ bạn không muốn thấy trong truyện, kèm chữ nên dùng thay nếu có. Chỉ vai Sửa văn đọc danh sách này, mỗi lần sửa văn một chương; vai Viết chương không nhận. Mỗi sách một danh sách riêng, tối đa 12 cặp để AI nhớ chắc.'],
    av_a: ['Tránh',
      'Chữ hay cụm từ cần tránh, gõ đúng như nó hiện trong văn, ví dụ "khẽ cười". Gõ một chữ đã có trong danh sách thì app không thêm dòng mới mà ghi chữ dùng thay và ghi chú mới vào dòng cũ.'],
    av_b: ['Dùng thay',
      'Chữ nên dùng thay. Để trống thì vai Sửa văn tự chọn cách viết khác hợp với câu.'],
    av_n: ['Ghi chú',
      'Vì sao tránh, hay khi nào thì được dùng. Vai Sửa văn đọc cả ghi chú này, nên một câu ngắn rõ ý là đủ.']
  },

  /* ------------------------------------------------------------------------
     TRẠNG THÁI, CHỖ TRỐNG, HỘP HỎI LẠI, THÔNG BÁO
     ------------------------------------------------------------------------ */
  messages: {
    /* Chung cho mọi ô sửa tại chỗ (dùng lại ở các màn khác) */
    counter: {title: '{k} / {cap} ký tự'},
    save_dirty: {title: 'Đang sửa {field}', body: 'Chữ chưa lưu. Bấm Lưu của mục đang sửa, hoặc Thôi để bỏ.'},
    save_failed: {title: 'Chưa lưu được {field}.', body: 'Chữ bạn gõ vẫn còn trong ô. Bấm Lưu lại; nếu vẫn không được, kiểm tra cửa sổ chạy app còn mở không.', button: 'Lưu lại'},
    clamp_more: {title: 'Xem thêm'},

    /* Danh sách nhân vật */
    char_list_empty: {title: 'Chưa có ai trong danh sách.'},
    char_list_search_none: {title: 'Không có ai tên giống "{q}".', body: 'Thử gõ ít chữ hơn, hoặc tìm theo tên gọi khác.'},
    char_count_badge: {title: '{k} đề xuất chờ xem'},
    char_trash_link: {title: 'Thùng rác ({k})'},

    /* Thẻ: chỗ trống */
    char_book_empty: {title: 'Sách này chưa có nhân vật', body: 'Thêm người đầu tiên bằng nút ở dòng Việc tiếp theo, hoặc viết chương đầu rồi để AI đề xuất những người xuất hiện trong chữ.'},
    char_now_empty: {title: 'Chưa có dòng tình trạng nào.', body: 'App tự thêm sau mỗi chương có nhân vật; bạn cũng thêm được bằng tay.'},
    char_field_empty: {title: 'Chưa ghi.', button: 'Viết mục này'},
    char_hist_empty: {title: 'Chưa có lần sửa nào', body: 'Khi thẻ đổi, do bạn sửa hay do nhận đề xuất, app giữ bản trước và bản sau ở đây.'},

    /* Thẻ: nhãn trên dòng */
    char_pinned_tag: {title: 'Đã ghim', body: 'Bạn đã ghim dòng này. Khi chuẩn bị cảnh có người này, app ưu tiên nhắc AI dòng này như chuyện vừa xảy ra, dù nó được ghi từ lâu. Bước Cập nhật sổ truyện vẫn sửa dòng này nếu chữ chương sau cho thấy khác.'},
    char_pin_action: {title: 'Ghim dòng này'},
    char_unpin_action: {title: 'Bỏ ghim'},
    char_by_ai_tag: {title: 'máy ghi sau chương {n}'},
    char_by_ai_open: {title: 'Xem ở Sổ đã đổi, chương {n}'},
    char_goal_since: {title: 'từ chương {n}'},

    /* Lịch sử sửa */
    hist_who_author: {title: 'Bạn sửa'},
    hist_who_accept: {title: 'Bạn nhận đề xuất của AI'},
    hist_who_create: {title: 'Bạn tạo nhân vật'},
    hist_who_restore: {title: 'Khôi phục bản trước'},
    hist_before_none: {title: 'Chưa có mục này'},
    hist_restored: {title: 'Đã khôi phục bản trước của {field}.', body: 'Bản vừa thay vẫn nằm trong Lịch sử sửa.', button: 'Hoàn tác'},

    /* Đề xuất của AI (ngăn kéo) */
    prop_regen_title: {title: 'Soạn lại đề xuất của chương {n}?', body: 'AI đọc lại chữ chương {n} cùng hồ sơ mới nhất của các nhân vật, rồi soạn lại mọi mục chờ duyệt của chương này, trừ người mới và hồ sơ soạn sẵn. Các dòng máy ghi sau chương {n} cũng được ghi lại theo lần đọc mới. Việc này dùng một lần gọi AI.', button: 'Soạn lại'},
    prop_regen_running: {title: 'AI đang soạn lại đề xuất của chương {n}…'},
    prop_regen_done: {title: 'Đã soạn lại đề xuất của chương {n}.', body: 'Các mục mới nằm ở Chờ duyệt của chương {n} và trên thẻ của từng người.'},
    prop_regen_locked: {title: 'Chỉ chương mới nhất mới soạn lại đề xuất được.', body: 'Đề xuất này của chương {n}, mà các chương sau đã viết dựa trên sổ hiện có. Nhận từng chỗ nếu bạn thấy đúng, hoặc bỏ qua.'},
    prop_drawer_intro: {title: 'Nhận chỗ nào thì thẻ đổi đúng chỗ đó. Bỏ qua thì thẻ giữ nguyên; chỗ đã nhận vẫn khôi phục được ở Lịch sử sửa.'},
    prop_before_none: {title: 'Chưa có mục này.'},
    prop_before_no_pair: {title: 'Hai người chưa có thẻ đôi.'},
    prop_why: {title: 'Vì sao:'},
    prop_stale: {title: 'Đề xuất này có thể đã cũ.', body: 'AI soạn lúc {time}, trước lần bạn sửa {field}. Vẫn nhận từng chỗ được nếu bạn thấy đúng, hoặc soạn lại để AI đọc bản mới.', button: 'Soạn lại đề xuất'},

    /* Sửa thông tin */
    info_dialog_title: {title: 'Thông tin của {name}'},
    color_taken: {title: 'Màu này {other} đang dùng.', body: 'Chọn một màu khác, hoặc đổi màu của {other} trước.'},
    color_full: {title: 'Sách đã dùng đủ tám màu.', body: 'Người này đọc bằng màu chữ thường cho tới khi có màu trống; bỏ màu của một người khác để lấy lại một màu.'},

    /* Thêm nhân vật */
    add_dialog_title: {title: 'Thêm nhân vật'},
    add_name_missing: {title: 'Chưa có tên.', body: 'Ghi tên gọi trong truyện trước khi tạo.'},
    add_dup: {title: 'Sách đã có {other}{desc}.', body: 'Tên Việt hay trùng. Nếu đây là người khác thì cứ tạo, rồi ghi thêm một cách gọi để AI phân biệt, ví dụ "chị {other} bán chè". Nếu là một người thì mở thẻ của {other}.', button: 'Vẫn tạo người mới'},
    add_create: {title: 'Tạo và mở thẻ'},
    add_creating: {title: 'Đang tạo…', body: 'Bấm thêm cũng không tạo người thứ hai.'},
    add_note_rest: {title: 'Phần còn lại của hồ sơ bạn điền dần trong thẻ sau khi tạo.'},
    lift_note: {title: 'Người này giữ mọi cảnh, lời thoại và màu đã có. Phác họa thành đoạn mở đầu của Thông tin cơ bản.'},
    lift_button: {title: 'Nâng hạng và mở thẻ'},
    lift_none: {title: 'Sách chưa có người thoáng qua nào.', body: 'Chọn "Người mới" để tạo người từ đầu.'},

    /* Người mới AI thấy trong chữ */
    new_banner: {title: 'AI thấy người này trong chữ chương {n}', body: 'App đã tạo {name} ở hạng thoáng qua để chương đi tiếp.'},
    new_banner_dup: {title: 'Tên này có vẻ trùng với {other}{desc}.'},
    new_opt_old: {title: 'Là {other} đã có: gộp vào {other}', body: 'Khuyên dùng, vì tên trùng.'},
    new_opt_old_other: {title: 'Chọn mục này khi hai tên cùng chỉ một người.'},
    new_opt_keep: {title: 'Giữ làm người mới', body: 'Hai người khác nhau; nên thêm cách gọi để AI phân biệt.'},
    new_opt_delete: {title: 'Bỏ: tên này không phải một người', body: 'Ví dụ AI đọc nhầm một từ thành tên. Người này vào Thùng rác, lấy lại được nếu đổi ý.'},
    new_also_in_review: {title: 'Cùng mục này ở Chờ duyệt của chương {n}; xử lý ở đâu cũng được.'},
    new_done_keep: {title: 'Đã giữ {name} làm người mới.', body: 'Nên thêm một cách gọi riêng ở "Sửa thông tin" để AI không nhầm với {other}.'},
    new_done_delete: {title: 'Đã bỏ {name} vào thùng rác.', body: 'Lấy lại được ở Thùng rác nếu đổi ý.'},

    /* Gộp nhân vật */
    merge_title: {title: 'Gộp {name} vào người khác'},
    merge_list_head: {title: 'Sẽ chuyển sang {other}'},
    merge_nothing: {title: '{name} chưa có mục nào loại này'},
    merge_warn: {title: 'Việc này không hoàn tác được.', body: '{name} vào Thùng rác, nhưng mọi mục trên đã thuộc về người nhận. Gộp nhầm thì phải sửa tay.'},
    merge_button: {title: 'Gộp vào {other}'},
    merge_done: {title: 'Đã gộp {name} vào {other}', body: 'Vài mục của hai người trùng nhau hoặc không còn hợp sau khi gộp, nên app đã bỏ bớt:', button: 'Mở thẻ của {other}'},

    /* Bỏ vào thùng rác */
    trash_title: {title: 'Bỏ {name} vào thùng rác?'},
    trash_body: {title: '{name} sẽ rời khỏi danh sách và AI thôi nhận hồ sơ của {name} khi viết. Chữ các chương đã viết không đổi. Bạn lấy lại được trong Thùng rác bất cứ lúc nào.'},
    trash_used_in: {title: '{name} có mặt ở {k} chương: {list}.'},
    trash_narrator: {title: '{name} đang là người kể.', body: 'Bỏ đi thì sách tạm không có người kể, cho tới khi bạn chọn người khác ở Bối cảnh.'},
    trash_color: {title: 'Màu lời thoại {color} sẽ được trả lại cho người khác dùng.'},
    trash_button: {title: 'Bỏ vào thùng rác'},

    /* Xem như sau chương N */
    asof_current_only: {title: 'Phần này chỉ có ở lúc này.', body: 'App không lưu bản của phần này theo từng chương, nên không xem lại được như lúc hết chương {n}. Bấm "Về lúc này" để xem.'},
    asof_bar: {title: 'Đang xem như lúc hết chương {n}.', body: 'Những gì xảy ra từ chương {n1} trở đi được giấu, cả ở Quan hệ và Lịch sử sửa. Ở chế độ này thẻ chỉ để xem.', button: 'Về lúc này'},
    asof_menu: {title: 'Xem như sau chương…'},
    asof_no_chapter: {title: 'Chưa có chương nào viết xong.', body: 'Viết xong chương đầu thì xem lại được thẻ theo từng chương.'},

    /* Sửa hồ sơ: chỗ chịu ảnh hưởng và nên xem lại */
    impact_title: {title: 'Lưu "{field}" của {name}?'},
    impact_body: {title: 'Có {k} chỗ đang nhắc tới {name} theo hồ sơ cũ. Lưu xong, app ghi {k} chỗ này lên thẻ để bạn xem lại dần; không chỗ nào tự đổi.'},
    impact_written: {title: '{name} có mặt ở {c} chương đã viết. Chữ các chương ấy không đổi; từ chương {next}, AI viết theo hồ sơ mới.'},
    impact_back: {title: 'Quay lại sửa'},
    impact_saved: {title: 'Đã lưu hồ sơ. {k} chỗ nên xem lại đã ghi lên thẻ.'},
    recheck_box: {title: 'Nên xem lại vì hồ sơ vừa đổi ({k} chỗ)', body: 'Không chỗ nào tự đổi. Xem xong chỗ nào thì đánh dấu chỗ đó.'},
    recheck_mark: {title: 'Đánh dấu đã xem'},
    recheck_all_done: {title: 'Đã xem hết các chỗ nên xem lại.'},

    /* Sửa tình trạng từ chương N */
    from_title: {title: 'Sửa tình trạng của {name}'},
    from_effect: {title: 'Từ chương {next} trở đi.', body: 'Chương 1 đến chương {n} và sổ của các chương ấy giữ nguyên.'},
    from_effect_first: {title: 'Có hiệu lực từ chương 1.', body: 'Sách chưa có chương nào viết xong, nên chưa có gì phải giữ.'},
    from_note: {title: 'Khi chương {next} viết xong, nếu chữ chương cho thấy khác thì sổ ghi theo chữ đã viết. Riêng tên và hướng phát triển của nhân vật luôn theo bạn.'},
    from_button: {title: 'Lưu từ chương {next}'},
    from_saved: {title: 'Đã lưu. Từ chương {next}, AI viết theo tình trạng mới.', button: 'Hoàn tác'},

    /* Hồ sơ soạn sẵn */
    core_draft_from: {title: 'AI soạn khi gộp {act}'},
    core_draft_hint: {title: 'Xem và sửa từng phần rồi bấm "Lưu hồ sơ". Chưa bấm lưu thì hồ sơ chưa đổi.'},
    core_draft_saved: {title: 'Đã lưu hồ sơ của {name}.', button: 'Hoàn tác'},
    core_draft_cur: {title: 'Đang có'},
    core_draft_skipped_field: {title: 'AI không soạn mục này vì truyện chưa có gì về nó. Để trống được.'},
    core_draft_drop_title: {title: 'Bỏ bản soạn sẵn cho {name}?'},
    core_draft_drop_body: {title: 'Các phần AI soạn sẽ bỏ đi; hồ sơ giữ như đang có. Bạn vẫn tự viết được từng mục.'},
    core_draft_drop_button: {title: 'Bỏ bản soạn sẵn'},
    core_draft_dropped: {title: 'Đã bỏ bản soạn sẵn. Hồ sơ giữ như cũ.'},

    /* Mục tiêu */
    goal_add_button: {title: 'Thêm mục tiêu'},
    goal_add_since: {title: 'Bắt đầu từ chương {n}, chương mới nhất.'},
    goal_add_since_none: {title: 'Sách chưa có chương nào viết xong; mục tiêu bắt đầu từ chương 1.'},
    goal_save_button: {title: 'Lưu mục tiêu'},
    goal_empty_text: {title: 'Chưa có nội dung.', body: 'Viết một câu nói nhân vật muốn đạt điều gì.'},
    goal_close_menu: {title: 'Đánh dấu {status}…'},
    goal_close_title: {title: 'Đánh dấu "{goal}" là {status}?'},
    goal_close_body: {title: 'Mục tiêu chuyển xuống nhóm Đã đóng, ghi đóng ở chương {n}, và AI thôi theo nó ở các chương sau.', body: 'Mục tiêu đã đóng thì không mở lại được. Nếu sau này {name} lại nhắm tới việc này, thêm một mục tiêu mới.'},
    goal_close_button: {title: 'Đánh dấu {status}'},
    goal_status_achieved: {title: 'Đã đạt'},
    goal_status_failed: {title: 'Thất bại'},
    goal_status_abandoned: {title: 'Từ bỏ'},

    /* Thẻ đôi */
    pair_new_title: {title: 'Thẻ đôi mới của {name}'},
    pair_other_none: {title: 'Mọi người trong sách đã có thẻ đôi với {name}.'},
    pair_dir_title: {title: '{name} đối với {other}'},
    pair_edit_title: {title: 'Sửa thẻ đôi: {name} và {other}'},
    pair_save_button: {title: 'Lưu thẻ đôi'},
    pair_delete_menu: {title: 'Bỏ thẻ đôi…'},
    pair_delete_title: {title: 'Bỏ thẻ đôi {name} và {other}?'},
    pair_delete_body: {title: 'Lịch sử chung của cặp này sẽ bị xóa, và AI thôi nhận thẻ đôi khi hai người cùng trong một cảnh. Vai vế, thái độ hai chiều và cách xưng hô vẫn giữ trong sổ.', body: 'Phần lịch sử chung không hoàn tác được.'},
    pair_delete_button: {title: 'Bỏ thẻ đôi'},

    /* Thiết kế nhân vật */
    cs_open_button: {title: 'Thiết kế nhân vật'},
    cs_last_menu: {title: 'Xem lại bản thiết kế gần nhất'},
    cs_last_none: {title: 'Chưa có bản thiết kế nào được lưu cho nhân vật này.', body: 'Chọn "Thiết kế nhân vật" ở nút Nhờ AI để soạn bản đầu tiên.'},
    cs_intro: {title: 'AI đọc ghi chú của bạn cùng hồ sơ đang có, bối cảnh của sách và những gì truyện đã viết về {name}, rồi đề xuất ba hướng hồ sơ và một khung mỏng. Hồ sơ chỉ đổi khi bạn điền một hướng vào các ô rồi bấm Lưu.'},
    cs_input_empty: {title: 'Gõ hoặc dán vài dòng về nhân vật trước khi phân tích.'},
    cs_run_button: {title: 'Phân tích và đề xuất'},
    cs_running: {title: 'Đang phân tích…', body: 'Rời chỗ này thì việc soạn vẫn chạy; bản soạn xong mở lại ở nút Nhờ AI.'},
    cs_similar: {title: 'Điểm gần giống với nhân vật đã có', body: 'Người này có vài nét gần giống nhân vật đã có. Bạn xem rồi quyết giữ hay đổi.'},
    cs_directions: {title: 'Ba hướng hồ sơ và khung mỏng', body: 'Chọn một hướng hoặc khung mỏng để xem từng phần. Bấm điền thì nội dung chỉ chép vào các ô hồ sơ trên màn để bạn sửa tiếp rồi mới bấm Lưu.'},
    cs_tab_option: {title: 'Hướng {k}'},
    cs_tab_thin: {title: 'Khung mỏng', body: 'Chỉ xếp những điều bạn đã viết vào đúng phần, không viết thêm, để truyện bồi dần.'},
    cs_tab_issue: {title: 'Cần xem ({k})'},
    cs_role_word: {title: 'Từ chỉ vai lặp nhiều trong hướng này: {items}. Lặp nhiều dễ kéo nhân vật về một vai duy nhất.'},
    cs_field_empty: {title: '(Để trống)', body: 'AI để trống mục này: ghi chú của bạn chưa có gì cho nó.'},
    cs_field_len: {title: '{k} / {cap} ký tự'},
    cs_field_over: {title: '{k} / {cap} ký tự', body: 'Phần này đang dài, nên rút gọn sau khi điền vào hồ sơ.'},
    cs_field_current: {title: 'Chữ đang có'},
    cs_apply_option: {title: 'Điền hướng {k} vào hồ sơ'},
    cs_apply_thin: {title: 'Điền khung mỏng vào hồ sơ'},
    cs_applied: {title: 'Đã điền vào các ô hồ sơ trên màn. Hãy kiểm tra, sửa nếu cần rồi bấm Lưu.'},
    cs_filtered_row: {title: 'Chất liệu đã lọc', body: '{k} chi tiết đã bỏ hoặc viết lại'},
    cs_filtered_original: {title: 'Chữ gốc: "{original}"'},
    cs_routed_intro: {title: 'Các chi tiết không thuộc hồ sơ gốc được tách riêng dưới đây. Bỏ đánh dấu mục chưa muốn lấy, sửa chữ ngay trong ô nếu cần, rồi nhận một lượt.'},
    cs_routed_button: {title: 'Nhận {k} mục đã chọn'},
    cs_routed_saving: {title: 'Đang lưu các mục…'},
    cs_routed_none: {title: 'Hãy đánh dấu ít nhất một mục để nhận.'},
    cs_routed_blank: {title: 'Nội dung mục đã chọn không được để trống.'},
    cs_routed_done: {title: 'Đã thêm {k} mục vào các sổ liên quan.'},
    cs_routed_accepted: {title: 'Đã nhận'},
    cs_routed_state: {title: 'Tự điền: loại Khác, có hiệu lực từ chương mới nhất. Sửa chi tiết ở phần Lúc này.'},
    cs_routed_goal: {title: 'Tự điền: mục tiêu đang mở, bắt đầu từ chương mới nhất.'},
    cs_routed_fact: {title: 'Tự điền: sự thật bí mật, chưa ai biết. Thêm người biết ở màn Ai biết gì.'},
    cs_routed_bond_new: {title: 'Tự điền: tạo thẻ đôi với {other}, ghi vào Điểm xuất phát và lịch sử chung. Vai vế, thái độ từng phía và xưng hô bổ sung sau ở phần Quan hệ.'},
    cs_routed_bond_existing: {title: '{name} và {other} đã có thẻ đôi; nhận mục này sẽ nối thêm vào Điểm xuất phát và lịch sử chung, không xóa chữ cũ.'},
    cs_routed_bond_unknown: {title: 'Người được nhắc tới chưa có trong sách, nên mục này chỉ để bạn tham khảo, không tạo thẻ đôi.'},
    cs_routed_foreshadow: {title: 'Tự điền: chi tiết cài mức phụ, đang mở, gắn cho {name}. Sửa chi tiết ở màn Mạch ngầm.'},
    cs_stale: {title: 'Bản thiết kế này có thể đã cũ.', body: 'AI soạn lúc {time}. Sau đó bạn sửa mục {field} của {name}, nên các hướng có thể trái với điều bạn vừa viết. Vẫn điền được nếu bạn thấy đúng. Soạn lại thì cần dán lại ghi chú, vì app không lưu chữ bạn dán lần trước.', button: 'Soạn lại'},

    /* ---- Lượt 2: trang viết ---- */
    /* {step} là tên bước như ở ô lượt viết: Lập dàn ý, Chuẩn bị cảnh, Viết chương,
       Sửa văn, Biên niên, Cập nhật sổ truyện. {reason} là câu lỗi ở mục ai_err_*. */

    /* Tổng quan sách: mục lục, việc chờ, máy đang làm */
    ov_toc_empty: {title: 'Sách chưa có chương nào.', body: 'Bấm Viết chương 1 ở dòng Việc tiếp theo để AI lập dàn ý, hoặc tạo một chương trống nếu bạn muốn tự viết từ đầu.', button: 'Tạo chương trống'},
    ov_todo_empty: {title: 'Chưa có việc nào chờ bạn.', body: 'Việc sẽ hiện ở đây khi sách có chương.'},
    ov_bg_empty: {title: 'Máy không làm gì cho sách này lúc này.'},
    ov_bg_running: {title: '{task} đang chạy, đã {time}.', body: 'Bạn vẫn đọc và sửa chữ bình thường.'},
    ov_bg_done: {title: '{task} xong lúc {time}.'},
    ov_bg_failed: {title: '{task} dừng vì lỗi: {reason}', body: 'Bấm Chạy lại. Nếu lỗi lặp lại, xem lần gọi để biết AI đã trả gì.', button: 'Chạy lại'},
    ov_bg_retry_started: {title: 'Đang chạy lại {task}.'},
    ov_cost_empty: {title: 'Chưa gọi AI lần nào cho sách này.'},
    ov_cost_missing: {title: '{k} lần gọi không ghi được số token vì cổng AI không báo.', body: 'Các tổng chưa tính những lần đó; app không coi là 0.'},
    ov_reader_locked: {title: 'Sách chưa có chữ để đọc.'},

    /* Chương: tạo, đổi tên, xóa, tải */
    ch_new: {title: 'Tạo chương trống', body: 'Chương trống để bạn tự viết.', button: 'Tạo chương'},
    ch_new_menu: {title: 'Chương mới'},
    ch_new_ai: {title: 'AI viết chương {n}…'},
    ch_new_ai_busy: {title: 'Lượt viết chương {n} chưa xong. Xong lượt ấy rồi mới viết chương sau.'},
    ch_new_done: {title: 'Đã tạo chương {n}.'},
    ch_title_empty: {title: 'Chương cần có tên.', body: 'Gõ một tên ngắn; đổi lại lúc nào cũng được.'},
    ch_rename: {title: 'Đổi tên chương', button: 'Lưu'},
    ch_renamed: {title: 'Đã đổi tên chương {n}.'},
    ch_delete_confirm: {title: 'Xóa hẳn chương {n}?', body: 'Chữ và mọi phiên bản của chương bị xóa, không lấy lại được. Những gì chương này đã ghi vào sổ truyện được hoàn tác như liệt kê dưới đây.', button: 'Xóa hẳn chương {n}'},
    ch_delete_undo_head: {title: 'Sẽ hoàn tác'},
    ch_delete_keep_head: {title: 'Sẽ giữ'},
    ch_delete_ledger_rows: {title: '{k} dòng sổ của chương (tình trạng, quan hệ, mục tiêu, ai biết gì…)'},
    ch_delete_nothing: {title: 'Chương chưa ghi gì vào sổ truyện, nên không có gì phải hoàn tác.'},
    ch_delete_locked: {title: 'Chương sau đã có chữ, nên không xóa được chương này.', body: 'Chương này vẫn sửa tay được.'},
    ch_delete_run_active: {title: 'Chương {n} đang có lượt viết chưa xong.', body: 'Dừng lượt viết ở ô lượt viết trước, rồi mới xóa được chương.', button: 'Mở trang viết'},
    ch_deleted: {title: 'Đã xóa hẳn chương {n}. Sổ truyện đã trả về như trước chương này.'},

    /* Bắt đầu lượt viết */
    run_start: {title: 'Viết chương {n}', body: 'AI lập dàn ý theo định hướng của bạn rồi dừng chờ bạn duyệt. Chưa có gì ghi vào sổ truyện cho tới khi bạn bấm Duyệt và viết.', button: 'Lập dàn ý'},
    run_starting: {title: 'Đang lập dàn ý chương {n}…'},
    run_direction_empty: {title: 'Chưa có định hướng cho chương.', body: 'Gõ một hai câu nói chương này cần đi tới đâu; AI lập dàn ý theo đó.'},
    run_direction_long: {title: 'Định hướng dài {k} ký tự, quá mức 2.000.', body: 'Rút gọn lại, giữ những điều chương phải đi tới.'},
    run_prev_resave: {title: 'Chương {p} đã sửa sau lần ghi biên niên gần nhất.', body: 'Sổ truyện có thể chưa khớp với chữ hiện tại của chương {p}. Nên lưu lại biên niên chương {p} trước, để dàn ý chương {n} dựa đúng vào chữ đã sửa.', button: 'Lưu lại chương {p} rồi lập dàn ý'},
    run_prev_resave_skip: {title: 'Lập dàn ý luôn'},
    run_prev_resaving: {title: 'Đang lưu lại biên niên chương {p}…'},
    run_prev_resave_failed: {title: 'Chưa lưu lại được biên niên chương {p}.', body: 'Dàn ý chương {n} chưa được lập. Thử lại, hoặc lập dàn ý luôn mà không lưu lại chương {p}.', button: 'Thử lại'},
    run_rewrite_confirm: {title: 'Cho AI viết lại chương {n}?', body: 'Chương đã có chữ. Những gì chương này đã ghi vào sổ truyện được hoàn tác trước khi viết lại. AI lập dàn ý mới, bạn duyệt rồi AI viết; bản AI viết thành một phiên bản mới, bản đang có vẫn nằm trong Phiên bản của chương.', button: 'Viết lại chương {n}'},
    run_rewrite_prev_resave: {title: 'Chương {p} đã sửa sau lần ghi biên niên gần nhất.', body: 'Chương {n} đã có chữ nên không lưu lại biên niên chương {p} được nữa. Sổ truyện có thể chưa khớp với chữ hiện tại của chương {p}; muốn sổ khớp thì sửa ở màn của từng sổ trước khi viết lại.', button: 'Lập dàn ý luôn'},
    run_rewrite_next_outline: {title: 'Dàn ý chương {next} đang chờ bạn duyệt.', body: 'Dàn ý ấy lập theo chữ hiện tại của chương {n}. Viết lại chương {n} xong, bạn nên lập lại dàn ý chương {next} cho khớp.'},
    run_already: {title: 'Chương {n} đang có lượt viết chưa xong.', body: 'Dừng lượt đó ở ô lượt viết rồi mới bắt đầu lượt mới.'},
    run_middle_locked: {title: 'Chương sau đã có chữ, nên AI không viết lại được chương này.', body: 'Chương này vẫn sửa tay được.'},

    /* Ô lượt viết: câu đầu theo trạng thái (dòng nhỏ bên dưới là body) */
    run_tag_idle: {title: 'Chưa chạy'},
    run_tag_wait: {title: 'Chờ bạn'},
    run_tag_running: {title: 'Đang chạy'},
    run_tag_error: {title: 'Dừng vì lỗi'},
    run_tag_stopped: {title: 'Đã dừng'},
    run_tag_done: {title: 'Xong'},
    run_chip: {title: 'Lượt viết: {state}'},
    run_now_idle: {title: 'Chương {n} chưa viết. Khi bạn bấm viết, AI lập dàn ý trước rồi dừng chờ bạn duyệt.'},
    run_now_outlining: {title: 'AI đang lập dàn ý chương {n}.', body: 'Xong thì lượt viết dừng chờ bạn duyệt.'},
    run_now_waiting: {title: 'Dàn ý chương {n} đã xong. Bạn đọc rồi duyệt để AI viết tiếp.', body: 'Trong lúc chờ, bạn vẫn sửa được chương khác.'},
    run_now_briefing: {title: 'AI đang chuẩn bị từng cảnh cho chương {n}.', body: 'Bạn cứ sửa chương khác; xong app sẽ báo.'},
    run_now_drafting: {title: 'AI đang viết chương {n}.', body: 'Bạn cứ sửa chương khác; xong app sẽ báo.'},
    run_now_drafting_scene: {title: 'AI đang viết chương {n}, cảnh {s} trong {t}.', body: 'Bạn cứ sửa chương khác; xong app sẽ báo.'},
    run_now_refining: {title: 'AI đang kiểm tra và sửa văn chương {n}.', body: 'Bạn cứ sửa chương khác; xong app sẽ báo.'},
    run_now_ledger: {title: 'Máy đang ghi chương {n} vào sổ truyện.', body: 'Biên niên ghi trước, rồi tới tình trạng nhân vật và các sổ khác.'},
    run_now_done: {title: 'Chương {n} đã viết xong và đã ghi vào sổ truyện.'},
    run_now_bundle: {title: 'Chương {n} đã viết xong. Gói cập nhật sổ đang chờ bạn duyệt.'},
    run_now_behind: {title: 'Chương {n} đã có chữ, nhưng sổ truyện chưa ghi theo chữ hiện tại.'},
    run_now_done_work: {title: 'Chương {n} đã viết xong và đã ghi vào sổ truyện.', body: 'Còn {k} việc chờ bạn xem ở Kiểm tra.'},
    run_now_error: {title: 'Lượt viết chương {n} dừng ở bước {step}: {reason}', body: 'Các bước đã xong được giữ. Bấm Chạy tiếp để làm lại bước {step} từ đầu.'},
    run_now_stopped: {title: 'Bạn đã dừng lượt viết chương {n} ở bước {step}.', body: 'Các bước đã xong được giữ. Bấm Chạy tiếp để làm lại bước {step} từ đầu.'},
    run_now_server_off: {title: 'Lượt viết chương {n} dừng vì app tắt khi đang chạy bước {step}.', body: 'Các bước đã xong được giữ. Bấm Chạy tiếp để làm lại bước {step} từ đầu.'},
    run_step_done_at: {title: 'Xong lúc {time}'},
    run_step_approved_at: {title: 'Bạn duyệt lúc {time}'},
    run_step_waiting: {title: 'Đang chờ bạn'},
    run_step_failed: {title: 'Dừng vì lỗi'},
    run_elapsed: {title: 'Đã chạy {time}'},
    run_others_head: {title: 'Lượt ở chương khác'},

    /* Dừng, chạy tiếp */
    run_stop_confirm: {title: 'Dừng lượt viết chương {n}?', body: 'Các bước đã xong được giữ. Bước đang chạy bị bỏ dở, và sẽ làm lại từ đầu khi bạn bấm Chạy tiếp.', button: 'Dừng lượt viết'},
    run_stop_keep: {title: 'Để chạy tiếp'},
    run_stopped: {title: 'Đã dừng lượt viết chương {n}. Bấm Chạy tiếp khi muốn viết tiếp.'},
    run_resume: {title: 'Chạy tiếp'},
    run_resuming: {title: 'Đang chạy tiếp bước {step}.'},
    run_resume_fallback: {title: 'Chạy tiếp bằng model dự phòng ({model})', body: 'Bước {step} chạy lại bằng model dự phòng, chỉ cho lần này; Thiết lập không đổi.'},
    run_resuming_fallback: {title: 'Đang chạy tiếp bước {step} bằng model dự phòng {model}.'},
    run_no_fallback: {title: 'Bước {step} chưa có model dự phòng.', body: 'Đặt model dự phòng ở Thiết lập, mục Vai AI, rồi chạy tiếp.', button: 'Mở Thiết lập'},
    run_resume_not_error: {title: 'Lượt viết không ở trạng thái lỗi nên không chạy tiếp được.', body: 'Tải lại trang để xem lượt viết đang ở bước nào.', button: 'Tải lại'},
    run_done_toast: {title: 'Lượt viết chương {n} xong.'},
    run_tech_details: {title: 'Chi tiết kỹ thuật'},

    /* Xem chữ đang hiện */
    live_waiting_first: {title: 'Đang chờ chữ đầu, đã {time}.'},
    live_received: {title: 'Đã nhận {k} chữ · đã chạy {time}'},
    live_received_step: {title: 'Đã nhận {k} chữ · bước này đã chạy {time}'},
    live_lost: {title: 'Trang đang mất kết nối với app.', body: 'Chưa biết lượt viết đã tới đâu. Trang tự nối lại; nếu chờ lâu mà vẫn thế này, xem cửa sổ chạy app còn mở không.'},
    live_older_run: {title: 'Chương này đã có lượt viết mới hơn, nên lượt này không chạy tiếp được nữa.'},
    live_follow: {title: 'Tự cuộn theo chữ mới'},
    live_note: {title: 'Đây là bản đang nhận, chưa phải chữ của chương. Rời màn này không làm dừng lượt viết.'},
    live_cut: {title: 'AI ngừng gửi chữ giữa chừng.', body: 'Phần vừa nhận không được dùng. Bấm Chạy tiếp để AI viết lại bước này.'},

    /* Duyệt dàn ý */
    ol_tag_waiting: {title: 'Chờ bạn duyệt'},
    ol_lvl_block: {title: 'Ưu tiên sửa'},
    ol_lvl_observe: {title: 'Nên xem'},
    ol_issue_address: {title: 'Ưu tiên sửa: cặp {a} và {b} chưa có xưng hô.', body: 'Nếu để trống, AI phải tự đoán cách hai người gọi nhau.', button: 'Đặt xưng hô'},
    ol_issue_beat_result: {title: 'Nên xem: cảnh {s}, nhịp {b} chưa có kết quả.', body: 'Nhịp này làm lộ sự thật "{fact}", nên cần ghi kết quả.', button: 'Đến nhịp này'},
    ol_issues_after_retry: {title: 'AI đã lập lại một lần mà vẫn còn những chỗ trên. Bạn sửa tay, hoặc vẫn duyệt.'},
    ol_scene_saved: {title: 'Đã lưu cảnh {s}.'},
    ol_gap_invalid: {title: 'Số {unit} phải là số nguyên từ 0.'},
    ol_day_invalid: {title: 'Ngày phải là một số nguyên.'},
    ol_flash_invalid: {title: 'Ngày hồi tưởng phải là số nguyên, hoặc để trống.'},
    ol_beat_needs_result: {title: 'Nhịp này cần có kết quả.', body: 'Nhịp làm lộ một sự thật, giải một chi tiết cần nhớ hay đẩy một tuyến truyện thì phải ghi kết quả, để AI viết tới đúng chỗ đó.'},
    ol_prop_note: {title: 'Chỉ mục bạn nhận mới vào sổ truyện, khi bấm Duyệt và viết.'},
    ol_prop_take: {title: 'Nhận'},
    ol_prop_skip: {title: 'Không nhận'},
    ol_prop_invalid: {title: 'Mục được nhận phải có tên và nội dung, và không trùng nhãn với mục khác.'},
    ol_debt_cap: {title: 'Sách đã đủ số chi tiết cần nhớ đang mở, nên mục này để tắt.', body: 'Muốn giữ chi tiết này thì tự thêm ở màn Mạch ngầm.'},
    ol_fact_off: {title: 'Bỏ nhận thì nhịp {b} của cảnh {s} không còn phần làm lộ sự thật này.'},
    ol_close_act: {title: 'Nhận thì khi lượt viết chương {n} xong, hồi {act} được đóng. Việc đóng hồi ghi ở Sổ đã đổi và hoàn tác được ở đó; gộp hồi thì bạn bấm riêng ở màn Cốt truyện.'},
    ol_redo_confirm: {title: 'Lập lại dàn ý chương {n}?', body: 'Lượt viết này dừng lại, rồi AI lập một dàn ý mới theo định hướng bạn gõ dưới đây. Những chỗ bạn vừa sửa và các đề xuất chưa duyệt của dàn ý này sẽ mất.', button: 'Lập lại dàn ý'},
    ol_approve_with_issues: {title: 'Dàn ý còn chỗ chưa sửa. Vẫn duyệt và viết?', body: 'Còn {k} chỗ ưu tiên sửa. Nếu duyệt bây giờ, AI sẽ tự xử lý những chỗ đó theo cách nó đoán.', button: 'Vẫn duyệt và viết'},
    ol_approve_back: {title: 'Quay lại sửa'},
    ol_approve_unsaved: {title: 'Chương {n} còn chữ chưa lưu. Vẫn viết?', body: 'Bản AI viết sẽ thành phiên bản mới; chữ chưa lưu sẽ mất.', button: 'Vẫn viết'},
    ol_approving: {title: 'Đang duyệt…'},
    ol_approved: {title: 'Đã duyệt dàn ý. AI bắt đầu chuẩn bị và viết chương {n}.'},
    ol_not_waiting: {title: 'Lượt viết không còn ở bước chờ duyệt dàn ý.', body: 'Có thể dàn ý đã được duyệt hay lượt viết đã dừng ở chỗ khác. Tải lại trang để xem.', button: 'Tải lại'},

    /* Trình sửa chương: lưu, biên niên, khung báo */
    w_save_dirty: {title: 'Có thay đổi chưa lưu'},
    w_saving: {title: 'Đang lưu…'},
    w_words: {title: '{k} chữ'},
    w_no_version: {title: 'Chưa có bản lưu'},
    w_saved_middle: {title: 'Đã lưu. Chương này không phải chương mới nhất, nên sổ truyện không đổi theo.'},
    w_middle_notice: {title: 'Chương này không phải chương mới nhất.', body: 'Sửa chữ ở đây không cập nhật sổ truyện. Muốn sổ đổi theo thì sửa ở màn của từng sổ.'},
    w_chron_line: {title: 'Biên niên ghi lúc {time}: {s} cảnh, {k} sự kiện.'},
    w_chron_line_stale: {title: 'Biên niên ghi lúc {time}: {s} cảnh, {k} sự kiện. Chữ chương đã sửa sau đó.'},
    w_chron_dirty_confirm: {title: 'Chương còn chữ chưa lưu. Vẫn ghi biên niên?', body: 'Biên niên ghi theo bản đã lưu, không gồm phần bạn đang gõ. Lưu trước nếu muốn máy ghi theo chữ mới nhất.', button: 'Vẫn ghi biên niên'},
    w_chron_running: {title: 'Đang ghi biên niên…'},
    w_chron_done: {title: 'Đã lưu lại biên niên: {s} cảnh, {k} sự kiện.'},
    w_chron_dropped: {title: 'Bỏ {d} sự kiện vì câu trích không có trong chương.'},
    w_chron_failed: {title: 'Chưa ghi được biên niên.', body: 'Sổ truyện vẫn như trước. Thử lại; nếu vẫn lỗi, xem lần gọi để biết AI đã trả gì.', button: 'Thử lại'},
    w_chron_locked: {title: 'Chỉ chương mới nhất mới lưu lại biên niên được.'},
    w_ctx_day_invalid: {title: 'Ngày truyện phải là một số nguyên.'},
    w_ctx_day_need_start: {title: 'Có ngày kết thúc thì cần ghi cả ngày bắt đầu.'},
    w_ctx_day_order: {title: 'Ngày kết thúc không được sớm hơn ngày bắt đầu.'},
    w_body_empty: {title: 'Bắt đầu viết chữ của chương tại đây…'},

    /* Trình sửa chương: tìm và thay, bôi chữ, chỗ máy kiểm tra thấy, sửa văn */
    w_find_hits: {title: '{i} trong {k} chỗ'},
    w_find_none: {title: 'Không thấy'},
    w_replaced: {title: 'Đã thay {k} chỗ.', button: 'Hoàn tác'},
    w_replace_not_undone: {title: 'Chưa hoàn tác được, vì bạn đã sửa thêm ở đoạn vừa thay. Chữ trên trang giữ nguyên.'},
    w_replace_kept: {title: 'Đã hoàn tác, trừ {k} đoạn bạn sửa thêm sau khi thay. Các đoạn ấy được giữ nguyên.'},
    w_avoid_count: {title: 'Sách đang tránh {k} trong 12 cặp.'},
    w_avoid_full: {title: 'Sách đã đủ 12 cặp tránh.', body: 'Gỡ một cặp cũ thì thêm được cặp mới.'},
    w_avoid_empty: {title: 'Hãy bôi một đoạn trong chương để thêm.'},
    w_avoid_added: {title: 'Đã thêm vào danh sách tránh của sách. Bước Sửa văn dùng danh sách này từ lần sửa tới.', button: 'Hoàn tác'},
    w_avoid_removed: {title: 'Đã gỡ khỏi danh sách tránh.', button: 'Hoàn tác'},
    w_copied: {title: 'Đã chép đoạn đang chọn.'},
    w_issue_at: {title: '{issue} ở đoạn {p}.'},
    w_issue_skipped: {title: 'Đã bỏ qua chỗ này. Máy kiểm tra không nhắc lại ở chương này; mở lại được ở trang Kiểm tra.'},
    w_refined_summary: {title: 'Bước Sửa văn vừa đổi {k} đoạn trong chương. Đoạn nào bạn thấy bản cũ hay hơn thì trả lại từng đoạn; các đoạn khác giữ nguyên.'},
    w_refined_all_back: {title: 'Đã trả lại mọi đoạn.'},
    w_para_reverted: {title: 'Đã trả đoạn {p} về bản trước khi sửa văn. Bản sửa văn vẫn nằm trong Phiên bản.', button: 'Hoàn tác'},

    /* Phiên bản, AI sẽ nhận gì */
    w_ver_empty: {title: 'Chưa có phiên bản nào được lưu.'},
    w_ver_current: {title: 'Đang dùng'},
    w_ver_restore_confirm: {title: 'Khôi phục bản lúc {time}?', body: 'Bản này thành bản đang dùng của chương. Bản đang dùng trước đó vẫn nằm trong danh sách phiên bản.', button: 'Khôi phục bản này'},
    w_ver_restore_dirty: {title: 'Khôi phục bản lúc {time}?', body: 'Bạn đang có chữ chưa lưu trên tờ giấy; khôi phục sẽ làm mất phần đó. Bản đang dùng trước đó vẫn nằm trong danh sách phiên bản.', button: 'Bỏ chữ chưa lưu và khôi phục'},
    w_ver_restored: {title: 'Đã khôi phục bản lúc {time}. Bản đang dùng trước đó vẫn nằm trong danh sách phiên bản.'},
    w_ver_src_manual: {title: 'Bạn viết tay'},
    w_ver_src_draft: {title: 'AI viết'},
    w_ver_src_refine: {title: 'Sửa văn'},
    w_ver_src_patch: {title: 'Vá từng chỗ'},
    w_ver_src_restore: {title: 'Khôi phục bản {time}'},
    w_pack_cut_count: {title: '{k} phần bị cắt bớt'},
    w_pack_over: {title: 'Vượt trần: vẫn gửi trọn chương.'},
    w_pack_dirty: {title: 'Chương có thay đổi chưa lưu, gói dưới đây chưa gồm phần đó.', body: 'Bấm Lưu trước nếu muốn xem đúng bản sẽ gửi.'},
    w_pack_need_outline: {title: 'Chương chưa có dàn ý được duyệt.', body: 'Bước Chuẩn bị cảnh và Viết chương dựng gói từ dàn ý đã duyệt. Lập và duyệt dàn ý trước.'},
    w_pack_failed: {title: 'Chưa dựng được gói cho bước này.', body: 'Thử lại; nếu vẫn lỗi, kiểm tra cửa sổ chạy app còn mở không.', button: 'Thử lại'},
    w_pack_need: {title: 'Bắt buộc'},
    w_pack_empty: {title: 'Trống'},
    w_pack_cut: {title: 'Bị cắt bớt, bỏ {k} mục'},
    w_pack_dropped: {title: 'Bị bỏ, {k} mục'},
    w_pack_note: {title: 'Gói dựng từ dữ liệu đã lưu. Bản giao của chương do bước Chuẩn bị cảnh soạn; bạn xem được nhưng không sửa ở đây.'},

    /* Trang đọc */
    rd_empty: {title: 'Chương này chưa có chữ.', body: 'Viết hay cho AI viết ở trang viết.', button: 'Mở trang viết'},
    rd_load_failed: {title: 'Chưa tải được chữ của chương.', body: 'Tải lại; nếu vẫn không được, kiểm tra cửa sổ chạy app còn mở không.', button: 'Tải lại'},
    rd_next_locked: {title: 'Chương {n} chưa có chữ.'},
    rd_who_title: {title: 'Ai nói câu này?'},
    rd_who_hint: {title: 'Máy đoán, bạn sửa được.'},
    rd_who_unknown: {title: 'Không rõ'},
    rd_who_set: {title: 'Đã ghi câu này là của {name}.'},
    rd_who_cleared: {title: 'Đã để câu này là không rõ người nói.'},
    rd_plain_no_color: {title: 'Kiểu Chữ trơn không tô màu lời thoại. Chọn Sinh động để bật.'},
    rd_margin_locked: {title: 'Tên bên lề luôn bật khi máy đang ở chế độ tương phản cao.'},
    rd_only_browser: {title: 'Chỉ lưu cho trình duyệt này.'},

    /* Lần gọi AI */
    ai_empty: {title: 'Chưa có lần gọi AI nào.', body: 'Mỗi lần app gọi AI cho sách này, một dòng hiện ở đây.'},
    ai_only_errors_empty: {title: 'Không có lần gọi nào bị lỗi.'},
    ai_token_unknown: {title: 'chưa biết'},
    ai_view_only: {title: 'Trang này chỉ để xem. Muốn chạy tiếp hay đổi model thì làm ở trang viết và Thiết lập.'},
    ai_end_passed: {title: 'Đạt'},
    ai_end_retried: {title: 'Gọi lại, rồi đạt'},
    ai_end_fell_back: {title: 'Báo lùi'},
    ai_end_running: {title: 'Đang nhận chữ'},
    ai_reason_done: {title: 'AI trả lời xong'},
    ai_reason_running: {title: 'Chưa kết thúc'},
    ai_retry_draft_cut: {title: 'Chữ trả về bị cắt vì trần đầu ra, app gọi tiếp để viết nốt'},
    ai_retry_empty: {title: 'AI trả rỗng, app gọi lại một lần'},
    ai_gate_retry: {title: 'Chưa đạt, app gọi lại'},
    ai_gate_none: {title: 'Chưa chạy vì lần gọi dừng giữa chừng.'},
    ai_err_gateway_cut: {title: 'Cổng AI cắt kết nối.', body: 'Thường do mạng hay nhà cung cấp chập chờn. Bấm Chạy tiếp ở trang viết; nếu lặp lại nhiều lần, thử model dự phòng.'},
    ai_err_first_token_timeout: {title: 'Chờ quá {s} giây mà AI chưa gửi chữ nào.', body: 'Nhà cung cấp có thể đang quá tải. Bấm Chạy tiếp ở trang viết; nếu lặp lại, thử model dự phòng hay đổi model ở Thiết lập.'},
    ai_err_stream_gap_timeout: {title: 'AI ngừng gửi chữ giữa chừng quá {s} giây.', body: 'Phần vừa nhận không được dùng. Bấm Chạy tiếp ở trang viết để làm lại bước này.'},
    ai_err_network_error: {title: 'Không kết nối được tới nhà cung cấp.', body: 'Kiểm tra mạng của máy, rồi bấm Chạy tiếp ở trang viết.'},
    ai_err_rate_limited: {title: 'Nhà cung cấp báo đã quá số lần gọi cho phép.', body: 'App tự chờ rồi gọi lại. Nếu vẫn bị chặn, đợi vài phút rồi bấm Chạy tiếp, hoặc dùng model dự phòng.'},
    ai_err_server_error: {title: 'Máy chủ của nhà cung cấp gặp lỗi.', body: 'App tự gọi lại vài lần. Nếu vẫn lỗi, đợi một lúc rồi bấm Chạy tiếp, hoặc dùng model dự phòng.'},
    ai_err_auth_error: {title: 'Khóa API không đúng hoặc đã hết hạn.', body: 'Sửa khóa ở Cài đặt, mục nhà cung cấp, rồi bấm Chạy tiếp.', button: 'Mở Cài đặt'},
    ai_err_request_error: {title: 'Nhà cung cấp không nhận yêu cầu này.', body: 'Thường do gói gửi đi quá lớn so với model, hoặc tên model sai. Xem Chi tiết kỹ thuật, rồi đổi model hay trần ký tự ở Thiết lập.'},
    ai_err_stopped: {title: 'Bạn đã dừng lượt viết.', body: 'Bấm Chạy tiếp ở trang viết khi muốn làm tiếp.'},
    ai_err_empty_response: {title: 'AI trả về rỗng.', body: 'Bấm Chạy tiếp ở trang viết; nếu lặp lại, thử model dự phòng.'},
    ai_err_truncated_output: {title: 'Câu trả lời bị cắt vì chạm trần đầu ra.', body: 'Tăng trần đầu ra của vai này ở Thiết lập, rồi bấm Chạy tiếp.'},
    ai_err_invalid_json: {title: 'AI trả lời sai khuôn nên app không đọc được.', body: 'Bấm Chạy tiếp để AI trả lời lại; nếu lặp lại, thử model khác cho vai này.'},
    ai_err_gate_failed: {title: 'Câu trả lời không qua cửa kiểm của bước này.', body: 'Xem phần Cửa kiểm trong chi tiết lần gọi để biết điều gì chưa đạt, rồi bấm Chạy tiếp.'},

    /* ---- Lượt 3: các màn còn lại của trang Nhân vật, trang Kiểm tra ---- */
    /* Nhân vật theo chương. {w} là số chương đã viết. */
    mx_no_chars: {title: 'Sách chưa có nhân vật.', body: 'Bấm nút Thêm nhân vật ở trên; mỗi người có một hàng ở đây.', button: 'Thêm nhân vật'},
    mx_search_none: {title: 'Không có ai tên giống "{q}".', body: 'Người đã bỏ vào thùng rác không hiện ở đây.'},
    mx_cell_unwritten: {title: 'chưa viết'},
    mx_cell_plan: {title: 'dàn ý'},
    mx_extra_group: {title: 'Thoáng qua ({k})'},
    mx_warn_low: {title: 'mới có mặt ở {k} trong {w} chương đã viết của hồi'},
    mx_warn_gap: {title: 'đã vắng {k} chương liền tới chương mới nhất'},
    mx_page_first: {title: 'Đang ở trang đầu của hồi.'},
    mx_page_last: {title: 'Đang ở trang cuối của hồi.'},
    tl_title: {title: '{name} qua các chương'},
    tl_intro: {title: 'Có mặt ở {k} trong {w} chương đã viết{focus}. Những chương liền nhau không có mặt gộp thành một dòng; số câu thoại đếm từ những câu đã gán người nói.'},
    tl_focus_part: {title: '; trọng tâm của {acts}'},
    tl_pov: {title: 'Điểm nhìn của chương'},
    tl_absent_run: {title: 'Không có mặt ({k} chương)'},
    tl_read: {title: 'Đọc chương {n}'},
    tl_open_card: {title: 'Mở thẻ của {name}'},

    /* Vai trong hồi */
    vh_none: {title: 'Hồi {act} chưa có danh sách nhân vật.', body: 'Khi chưa có, lúc lập dàn ý AI chỉ biết nhân vật chính và những người mới xuất hiện trong khoảng mười lăm chương gần đây, nên dễ quên người vắng lâu. Lập trước khi viết chương {first}.', button: 'Lập danh sách hồi {act}'},
    vh_nobody: {title: 'Không có ai'},
    vh_pov_lock: {title: '{name} là người kể nên luôn có mặt; không xếp vào Vắng mặt được.'},
    vh_focus_none: {title: 'Chưa có ai trọng tâm.', body: 'Vẫn lưu được, nhưng AI sẽ không biết hồi này xoay quanh ai.'},
    vh_copy: {title: 'Chép từ hồi {prev}'},
    vh_copied: {title: 'Đã chép danh sách hồi {prev}. Sửa lại cho hồi {act} rồi lưu.'},
    vh_copy_none: {title: 'Hồi {prev} chưa có danh sách để chép.'},
    vh_saved: {title: 'Đã lưu danh sách hồi {act}. AI dùng từ lần lập dàn ý chương {first}.'},
    vh_save_failed: {title: 'Chưa lưu được danh sách hồi {act}.', body: 'Lựa chọn của bạn vẫn còn trên màn. Bấm Lưu lại; nếu vẫn không được, kiểm tra cửa sổ chạy app còn mở không.', button: 'Lưu lại'},
    vh_tag_now: {title: 'Đang viết'},

    /* Xưng hô. {self}, {call} là cách tự xưng và cách gọi; {from} là "từ đầu truyện" hay "từ chương N". */
    xh_need_two: {title: 'Cần ít nhất hai nhân vật mới đặt được xưng hô.', body: 'Thêm một người nữa rồi quay lại đây.', button: 'Thêm nhân vật'},
    xh_out_empty: {title: '{name} chưa có cách gọi ai.', body: 'Thêm khi {name} bắt đầu nói chuyện với người khác; thiếu thì AI phải tự đoán cách gọi.', button: 'Thêm xưng hô'},
    xh_ai_tag: {title: 'AI ghi'},
    xh_ai_note: {title: 'Bước Cập nhật sổ truyện ghi cách gọi này sau chương {n}. Đúng thì để nguyên; sai thì sửa.'},
    xh_from_no_day: {title: 'Chương {n} chưa có ngày truyện.', body: 'Ghi ngày hai người bắt đầu gọi nhau như vậy. App điền sẵn ngày cuối của chương {m}; sửa nếu chương {n} bắt đầu vào ngày khác.'},
    xh_from_start: {title: 'từ đầu truyện'},
    xh_from_ch: {title: 'từ chương {n}'},
    xh_hist_head: {title: 'Cách gọi trước đây'},
    xh_set_title: {title: 'Đặt xưng hô: {name} gọi {other}'},
    xh_self_missing: {title: 'Chưa ghi cách tự xưng.', body: 'Ghi một từ, ví dụ "em" hay "tôi".'},
    xh_call_missing: {title: 'Chưa ghi cách gọi người kia.', body: 'Ghi một từ hay cụm từ, ví dụ "anh" hay "bác".'},
    xh_term_too_long: {title: 'Cách xưng gọi dài quá 30 ký tự.', body: 'Ghi ngắn lại; cách dùng dài thì viết vào Ghi chú cách dùng.'},
    xh_note_too_long: {title: 'Ghi chú cách dùng dài quá 400 ký tự.', body: 'Rút gọn còn những lúc thật sự đổi cách gọi.'},
    xh_alt_dup: {title: '"{term}" ghi hai lần.', body: 'Bỏ bớt một lần, hoặc bỏ nó khỏi ô cách khác nếu đã là cách chính.'},
    xh_overlap: {title: 'Ở mốc này, {name} đã có cách gọi {other}.', body: 'Muốn đổi cách gọi từ một chương thì dùng "Đổi từ chương…" trên dòng đang có.'},
    xh_edit_title: {title: 'Sửa xưng hô: {name} gọi {other}'},
    xh_no_suggestion: {title: 'Chưa có gợi ý xưng hô cho hai người này. Muốn có gợi ý, hãy ghi "Quan hệ và vai vế" cho hai người ở thẻ đôi.'},
    xh_edit_note: {title: 'Sửa ở đây là sửa chữ gõ sai, không ghi vào "Cách gọi trước đây". Quan hệ đổi thật thì dùng "Đổi từ chương…".'},
    xh_change_title: {title: 'Đổi xưng hô: {name} gọi {other}'},
    xh_change_reason_missing: {title: 'Chưa ghi lý do đổi.', body: 'Ghi một câu nói vì sao cách gọi đổi.'},
    xh_change_too_early: {title: 'Chương đổi không được trước chương bắt đầu của cách gọi cũ.', body: 'Chọn chương {n} hoặc muộn hơn.'},
    xh_change_closed: {title: 'Chỉ đổi được cách gọi đang dùng.', body: 'Dòng này đã thuộc "Cách gọi trước đây". Đổi trên dòng đang dùng của cặp này.'},
    xh_delete_title: {title: 'Xóa hẳn cách xưng hô này?'},
    xh_delete_body: {title: '{name} gọi {other}: xưng "{self}", gọi "{call}". Việc này không hoàn tác được.', body: 'Khi viết, AI sẽ phải tự đoán cách {name} gọi {other}. Muốn ghi cách gọi khác từ một chương nào đó thì dùng "Đổi từ chương…".'},
    xh_delete_body_prev: {title: '{name} gọi {other}: xưng "{self}", gọi "{call}". Việc này không hoàn tác được.', body: 'Xóa xong, cách gọi trước đó ({prev}) được dùng lại từ đây.'},

    /* Thùng rác */
    tr_empty: {title: 'Thùng rác trống', body: 'Người bạn bỏ khỏi danh sách nhân vật nằm ở đây cho tới khi bạn lấy lại hay xóa hẳn. Người mới AI thấy trong chữ mà bạn chọn bỏ cũng vào đây.'},
    tr_row: {title: '{tier} · bỏ vào ngày {date} · {usage}'},
    tr_row_no_date: {title: '{tier} · {usage}'},
    tr_usage: {title: 'Có mặt ở {list}'},
    tr_usage_none: {title: 'Chưa có mặt ở chương nào'},
    tr_restored: {title: 'Đã lấy lại {name}. Người này trở về danh sách nhân vật như cũ.'},
    tr_restored_no_color: {title: 'Đã lấy lại {name}.', body: 'Màu lời thoại cũ đã có người khác dùng, hoặc sách đã dùng đủ tám màu, nên {name} tạm đọc bằng màu chữ thường. Chọn màu mới ở "Sửa thông tin".'},
    tr_restore_dup: {title: 'Chưa lấy lại được {name}.', body: 'Sách đang có một người khác cũng tên {name}. Đổi tên người đang có ở Thẻ nhân vật rồi lấy lại.'},
    tr_purge_title: {title: 'Xóa hẳn {name}?'},
    tr_purge_body: {title: 'Việc này không lấy lại được.', body: 'Mọi dòng sổ về {name} bị xóa theo: tình trạng, mục tiêu, quan hệ, thẻ đôi, xưng hô, lời thoại đã gán và tên trong danh sách người có mặt của các chương. Chữ các chương giữ nguyên.'},
    tr_purged: {title: 'Đã xóa hẳn {name}.'},

    /* Kiểm tra: chung. {n} là chương đang xem. */
    kt_title: {title: 'Kiểm tra chương {n}'},
    kt_no_text: {title: 'Chương {n} chưa có chữ nên chưa có gì để kiểm tra.', body: 'Viết chương ở trang viết; máy kiểm tra ngay khi chương có chữ.', button: 'Mở trang viết'},
    kt_chapter_missing: {title: 'Không tìm thấy chương này.', body: 'Chương có thể đã bị xóa. Chọn chương khác ở cột trái.'},
    kt_load_failed: {title: 'Chưa tải được danh sách mới.', body: 'App vừa mất kết nối tới máy chủ của chính nó. Những gì đang hiện là bản lúc {time}, có thể đã cũ. Tải lại; nếu vẫn không được, kiểm tra cửa sổ chạy app còn mở không.', button: 'Tải lại'},
    kt_fix_filter_note: {title: 'Chỉ hiện chương sửa văn chưa đạt hoặc còn chỗ Ưu tiên sửa. AI chỉ sửa lại được chương có chữ mới nhất; chương cũ hơn thì sửa tay.'},
    kt_unwritten_note: {title: 'Chương {next} chưa có chữ nên chưa có gì để kiểm tra.'},
    kt_ch_clear: {title: 'Không còn việc'},
    kt_ch_refine_failed: {title: 'Sửa văn chưa đạt'},
    kt_ch_findings: {title: '{k} chỗ máy thấy'},
    kt_ch_pending: {title: '{m} mục chờ duyệt'},

    /* Kiểm tra: Phát hiện */
    kt_density: {title: 'ưu tiên sửa {b}, nên xem {o} trên 1.000 chữ'},
    kt_not_checked: {title: 'Bản này chưa được dò lỗi văn.', body: 'Máy dò mỗi lần chương được lưu. Mở chương ở trang viết và lưu lại để máy dò.', button: 'Mở trang viết'},
    kt_open_para: {title: 'Mở đoạn {p} trong trang viết'},
    kt_skip: {title: 'Bỏ qua chỗ này'},
    kt_skipped: {title: 'Đã bỏ qua chỗ này.', body: 'Máy kiểm tra không nhắc lại chỗ này ở bản hiện tại của chương. Lưu một bản mới thì máy kiểm tra lại từ đầu, và chỗ này có thể hiện lại nếu chữ vẫn vậy.', button: 'Mở lại'},
    kt_reopened: {title: 'Đã mở lại. Chỗ này về lại danh sách cần xem.'},
    kt_auto_fixed_head: {title: 'Máy đã tự sửa ({k})', body: 'Bước Sửa văn đã sửa những chỗ này; bạn chỉ cần biết.'},
    kt_done_head: {title: 'Đã bỏ qua ({k})', body: 'Mở lại nếu đổi ý'},
    kt_resolved_row: {title: 'Bạn đánh dấu đã xử lý', body: 'Mở lại nếu chỗ này vẫn cần xem.'},
    kt_none: {title: 'Không còn chỗ nào cần xem', body: 'Máy kiểm tra không thấy gì thêm ở bản này của chương. Chỗ đã bỏ qua vẫn xem lại được ở dưới.'},
    kt_repeat_label: {title: 'Lặp nhiều lần: “{phrase}”'},
    kt_repeat_advice: {title: 'Cụm này xuất hiện nhiều lần trong chương. Đọc thấy vướng thì đổi cách nói ở vài chỗ. Nếu là tên đồ vật, con số hoặc bạn cố ý lặp thì bỏ qua được.'},
    kt_select_all: {title: 'Chọn tất cả ({k})'},
    kt_selected: {title: 'Đã chọn {k} chỗ'},
    kt_skip_many: {title: 'Bỏ qua {k} chỗ'},
    kt_skipped_many: {title: 'Đã bỏ qua {k} chỗ.', button: 'Mở lại'},
    kt_skip_repeat: {title: 'Bỏ qua cả cụm này'},

    /* Kiểm tra: Sửa văn lại */
    kt_refine_title: {title: 'Sửa văn chương {n}?'},
    kt_refine_body: {title: 'AI viết lại cả chương cho bớt lỗi văn, giữ nguyên nội dung. Bản sửa phải qua các cửa kiểm như khi viết; không qua thì chương giữ bản đang dùng.', body: 'Bản đang dùng vẫn còn trong Phiên bản của chương. Sửa xong, sổ truyện chưa đổi theo chữ mới; app sẽ nhắc lưu lại biên niên chương {n} trước khi lập dàn ý chương sau.'},
    kt_refine_button: {title: 'Sửa văn'},
    kt_refining: {title: 'Đang sửa văn chương {n}…', body: 'Xong thì kết quả hiện ngay ở trang này.'},
    kt_refined: {title: 'Đã sửa văn xong chương {n}.', body: 'Xem từng đoạn đã đổi ở So hai bản; đoạn nào bản trước hay hơn thì trả lại.', button: 'Xem So hai bản'},
    kt_refine_failed: {title: 'Sửa văn chương {n} chưa đạt, chương giữ bản cũ.', body: '{reason} Chương vẫn đọc và sửa tay bình thường; các chỗ máy thấy là của bản đang dùng.', button: 'Sửa lại'},
    kt_refine_fail_card: {title: 'Chương {n} vẫn giữ bản cũ'},
    kt_refine_locked: {title: 'Chỉ chương có chữ mới nhất được cho AI sửa lại.', body: 'Chương {n} đã có chương sau viết tiếp nên AI không sửa lại được; bạn vẫn sửa tay chữ chương này bình thường.'},
    kt_refine_busy: {title: 'Chương {n} đang có lượt viết chưa xong.', body: 'Chờ lượt viết xong, hoặc dừng nó ở trang viết, rồi sửa văn.'},
    kt_refine_empty: {title: 'Chương {n} chưa có chữ để sửa văn.'},
    kt_refine_debt_note: {title: 'Vì sửa văn chưa đạt, sổ truyện chưa tự ghi gì từ chương {n}; mọi thay đổi nằm trong một gói chờ bạn duyệt.', button: 'Xem gói ở Chờ duyệt'},
    kt_keep: {title: 'Giữ bản đang dùng'},
    kt_kept: {title: 'Đã giữ bản đang dùng của chương {n}.', body: 'Thẻ báo sửa văn chưa đạt chuyển vào nhóm Đã bỏ qua; mở lại được ở đó.'},
    kt_kept_reopened: {title: 'Đã mở lại. Thẻ báo sửa văn chưa đạt hiện lại.'},

    /* Kiểm tra: Chờ duyệt. Tên loại đề xuất dùng chung cho thẻ nhân vật và trang này. */
    pd_kind_core_change: {title: 'Sửa hồ sơ'},
    pd_kind_address_change: {title: 'Đổi xưng hô'},
    pd_kind_address_new: {title: 'Xưng hô cặp mới'},
    pd_kind_character_new: {title: 'Người mới'},
    pd_kind_debt_drop: {title: 'Bỏ chi tiết cần nhớ'},
    pd_kind_thread_close: {title: 'Đóng tuyến chính'},
    pd_kind_bond_new: {title: 'Thẻ đôi mới'},
    pd_kind_core_draft: {title: 'Hồ sơ soạn sẵn'},
    pd_kind_update_state_bundle: {title: 'Gói cập nhật sổ'},
    pd_solo_head: {title: 'Cần bạn xem riêng ({k})', body: 'Người mới, hồ sơ soạn sẵn, gói cập nhật sổ; mục có vẻ trùng tên đứng đầu'},
    pd_many_head: {title: 'Nhận được một lần ({k})', body: 'Các mục không phụ thuộc nhau'},
    pd_empty: {title: 'Không còn mục nào chờ duyệt ở chương {n}.'},
    pd_resave_note: {title: 'Lưu lại biên niên chương {n} thì các mục còn chờ ở đây, trừ người mới và hồ sơ soạn sẵn, được thay bằng đề xuất mới theo chữ đã sửa.'},
    pd_select_all: {title: 'Chọn {k} mục nhận được một lần'},
    pd_selected: {title: 'Đã chọn {k} mục'},
    pd_clear: {title: 'Bỏ chọn'},
    pd_batch_button: {title: 'Nhận {k} mục'},
    pd_batch_title: {title: 'Nhận {k} mục cùng lượt?'},
    pd_batch_note: {title: 'Mỗi mục ghi một dòng vào Sổ đã đổi. Hoàn tác được cả lượt nhận ở đó.'},
    pd_batch_done: {title: 'Đã nhận {k} mục. Hoàn tác cả lượt ở Sổ đã đổi.', button: 'Xem Sổ đã đổi'},
    pd_batch_failed: {title: 'Chưa nhận mục nào trong lượt này.', body: 'Mục "{item}" không nhận được: {reason} Bỏ chọn mục ấy rồi nhận lại các mục còn lại.'},
    pd_accepted: {title: 'Đã nhận. Dòng mới đã có ở Sổ đã đổi.', button: 'Xem Sổ đã đổi'},
    pd_accepted_edit: {title: 'Đã nhận bản bạn sửa. Dòng mới đã có ở Sổ đã đổi.', button: 'Xem Sổ đã đổi'},
    pd_skipped: {title: 'Đã bỏ qua. Sổ giữ nguyên, và mục này không quay lại Chờ duyệt.'},
    pd_tag_accepted: {title: 'Đã nhận'},
    pd_tag_accepted_batch: {title: 'Đã nhận cùng lượt'},
    pd_tag_skipped: {title: 'Đã bỏ qua'},
    pd_before_label: {title: 'Đang có'},
    pd_after_label: {title: 'Sau khi nhận'},
    pd_already: {title: 'Mục này đã được xử lý.', body: 'Có thể bạn vừa nhận hay bỏ nó ở thẻ nhân vật. Tải lại để thấy danh sách mới.', button: 'Tải lại'},
    pd_address_closed: {title: 'Xưng hô của cặp này đã đổi sau khi AI đề xuất, nên không nhận được mục này.', body: 'Xem cách gọi hiện tại ở phần Quan hệ và xưng hô của thẻ nhân vật; cần đổi thì đổi ở đó, rồi bỏ qua mục này.', button: 'Mở Xưng hô'},
    pd_debt_changed: {title: 'Chi tiết cần nhớ này đã đổi trạng thái, không bỏ được nữa.', body: 'Bỏ qua mục này; xem chi tiết ở màn Cốt truyện.'},
    pd_thread_changed: {title: 'Tuyến này đã đổi trạng thái, không đóng được nữa.', body: 'Bỏ qua mục này; xem tuyến ở màn Cốt truyện.'},
    pd_bond_warn: {title: 'Hai người chưa có xưng hô. Nhận thẻ đôi xong, đặt xưng hô ở phần Quan hệ và xưng hô của thẻ nhân vật.', button: 'Mở Xưng hô'},
    pd_new_dup: {title: 'Có vẻ trùng với {other}{desc}. Tên Việt hay trùng; nếu là hai người khác nhau thì giữ làm người mới.'},
    pd_new_do: {title: 'Làm theo lựa chọn'},
    pd_new_done_merge: {title: 'Đã gộp {name} vào {other}.'},
    /* Gói cập nhật sổ: khi Sửa văn chưa đạt, bước Cập nhật sổ truyện không tự ghi mà gom thành một gói chờ duyệt */
    pd_bundle_why: {title: 'Sửa văn chương {n} chưa đạt nên sổ chưa tự ghi.', body: 'Bước Cập nhật sổ truyện đã đọc bản đang dùng của chương và gom mọi thay đổi vào gói này. Nhận thì sổ ghi cả gói một lần, rồi từng dòng hiện ở Sổ đã đổi để hoàn tác riêng nếu cần; bỏ thì sổ giữ nguyên như trước chương {n}.'},
    pd_bundle_no_edit: {title: 'Gói chỉ nhận hoặc bỏ cả gói, không sửa từng dòng được. Muốn đổi một dòng thì nhận gói rồi hoàn tác dòng đó ở Sổ đã đổi, hoặc sửa thẳng ở thẻ nhân vật.'},
    pd_bundle_empty: {title: 'Gói không có thay đổi nào.', body: 'Nhận hay bỏ đều như nhau; bỏ cho gọn danh sách.'},
    pd_bundle_accept: {title: 'Nhận cả gói'},
    pd_bundle_dismiss: {title: 'Bỏ gói'},
    pd_bundle_accepted: {title: 'Đã ghi cả gói vào sổ. Từng dòng hiện ở Sổ đã đổi.', button: 'Xem Sổ đã đổi'},
    pd_bundle_dismissed: {title: 'Đã bỏ gói. Sổ giữ nguyên như trước chương {n}.'},
    pd_bundle_sub: {title: 'Sửa văn chưa đạt nên sổ chờ bạn nhận cả gói'},
    pd_bundle_counts_head: {title: 'Trong gói'},
    pd_bundle_count: {title: '{field}: {k}'},
    pd_bundle_redo: {title: 'Sửa tay chữ chương, hay cho AI sửa văn lại và đạt, rồi lưu lại biên niên thì sổ tự ghi như thường và gói này được bỏ đi.'},
    pd_bundle_drop_title: {title: 'Bỏ gói cập nhật sổ sau chương {n}?'},
    pd_bundle_drop_body: {title: 'Sổ truyện giữ nguyên như trước chương {n}: những gì chữ chương {n} kể không được ghi, và AI viết chương {next} theo sổ cũ.', body: 'Muốn có lại thì lưu lại biên niên chương {n} ở trang viết để máy soạn gói mới.'},
    pd_bundle_drop_button: {title: 'Bỏ gói'},
    pd_bundle_stale: {title: 'Chữ hay biên niên của chương {n} đã đổi sau khi gói được soạn, nên không nhận được gói này.', body: 'Bấm Lưu lại biên niên chương {n} ở trang viết để máy ghi sổ lại theo chữ hiện tại.', button: 'Mở trang viết'},
    pd_new_alias_label: {title: 'Khi gộp: giữ tên "{name}" làm tên gọi khác của {other}'},
    pd_new_done_merge_alias: {title: 'Đã gộp {name} vào {other}; "{name}" thành tên gọi khác của {other}.'},
    pd_core_draft_intro: {title: '{name} vừa được nâng lên hạng {tier}. Khi gộp {act}, AI soạn sẵn {k} trong 5 mục hồ sơ từ những gì truyện đã kể về người này; mục còn lại để trống vì truyện chưa có gì về nó.'},
    pd_core_draft_hint: {title: 'Xem, sửa và lưu ở thẻ của {name}, chỗ mọi phần hồ sơ nằm cạnh nhau. Chưa lưu thì hồ sơ giữ như cũ.'},
    pd_core_draft_open: {title: 'Mở thẻ để xem và sửa'},

    /* Kiểm tra: Sổ đã đổi */
    lg_filter: {title: 'Chỉ hiện các dòng về {name}.', button: 'Xem mọi dòng'},
    lg_review_head: {title: 'AI tóm lần cập nhật sổ', body: 'Vài câu ngắn: sổ đã ghi gì và vì sao'},
    lg_batch_head: {title: 'Bạn nhận {k} mục cùng lượt', body: 'lúc {time}', button: 'Hoàn tác cả lượt nhận'},
    lg_single_head: {title: 'Bạn nhận từng mục'},
    lg_ai_head: {title: 'AI cập nhật sổ sau chương {n}', body: 'lúc {time} · {k} dòng'},
    lg_empty: {title: 'Chương này chưa làm sổ đổi gì.', body: 'Sổ đổi khi bước Cập nhật sổ truyện chạy xong, hoặc khi bạn nhận một mục ở Chờ duyệt.'},
    lg_bundle_waiting: {title: 'Sổ chưa ghi gì từ chương {n}', body: 'Sửa văn chương {n} chưa đạt nên mọi thay đổi nằm trong gói chờ duyệt. Nhận gói thì các dòng hiện ở đây, hoàn tác được từng dòng.', button: 'Xem gói ở Chờ duyệt'},
    lg_bundle_head: {title: 'Bạn nhận gói cập nhật sổ sau chương {n}', body: 'lúc {time} · {k} dòng'},
    lg_no_update: {title: 'Chưa cập nhật sổ cho chương này.', body: 'Bước Cập nhật sổ truyện chạy ở cuối lượt viết. Chương viết tay thì bấm Lưu lại biên niên ở trang viết để máy ghi sổ.', button: 'Mở trang viết'},
    lg_undo: {title: 'Hoàn tác'},
    lg_undone_row: {title: 'Đã hoàn tác'},
    lg_undone: {title: 'Đã hoàn tác dòng này. Sổ trở về như trước dòng ấy.', body: 'Dòng đi kèm của cùng một việc, ví dụ đóng mục cũ và mở mục mới, cũng được hoàn tác.'},
    lg_locked: {title: 'Không hoàn tác được dòng này.', body: 'Mục này đã đổi tiếp sau lần ghi ấy, do bạn sửa tay hay do sổ của một chương sau ghi đè. Muốn đổi lại thì sửa thẳng ở thẻ nhân vật hay màn của mục đó.'},
    lg_locked_note: {title: 'Không hoàn tác được: bạn đã sửa tay mục này sau lần ghi ấy.'},
    lg_locked_note_later: {title: 'Không hoàn tác được: mục này đã đổi tiếp sau lần ghi ấy.'},
    lg_already: {title: 'Dòng này đã hoàn tác rồi.'},
    lg_undo_batch_title: {title: 'Hoàn tác cả lượt nhận {k} mục?'},
    lg_undo_batch_body: {title: 'Sổ trở về như trước lượt nhận lúc {time}, và các mục quay lại Chờ duyệt để bạn xem lại từng mục.', body: 'Mục nào đã đổi tiếp sau lượt nhận thì không hoàn tác được và giữ nguyên; app báo tên những mục ấy.'},
    lg_undo_batch_done: {title: 'Đã hoàn tác cả lượt nhận. {k} mục đã về Chờ duyệt.'},
    lg_undo_batch_partial: {title: 'Đã hoàn tác {k} trong {t} mục.', body: '{list} đã đổi tiếp sau lượt nhận nên giữ nguyên.'},
    lg_undo_batch_blocked: {title: 'Không hoàn tác được lượt nhận này.', body: 'Mọi mục của lượt đã đổi tiếp sau lượt nhận nên giữ nguyên. Muốn đổi lại thì sửa thẳng ở thẻ nhân vật hay màn của mục đó.'},

    /* Kiểm tra: So hai bản */
    cmp_gap: {title: '{k} đoạn giống nhau ({range}). Bấm để xem.'},
    cmp_para_none: {title: 'Không có đoạn này'},
    cmp_revert: {title: 'Trả đoạn này'},
    cmp_drop_added: {title: 'Bỏ đoạn thêm'},
    cmp_reverted: {title: 'Đã trả đoạn {p} về bản trước khi sửa văn.', body: 'App lưu thành một bản mới của chương; bản sửa văn vẫn còn trong Phiên bản.', button: 'Hoàn tác'},
    cmp_summary: {title: '{c} đoạn đổi, {a} đoạn thêm, {d} đoạn bị bỏ'},
    cmp_restore: {title: 'Dùng lại cả bản trước'},
    cmp_restore_title: {title: 'Dùng lại cả bản trước khi sửa văn?'},
    cmp_restore_body: {title: 'Chương {n} trở về bản lúc {time}. Bản sau khi sửa văn không mất, vẫn nằm trong Phiên bản của chương.', body: 'Sổ truyện chưa đổi theo; như mọi lần sửa tay, app sẽ nhắc lưu lại biên niên chương {n} trước khi lập dàn ý chương sau.'},
    cmp_restored: {title: 'Đã dùng lại bản trước khi sửa văn.', button: 'Hoàn tác'},
    cmp_no_refine_failed: {title: 'Chương {n} chưa có bản sửa văn nào được dùng, vì lần sửa văn gần nhất chưa đạt.'},
    cmp_no_refine: {title: 'Chương {n} chưa có bản sửa văn nào được dùng.', body: 'Khi bước Sửa văn thay chữ chương, hai bản hiện ở đây để bạn so.'},

    /* ---- Lượt 4a: Thế giới, Biên niên ----
       {k} số đếm, {title} tiêu đề mục, {what} tên phần vừa sửa, {d} ngày truyện,
       {n} số chương. */
    /* Hồ sơ bối cảnh */
    pf_saved: {title: 'Đã lưu hồ sơ bối cảnh. Bản trước nằm ở Lịch sử sửa.', body: 'Từ lần gọi AI sau, AI theo hồ sơ mới; chữ các chương đã viết giữ nguyên.'},
    pf_unset: {title: 'Chưa chọn'},
    pf_era_mismatch: {title: 'Truyện Việt Nam không chọn được thời Cận đại.', body: 'Chọn thời khác, hoặc đổi nếp sống sang Trung Hoa nếu truyện diễn ra thời ấy.'},
    pf_era_dropped: {title: 'Truyện Việt Nam không chọn được Cận đại, nên câu "Truyện diễn ra thời nào?" đã trở lại thành chưa chọn.'},
    pf_era_dropped_ai: {title: 'Truyện Việt Nam không chọn được Cận đại, nên câu "Truyện diễn ra thời nào?" đã trở lại thành để AI gợi ý.'},
    pf_no_elements: {title: 'Không có'},
    pf_pick_many: {title: 'Chọn được nhiều.'},
    pf_hint_transmigration: {title: 'Ba câu trên chọn theo nơi nhân vật tới sống.'},
    pf_hint_multi_world: {title: 'Ba câu trên chọn theo thế giới gốc, nơi truyện bắt đầu.'},
    pf_vn_fictional: {title: 'Việt Nam xưa hư cấu.', body: 'Triều đình, vua quan, tên nước, kinh thành đều do bạn đặt; không dùng triều đại, nhân vật, trận đánh có thật. Ghi tên nước, triều đại vào Sổ thiết lập và bật "Luôn đưa vào AI".', button: 'Mở Sổ thiết lập'},
    pf_day1_need: {title: 'Dương lịch cần ngày mở đầu.', body: 'Ghi ngày xảy ra chương đầu tiên, ví dụ 3/8/1971, hoặc chọn "Không lịch".'},
    pf_day1_invalid: {title: 'Ngày mở đầu chưa đúng.', body: 'Ghi theo kiểu ngày/tháng/năm, ví dụ 3/8/1971.'},
    pf_year_need_both: {title: 'Năm tự đặt cần cả số năm và cách ghi năm.', body: 'Điền cả hai ô, hoặc để trống cả hai để dùng năm dương lịch.'},
    pf_year_invalid: {title: 'Năm tự đặt phải là một số nguyên, ví dụ 3.'},
    pf_year_tpl_invalid: {title: 'Cách ghi năm cần đúng một chỗ {n} và không quá 60 ký tự.', body: 'Ví dụ: năm Thiên Bảo thứ {n}.'},
    pf_no_calendar_clears: {title: 'Chọn "Không lịch" thì khi lưu, app bỏ ngày mở đầu và năm tự đặt.'},
    pf_narr_none: {title: 'Sách chưa có nhân vật để chọn.', body: 'Thêm nhân vật ở trang Nhân vật rồi quay lại chọn người kể.', button: 'Mở trang Nhân vật'},
    pf_narr_trashed: {title: '{name} (đang ở thùng rác)'},
    pf_narr_unused: {title: 'Ngôi thứ hai không dùng người kể.'},
    pf_narr_invalid: {title: 'Người kể vừa chọn không còn trong sách.', body: 'Có thể người này vừa bị xóa hẳn. Chọn lại người kể rồi lưu.'},

    /* Điều luôn đúng */
    cn_count: {title: '{k} điều · khoảng {c} ký tự'},
    cn_empty: {title: 'Chưa có điều luôn đúng nào.', body: 'Ghi những điều AI không được viết trái suốt cả cuốn, mỗi điều một câu.'},
    cn_long: {title: 'Danh sách có {k} điều.', body: 'Danh sách dài làm AI khó nhớ hết và chiếm chỗ của những phần khác AI cần đọc. Nên giữ trong khoảng 12 điều; điều chỉ cần ở vài chương thì chuyển sang Sổ thiết lập.', button: 'Mở Sổ thiết lập'},
    cn_add_empty: {title: 'Gõ một câu trước khi thêm.'},
    cn_too_long: {title: 'Mỗi điều tối đa 500 ký tự.', body: 'Tách thành hai điều, hoặc chuyển phần giải thích sang Sổ thiết lập.'},
    cn_added: {title: 'Đã thêm điều số {k}.'},
    cn_saved: {title: 'Đã lưu điều số {k}. Bản trước nằm ở Lịch sử sửa.'},
    cn_top: {title: 'Đang ở đầu danh sách.'},
    cn_bottom: {title: 'Đang ở cuối danh sách.'},
    cn_trashed: {title: 'Đã bỏ điều số {k} vào thùng rác. AI không còn nhận điều này.', button: 'Hoàn tác'},
    cn_trash_link: {title: 'Thùng rác ({k})'},
    cn_trash_intro: {title: 'Điều bỏ vào đây không còn gửi cho AI. Lấy lại thì điều đó về cuối danh sách.'},
    cn_trash_row: {title: 'Bỏ ngày {date}'},
    cn_restored: {title: 'Đã lấy lại. Điều này về cuối danh sách, là điều số {k}.'},
    cn_purge_title: {title: 'Xóa hẳn điều "{text}"?'},
    cn_purge_body: {title: 'Việc này không lấy lại được.', body: 'Điều này mất khỏi thùng rác, kèm lịch sử sửa của nó.'},
    cn_purged: {title: 'Đã xóa hẳn.'},
    cn_secret_switch: {title: 'Bí mật của tác giả (bước Viết chương không nhận)'},

    /* Sổ thiết lập */
    lr_empty: {title: 'Chưa có mục nào.', body: 'Ghi những điều AI cần biết về nơi chốn, nếp sống, đồ vật của truyện, mỗi điều một mục.', button: 'Viết mục đầu tiên'},
    lr_no_match: {title: 'Không có mục nào khớp.', body: 'Tìm theo tiêu đề; không cần gõ dấu.'},
    lr_group: {title: 'Mục này chỉ để xếp các mục con.', body: 'Muốn AI nhận một điều ở mọi chương thì bật "Luôn đưa vào AI" ở đúng mục con ấy.'},
    lr_no_content_ai: {title: 'Mục này chưa có nội dung, nên AI chỉ nhận được cái tên.', body: 'Viết vài câu để AI biết nó là gì; có thể bắt đầu từ khuôn "{tpl}".', button: 'Viết nội dung'},
    lr_no_content: {title: 'Mục này chưa có nội dung.', body: 'Mục đang tắt "Luôn đưa vào AI" và chưa có nội dung nên chưa gửi cho AI. Viết khi cần.', button: 'Viết nội dung'},
    lr_by_chronicle: {title: 'Biên niên thêm sau chương {n}', body: 'Bước Biên niên thấy nơi này trong chữ chương {n} nên thêm mục, để tắt "Luôn đưa vào AI". Thấy sai thì hoàn tác ở trang Kiểm tra, thẻ Sổ đã đổi.', button: 'Xem ở Sổ đã đổi'},
    lr_last_edit: {title: 'Sửa lần cuối lúc {time}.'},
    lr_never_edited: {title: 'Bạn chưa sửa mục này lần nào.'},
    lr_saved: {title: 'Đã lưu "{title}". Bản trước nằm ở Lịch sử sửa.'},
    lr_added: {title: 'Đã thêm mục "{title}".'},
    lr_title_empty: {title: 'Mục cần có tiêu đề.'},
    lr_title_long: {title: 'Tiêu đề tối đa 200 ký tự.'},
    lr_content_long: {title: 'Nội dung tối đa 10.000 ký tự.', body: 'Tách bớt thành mục con.'},
    lr_parent_self: {title: 'Không chọn được mục cha là chính mục này hay một mục con của nó.'},
    lr_depth: {title: 'Cây mục chỉ sâu tối đa năm tầng.', body: 'Chọn mục cha ở tầng nông hơn.'},
    lr_trashed: {title: 'Đã bỏ "{title}" vào thùng rác.', body: 'Mục không còn gửi cho AI. Lấy lại ở cuối danh sách mục.', button: 'Hoàn tác'},
    lr_trashed_branch: {title: 'Đã bỏ "{title}" và {k} mục con vào thùng rác.', body: 'Cả nhánh không còn gửi cho AI. Lấy lại thì cả nhánh về chỗ cũ.', button: 'Hoàn tác'},
    lr_trash_intro: {title: 'Mục bỏ vào đây không còn gửi cho AI. Lấy lại thì mục về đúng chỗ cũ, kèm các mục con đã bỏ cùng nó.'},
    lr_trash_row: {title: '{path} · bỏ ngày {date}'},
    lr_trash_row_kids: {title: '{path} · bỏ ngày {date} · kèm {k} mục con'},
    lr_trash_row_no_date: {title: '{path}'},
    lr_trash_empty: {title: 'Thùng rác trống.'},
    lr_restored: {title: 'Đã lấy lại "{title}" về chỗ cũ.'},
    lr_restored_branch: {title: 'Đã lấy lại "{title}" cùng {k} mục con.'},
    lr_restore_parent_first: {title: 'Mục cha "{parent}" cũng đang ở thùng rác.', body: 'Lấy lại "{parent}" trước, rồi lấy lại mục này.'},
    lr_purge_title: {title: 'Xóa hẳn mục "{title}"?'},
    lr_purge_body: {title: 'Việc này không lấy lại được.', body: 'Mục mất hẳn, kèm lịch sử sửa của nó.'},
    lr_purge_body_branch: {title: 'Việc này không lấy lại được.', body: 'Mục và {k} mục con mất hẳn, kèm lịch sử sửa của chúng.'},
    lr_purged: {title: 'Đã xóa hẳn "{title}".'},

    /* Lịch sử sửa thế giới. {kind} là phần (Hồ sơ bối cảnh, Điều luôn đúng, Sổ thiết lập). */
    hs_empty: {title: 'Chưa có lần sửa nào.', body: 'Mỗi lần bạn sửa hồ sơ bối cảnh, điều luôn đúng hay Sổ thiết lập, một dòng sẽ hiện ở đây.'},
    hs_filter_empty: {title: 'Chưa có lần sửa nào ở phần này.'},
    hs_src_edit: {title: 'Bạn sửa'},
    hs_src_add: {title: 'Thêm mới'},
    hs_src_trash: {title: 'Bỏ vào thùng rác'},
    hs_src_untrash: {title: 'Lấy lại từ thùng rác'},
    hs_src_restore: {title: 'Khôi phục bản {date}'},
    hs_sum_add: {title: 'Thêm mới: {to}'},
    hs_sum_drop: {title: 'Bỏ: {from}'},
    hs_sum_field: {title: '{label}: {from} → {to}'},
    hs_sum_change: {title: '{from} → {to}'},
    hs_sum_change_more: {title: '{from} → {to}, và {k} chỗ khác'},
    hs_gone: {title: 'mục đã xóa hẳn'},
    hs_legend: {title: 'Chữ bỏ có gạch ngang, chữ thêm có gạch dưới.'},
    hs_none_before: {title: 'Chưa có'},
    hs_none_after: {title: 'Đã bỏ'},
    hs_restore_title: {title: 'Khôi phục bản trước của "{what}"?'},
    hs_restore_body: {title: '{kind} "{what}" trở về như trước lần sửa lúc {time}.', body: 'Bản đang dùng vẫn còn trong lịch sử, nên bạn quay lại được. Từ lần gọi AI sau, AI dùng bản đã khôi phục; chữ các chương đã viết không đổi.', button: 'Khôi phục'},
    hs_restored: {title: 'Đã khôi phục. Lần khôi phục này cũng có trong lịch sử.'},
    hs_restore_trashed: {title: 'Mục này đang ở thùng rác.', body: 'Lấy lại mục trước, rồi mới khôi phục bản cũ của nó.'},
    hs_restore_same: {title: 'Bản trước này giống bản đang dùng.', body: 'Không có gì để khôi phục.'},
    hs_restore_parent_gone: {title: 'Mục cha cũ không còn dùng được.', body: 'Mục cha ấy đang ở thùng rác hoặc đã xóa hẳn, nên mục này ở nguyên chỗ hiện tại.'},
    hs_char_note: {title: 'Lịch sử sửa hồ sơ của từng nhân vật nằm ở thẻ của người đó, phần "Lịch sử sửa".'},
    hs_chronicle_note: {title: 'Nơi chốn do Biên niên tự thêm vào Sổ thiết lập không nằm ở đây mà ở trang Kiểm tra, thẻ Sổ đã đổi.', button: 'Mở Sổ đã đổi'},

    /* Biên niên */
    bn_empty: {title: 'Biên niên còn trống.', body: 'Viết xong chương đầu, bước Biên niên sẽ ghi các việc của chương vào đây. Việc xảy ra trước khi mở truyện thì bạn thêm bằng tay.', button: 'Thêm sự kiện'},
    bn_act_row: {title: 'chương {chapters} · {k} sự kiện'},
    bn_act_row_hi: {title: 'chương {chapters} · {k} sự kiện, {h} quan trọng'},
    bn_act_filter_empty: {title: 'Không có sự kiện nào khớp bộ lọc trong hồi này.'},
    bn_prestory: {title: 'Trước khi mở truyện ({k})', body: 'Việc xảy ra trước ngày truyện 1, không có trên trang.'},
    bn_day_label: {title: 'Ngày {d}'},
    bn_day_about: {title: 'Khoảng ngày {d}'},
    bn_day_unknown: {title: 'Không rõ ngày'},
    bn_tag_spy: {title: '{name} biết lén'},
    bn_tag_linked: {title: 'gắn với: {item}'},
    bn_tag_pinned: {title: 'Đã ghim'},
    bn_tag_manual: {title: '{level}, do bạn đặt'},
    bn_tag_digested: {title: 'đã vào tóm tắt hồi', body: 'Hồi này đã gộp, nên AI nhớ các việc của hồi qua bản tóm tắt hồi. Việc đã ghim, việc còn gắn với mục tiêu, tuyến hay mạch ngầm đang mở, và việc mà cảnh sắp viết nói tới thì vẫn được nhắc riêng.'},
    bn_tag_retired: {title: 'Tạm quên', body: 'Việc phụ đã {k} chương không được dùng tới, nên app thôi đưa vào danh sách nhắc thường xuyên; cảnh nào nói tới thì vẫn tìm lại được. Ghim hay đặt là quan trọng thì app nhớ lại việc này ở lần tính lại sau.'},
    bn_added: {title: 'Đã thêm sự kiện.'},
    bn_saved: {title: 'Đã lưu sự kiện.'},
    bn_pinned: {title: 'Đã ghim. Việc này không bị tạm quên và được ưu tiên khi chuẩn bị cảnh.'},
    bn_unpinned: {title: 'Đã bỏ ghim.'},
    bn_set_important: {title: 'Đã đặt là quan trọng.'},
    bn_trashed: {title: 'Đã bỏ sự kiện vào thùng rác. AI không còn dùng việc này.', button: 'Hoàn tác'},
    bn_restored: {title: 'Đã lấy lại sự kiện.'},
    bn_trash_row: {title: 'chương {n} · bỏ ngày {date}'},
    bn_trash_chapter: {title: 'chương {n}'},
    bn_trash_date: {title: 'bỏ ngày {date}'},
    bn_group_no_chapter: {title: 'Việc không gắn chương ({k})', body: 'Việc bạn tự ghi mà chưa gắn chương nào, và việc ngoài trang xảy ra sau khi mở truyện.'},
    bn_group_no_act: {title: 'Chưa thuộc hồi nào'},
    bn_purge_title: {title: 'Xóa hẳn sự kiện "{text}"?'},
    bn_purge_body: {title: 'Việc này không lấy lại được.', body: 'Sự kiện mất hẳn, kèm các chỗ nó được gắn với mục tiêu, tuyến truyện hay mạch ngầm.'},
    bn_purged: {title: 'Đã xóa hẳn sự kiện.'},
    bn_what_empty: {title: 'Ghi việc đã xảy ra trước khi lưu.'},
    bn_what_long: {title: 'Mỗi sự kiện tối đa 3.000 ký tự.', body: 'Tách thành vài sự kiện nhỏ hơn.'},
    bn_day_invalid: {title: 'Ngày truyện phải là một số nguyên, ví dụ 16, 0 hay -30.'},
    bn_day_sure_rule: {title: 'Ngày và độ chắc chưa khớp.', body: 'Không rõ ngày thì để trống ô Ngày truyện; có ngày thì chọn "Chắc chắn" hoặc "Khoảng".'},
    bn_spy_same: {title: '{name} đã có trong Nhân vật liên quan.', body: 'Người biết lén là người không có mặt trong việc. Bỏ tên ở một trong hai ô.'},
    bn_offstage_need_link: {title: 'Việc ngoài trang cần gắn một mục mạch ngầm.', body: 'Chọn mục ở ô "Gắn với mục mạch ngầm". Việc ngoài trang không gắn với chương nào.'},
    bn_offstage_no_items: {title: 'Chưa có mục mạch ngầm nào để gắn.', body: 'Thêm mục ở màn Mạch ngầm trước, rồi ghi việc ngoài trang.', button: 'Mở Mạch ngầm'},
    bn_chapter_trashed: {title: 'Chương {n} (đang ở thùng rác)'},
    bn_backward: {title: 'Ngày lùi ở chương {n}.', body: 'Chương {n} bắt đầu ngày {d}, sớm hơn ngày bắt đầu của chương {p} (ngày {pd}). Sửa ngày của chương {n} trong trang viết; nếu chương là hồi tưởng hay giấc mơ thì đặt tầng truyện của chương là "Giấc mơ, hồi tưởng", app sẽ thôi báo.', button: 'Mở chương {n}'},
    bn_days_title: {title: 'Ngày truyện của các chương và mốc lịch'},
    bn_days_none: {title: 'chưa có ngày'},
    bn_days_backward: {title: 'lùi ngày'},
    bn_days_note: {title: 'Ngày của chương do bước Biên niên ghi theo các cảnh của chương (trừ cảnh hồi tưởng); sửa trong trang viết.'},
    bn_mark_added: {title: 'Đã thêm mốc ngày {d}.'},
    bn_mark_saved: {title: 'Đã lưu mốc ngày {d}.'},
    bn_mark_dup: {title: 'Ngày {d} đã có mốc "{label}".', body: 'Mỗi ngày chỉ có một mốc. Sửa mốc đang có nếu muốn đổi nhãn.'},
    bn_mark_label_empty: {title: 'Ghi nhãn cho mốc, ví dụ "Tết".'},
    bn_mark_label_long: {title: 'Nhãn mốc tối đa 100 ký tự.'},
    bn_mark_purge_title: {title: 'Xóa mốc ngày {d}?'},
    bn_mark_purge_body: {title: 'Mốc "{label}" bị xóa hẳn.', body: 'Các sự kiện của ngày ấy vẫn giữ nguyên.'},
    bn_mark_deleted: {title: 'Đã xóa mốc ngày {d}.'},
    bn_recent: {title: 'Bốn sự kiện gần nhất'},
    bn_bound_title: {title: 'Ranh giới của chương {next}'},
    bn_bound_follow: {title: 'Cần đón tiếp'},
    bn_bound_plan: {title: 'Theo kế hoạch'},
    bn_bound_not_yet: {title: 'Chưa được xảy ra'},
    bn_bound_stage: {title: 'Chặng {i} của hồi {n}: {title}'},
    bn_bound_gate_chapter: {title: 'Chưa giải "{title}" (không giải trước chương {c}).'},
    bn_bound_gate_act: {title: 'Chưa giải "{title}" (không giải trước hồi {n}).'},
    bn_bound_gate_more: {title: 'và {k} mục nữa ở Mạch ngầm'},
    bn_bound_none: {title: 'Chưa có gì để giữ cho chương {next}.', body: 'Các dòng này hiện khi chương trước đã có chữ, hồi đã có các chặng, hoặc mạch ngầm có luật "không giải trước".'},

    /* ---- Lượt 4b: Cốt truyện ----
       {n} số hồi hay arc, {c} số chương, {next} chương sắp viết, {k} số đếm,
       {title} tên mục, {field} tên ô, {names} danh sách tên, {date} ngày. */
    /* Arc và hồi */
    ah_empty: {title: 'Chưa có arc hay hồi nào.', body: 'Viết chương đầu thì app tự tạo arc 1 và hồi 1. Muốn định hướng trước thì thêm một arc rồi cho AI chia hồi.', button: 'Thêm arc'},
    ah_next_no_active: {title: 'Chưa có hồi nào đang viết. Không có việc gì cần làm.'},
    ah_plan_missing: {title: 'Hồi {n} chưa có {what}.', body: 'Lập trước khi viết chương {c}, để AI biết hồi này đi về đâu và xoay quanh ai.', button: 'AI chia chặng'},
    ah_progress: {title: 'Hồi này có {k} trong {p} chương dự kiến; đã giải {a} trong {b} mạch ngầm chính.', body: 'App gợi ý đóng hồi khi đã giải từ bốn phần năm số mạch ngầm chính, hoặc khi hồi đủ số chương dự kiến.'},
    ah_length_hint: {title: 'Hồi này đã có {k} chương, đủ số chương dự kiến.', body: 'Xem lại việc của hồi đã xong chưa; xong thì đóng hồi để chương mới thuộc hồi sau.', button: 'Đóng hồi…'},
    ah_close_hint: {title: 'Đã giải {a} trong {b} mạch ngầm chính của hồi, có thể đóng hồi.', button: 'Đóng hồi…'},
    ah_arc_close_hint: {title: 'Mọi hồi của arc đã đóng, có thể đóng arc.', button: 'Đóng arc…'},
    ah_field_too_long: {title: '{field} tối đa {max} ký tự.', body: 'Viết gọn lại; chi tiết dài nên để ở các chặng hay ở Sổ thiết lập.'},
    ah_count_invalid: {title: 'Số chương dự kiến phải là số nguyên từ 1 trở lên, hoặc để trống.'},
    ah_save_title: {title: 'Lưu kế hoạch hồi {n}?'},
    ah_save_impact: {title: 'Bạn đổi phần "{field}". Những chỗ đang dựa trên phần cũ:'},
    ah_impact_stage: {title: 'Chặng {k}: "{title}"', body: 'Đánh dấu "Cần xem lại".'},
    ah_impact_outline: {title: 'Dàn ý chương {c} (đang chờ bạn duyệt)', body: 'Đánh dấu "Cần xem lại".'},
    ah_impact_written: {title: 'Chương {a}–{b} đã viết', body: 'Chữ không đổi.'},
    ah_save_note: {title: 'App không tự viết lại chỗ nào; bạn xem và quyết từng chỗ.', button: 'Lưu và đánh dấu'},
    ah_saved: {title: 'Đã lưu kế hoạch hồi {n}.', body: '{k} chỗ dựa trên phần cũ được đánh dấu "Cần xem lại". App không tự viết lại chỗ nào.'},
    ah_saved_plain: {title: 'Đã lưu kế hoạch hồi {n}.'},
    ah_stages_saved: {title: 'Đã lưu các chặng của hồi {n}.'},
    ah_impact_written_one: {title: 'Chương {a} đã viết', body: 'Chữ không đổi.'},
    ah_review_outline_kept: {title: 'Đã giữ dàn ý chương {c} như cũ.'},
    ah_stage_span: {title: 'chương {from}–{to}'},
    ah_stage_span_one: {title: 'chương {from}'},
    ah_stage_done: {title: 'đã viết'},
    ah_stage_waiting: {title: 'dàn ý chờ duyệt'},
    ah_stage_current: {title: 'đang viết tới'},
    ah_stage_upcoming: {title: 'chưa viết'},
    ah_stage_no_count: {title: 'Chặng này chưa ghi số chương.', body: 'Ghi ở đầu dòng, ví dụ "Chặng 2 (3 chương): …", để app biết từ chặng này trở đi ứng với chương nào.'},
    ah_stages_none: {title: 'Chưa có chặng nào.'},
    ah_count_dialog: {title: 'Đổi số chương dự kiến của hồi {n}', button: 'Bỏ số dự kiến'},
    ah_count_cleared: {title: 'Hồi {n} không còn đặt số chương dự kiến.', body: 'App coi như 15 chương khi nhắc bạn xem lại độ dài của hồi.'},
    ah_act_added: {title: 'Đã thêm hồi {n} ở trạng thái Dự định.'},
    ah_arc_added: {title: 'Đã thêm arc {n} ở trạng thái Dự định.'},
    ah_arc_saved: {title: 'Đã lưu arc {n}.'},
    ah_arc_opened: {title: 'Đã chuyển arc {n} sang Đang viết.'},
    ah_arc_closed: {title: 'Đã đóng arc {n}.', body: 'Bấm "Gộp arc" để AI tóm lại cả arc cho các arc sau đọc.', button: 'Gộp arc'},
    ah_arc_reopened: {title: 'Đã mở lại arc {n}.'},
    ah_arc_deleted: {title: 'Đã xóa arc.'},
    ah_cons_arc_running: {title: 'AI đang gộp arc {n}. Bản tóm tắt cũ vẫn giữ tới khi bản mới xong.'},
    ah_ai_arc_running: {title: 'AI đang đề xuất chia hồi cho arc {n}…'},
    ah_review_label: {title: 'Cần xem lại', body: 'Kế hoạch của hồi vừa đổi phần {field}. Chỗ này chưa đổi theo.'},
    ah_review_kept: {title: 'Đã giữ chặng {k} như cũ.'},
    ah_count_title: {title: 'Đổi hồi {n} từ {a} thành {b} chương?', body: 'Chỉ đổi số chương dự kiến của hồi; không chương nào bị tạo hay xóa. Chương thật vẫn được tạo khi bạn viết, và AI dùng con số này để biết chương đang ở đâu trong hồi.', button: 'Đổi thành {b} chương'},
    ah_count_row_keep: {title: 'Giữ trong dự kiến'},
    ah_count_row_add: {title: 'Thêm vào dự kiến'},
    ah_count_row_drop: {title: 'Bỏ khỏi dự kiến', body: 'Chương này chưa có gì nên không mất gì.'},
    ah_count_below_written: {title: 'Hồi đã có {k} chương, nhiều hơn số dự kiến mới.', body: 'Không chương nào bị xóa; dòng hồi sẽ nhắc bạn xem lại việc của hồi đã xong chưa.'},
    ah_count_done: {title: 'Hồi {n} nay dự kiến {b} chương ({from}–{to}).'},
    ah_close_title: {title: 'Đóng hồi {n}?'},
    ah_close_title_unwritten: {title: 'Đóng hồi {n} khi chương {c} chưa viết?'},
    ah_close_body: {title: 'Đóng hồi thì chương mới sẽ thuộc hồi sau. Tóm tắt của hồi làm riêng: sau khi đóng, bấm "Gộp hồi".'},
    ah_close_open_debts: {title: 'Hồi còn {k} mạch ngầm chính chưa giải: {names}.'},
    ah_close_note: {title: 'Mở lại hồi được, miễn lúc ấy chưa có hồi khác đang viết.', button: 'Đóng hồi'},
    ah_close_button_anyway: {title: 'Vẫn đóng hồi'},
    ah_closed: {title: 'Đã đóng hồi {n}. Chương mới sẽ thuộc hồi {m}.', body: 'Bấm "Gộp hồi" để AI tóm lại hồi {n} cho các chương sau đọc.', button: 'Gộp hồi'},
    ah_close_arc_title: {title: 'Đóng arc {n}?', body: 'Mọi hồi của arc đã đóng. Đóng xong, bấm "Gộp arc" để AI tóm lại cả arc.', button: 'Đóng arc'},
    ah_close_arc_locked: {title: 'Arc còn hồi chưa đóng.', body: 'Đóng các hồi trước rồi mới đóng arc.'},
    ah_close_need_active: {title: 'Chỉ đóng được arc hay hồi đang viết.'},
    ah_arc_report: {title: 'Khi đóng arc: còn {k} tuyến đang mở{names}; arc này mở mới {a} tuyến và khép {b} tuyến.'},
    ah_arc_report_debts: {title: 'Còn {k} mạch ngầm chính chưa giải: {names}.'},
    ah_reopened: {title: 'Đã mở lại hồi {n}. Chương mới sẽ thuộc hồi này.'},
    ah_reopen_blocked: {title: 'Đang có hồi khác đang viết, nên chưa mở lại được.', body: 'Đóng hồi đang viết trước, rồi mở lại hồi này.'},
    ah_reopen_arc_other: {title: 'Đang có arc khác đang viết, nên chưa mở lại được.', body: 'Đóng arc đang viết trước, rồi mở lại arc này.'},
    ah_opened: {title: 'Đã chuyển hồi {n} sang Đang viết. Chương mới sẽ thuộc hồi này.'},
    ah_open_blocked: {title: 'Sách đang có một hồi đang viết.', body: 'Đóng hồi ấy trước rồi mới mở viết hồi này.'},
    ah_open_arc_closed: {title: 'Hồi này thuộc một arc đã đóng nên không mở viết được.', body: 'Mở lại arc trước, hoặc thêm hồi vào arc đang viết.'},
    ah_delete_title: {title: 'Xóa hẳn hồi dự định "{title}"?', body: 'Hồi chưa có chương nào. Việc này không hoàn tác được.', button: 'Xóa hồi'},
    ah_delete_locked: {title: 'Hồi đã có chương nên không xóa được.'},
    ah_delete_need_planned: {title: 'Chỉ xóa được hồi còn ở trạng thái Dự định.'},
    ah_delete_arc_title: {title: 'Xóa hẳn arc "{title}" cùng các hồi dự định bên trong?', body: 'Việc này không hoàn tác được.', button: 'Xóa arc'},
    ah_delete_arc_locked: {title: 'Chỉ xóa được arc khi mọi hồi bên trong còn Dự định và chưa có chương.'},
    ah_deleted: {title: 'Đã xóa hồi.'},
    ah_cons_none: {title: 'Chưa gộp'},
    ah_cons_redo: {title: 'Cần gộp lại', body: 'Tóm tắt của một chương trong hồi đã đổi sau lần gộp, thường vì chương được sửa rồi lưu lại biên niên. Gộp lại để tóm tắt hồi theo chữ mới.', button: 'Gộp lại'},
    ah_cons_running: {title: 'AI đang gộp hồi {n}. Bản tóm tắt cũ vẫn giữ tới khi bản mới xong.'},
    ah_cons_done: {title: 'Đã gộp hồi {n}.', body: 'AI đã viết tóm tắt hồi và tóm tắt arc tới nay, viết lại phần "Con người lúc này" của nhân vật, và gộp các việc phụ của hồi trong Biên niên vào tóm tắt. Nhân vật vừa nâng hạng có hồ sơ soạn sẵn chờ duyệt ở trang Kiểm tra.'},
    ah_cons_arc_done: {title: 'Đã gộp arc {n}.', body: 'AI đã viết tóm tắt arc và tóm tắt toàn truyện tới nay.'},
    ah_cons_failed: {title: 'Chưa gộp được: AI trả kết quả sai khuôn hai lần liền.', body: 'Bản tóm tắt cũ vẫn giữ. Bấm gộp lại để thử; nếu lỗi lặp lại, xem chi tiết ở Lần gọi AI.', button: 'Thử gộp lại'},
    ah_ai_running: {title: 'AI đang đề xuất cho hồi {n}…'},
    ah_ai_done: {title: 'AI đã đề xuất cho hồi {n}.', body: 'Xem từng phần rồi nhận hoặc bỏ qua. Chưa có gì được ghi.'},
    ah_ai_arc_done: {title: 'AI đã đề xuất {k} hồi cho arc {n}.', body: 'Nhận hồi nào thì app tạo hồi ấy ở trạng thái Dự định.'},
    ah_ai_invalid: {title: 'AI trả {k} mục không dùng được (thiếu chỗ dựa, sai loại hay sai khuôn); app đã bỏ các mục ấy.'},
    ah_prop_stage_replace: {title: 'Thay các chặng đang có?', body: 'Hồi này đã có {k} chặng. Nhận đề xuất thì toàn bộ chặng cũ được thay bằng chặng mới.', button: 'Thay các chặng'},
    ah_prop_debt_new: {title: 'Nhận thì app thêm một mục Phục bút mức Chính và gắn vào hồi này.'},
    ah_prop_debt_existing: {title: 'Nhận thì mục thành mức Chính, gắn vào hồi này, và lời giải dự kiến được nối thêm.'},
    ah_prop_cast_note: {title: 'Nhận thì danh sách được ghi vào Vai trong hồi; sửa từng người ở đó.'},
    ah_prop_too_many: {title: 'Có {k} mục loại "{kind}"; mỗi loại nên giữ tối đa 2.'},
    ah_prop_accepted: {title: 'Đã nhận.'},
    ah_prop_dismissed: {title: 'Đã bỏ qua.'},
    ah_prop_all_done: {title: 'Đã nhận cả {k} phần cho hồi {n}.'},
    ah_prop_rest_done: {title: 'Đã nhận nốt phần còn lại cho hồi {n}.'},
    ah_prop_need_act: {title: 'Nhận hồi này trước rồi mới nhận mạch ngầm của nó.'},
    ah_prop_debt_closed: {title: 'Mục mạch ngầm này không còn mở.', body: 'Có thể bạn vừa đánh dấu đã giải hay đã bỏ. Bỏ qua phần đề xuất này.'},
    ah_prop_content_empty: {title: 'Nội dung mạch ngầm không được để trống.'},
    ah_prop_revise_empty: {title: 'Nội dung sửa không được để trống.'},
    ah_nlf_dropped: {title: 'Đã bỏ mục "{title}". Mở lại được ở nhóm cuối của màn Mạch ngầm.'},
    ah_nlf_kept: {title: 'Đã giữ lại mục "{title}".'},

    /* Tuyến truyện */
    th_empty: {title: 'Chưa có tuyến truyện nào.', body: 'Thêm tuyến khi bạn muốn AI giữ một mạch chuyện qua nhiều chương. Dàn ý cũng có thể đề xuất tuyến mới để bạn nhận khi duyệt dàn ý.', button: 'Thêm tuyến'},
    th_added: {title: 'Đã thêm tuyến "{title}".'},
    th_saved: {title: 'Đã lưu tuyến. Bước Lập dàn ý nhận bản mới từ chương sau.'},
    th_title_empty: {title: 'Tiêu đề không được để trống.'},
    th_title_long: {title: 'Tiêu đề tối đa 200 ký tự.'},
    th_content_long: {title: 'Nội dung tối đa 10.000 ký tự.'},
    th_q_long: {title: 'Câu hỏi của tuyến tối đa 1.000 ký tự.'},
    th_ch_invalid: {title: 'Chương mở và chương đóng phải là số nguyên từ 1 trở lên, hoặc để trống.'},
    th_parent_invalid: {title: 'Không chọn được tuyến cha là chính tuyến này hay một tuyến con của nó.'},
    th_depth: {title: 'Cây tuyến sâu tối đa 5 tầng.', body: 'Chọn một tuyến cha ở tầng cao hơn.'},
    th_parent_trashed: {title: 'Lấy lại tuyến này trước khi đổi tuyến cha.'},
    th_move_both: {title: 'Đổi tuyến cha và đổi thứ tự làm riêng từng lần.'},
    th_move_watch: {title: 'Nhóm Cần để ý tự xếp tuyến cần xem trước lên đầu, nên không đổi thứ tự ở đây được.'},
    th_ai_source: {title: 'AI đề xuất'},
    th_done: {title: 'Đã đánh dấu tuyến "{title}" đã xong. AI thôi nhận tuyến này.', button: 'Mở lại'},
    th_paused: {title: 'Đã tạm gác tuyến "{title}". AI thôi nhận tuyến cho tới khi bạn mở lại.', button: 'Mở lại'},
    th_reopened: {title: 'Đã mở lại tuyến "{title}".'},
    th_trash_title: {title: 'Bỏ tuyến "{title}" vào thùng rác?', body: 'Tuyến có {k} tuyến con; chúng vào thùng rác cùng. Lấy lại được.', button: 'Bỏ vào thùng rác'},
    th_trashed: {title: 'Đã bỏ {k} tuyến vào thùng rác.', button: 'Hoàn tác'},
    th_restore_parent_first: {title: 'Tuyến cha đang ở thùng rác.', body: 'Lấy lại tuyến cha trước, rồi lấy lại tuyến này.'},
    th_restored: {title: 'Đã lấy lại tuyến "{title}" cùng các tuyến con của nó.'},
    th_purge_title: {title: 'Xóa hẳn tuyến "{title}"?', body: 'Các tuyến con cũng bị xóa hẳn. Việc này không hoàn tác được.', button: 'Xóa hẳn'},
    th_dormant: {title: '{k} chương chưa tiến'},
    th_overdue: {title: 'quá chương đóng {c}'},
    th_last: {title: 'gần nhất chương {n}'},
    th_not_started: {title: 'chưa lên trang'},
    th_chapters: {title: 'Có ở chương {list}.'},
    th_chapters_none: {title: 'Chưa có dàn ý nào nhắc tới tuyến này.'},
    th_count_main: {title: 'Đang có {k} tuyến chính đang viết; nên không quá {cap}.', body: 'Cân nhắc gộp hay khép bớt một tuyến chính.'},
    th_count_sub: {title: 'Đang có {k} tuyến phụ đang viết; nên không quá {cap}.', body: 'Cân nhắc khép bớt tuyến phụ đã xong việc.'},

    /* Mạch ngầm */
    mn_empty: {title: 'Chưa có mục mạch ngầm nào.', body: 'Thêm một phục bút khi bạn cài một chi tiết định giải về sau. Dàn ý cũng có thể đề xuất mục mới để bạn nhận khi duyệt dàn ý.', button: 'Thêm mục'},
    mn_filter_empty: {title: 'Không có mục nào thuộc loại này.'},
    mn_added: {title: 'Đã thêm mục "{title}".'},
    mn_saved: {title: 'Đã lưu mục.'},
    mn_content_empty: {title: 'Nội dung thật không được để trống.'},
    mn_num_invalid: {title: '{field} phải là số nguyên từ 1 trở lên, hoặc để trống.'},
    mn_overdue: {title: 'Ưu tiên sửa · quá hạn chương {c}'},
    mn_due_soon: {title: 'Nên xem · sắp tới hạn chương {c}'},
    mn_stale: {title: 'Nên xem · {k} chương chưa nhắc'},
    mn_plants: {title: 'Đã gieo {a} trong {b} lần'},
    mn_planted_late: {title: 'Mục chính "{title}" gieo lần đầu ở chương {a} mà hạn là chương {b}, cách nhau chưa tới 5 chương.', body: 'Người đọc khó kịp nhớ. Dời hạn ra xa hơn để kịp gieo thêm.'},
    mn_arc_closed_open: {title: '{arc} đã đóng mà còn {k} mạch ngầm chính chưa giải: {names}.'},
    mn_major_cap: {title: 'Đang có {k} mục chính đang mở; nên không quá {cap}.', body: 'Giải hay hạ bớt một mục chính trước khi mở thêm.'},
    mn_acts_imbalance: {title: 'Hồi {n} gieo {a} mục mới mà mới giải {b}.', body: 'Người đọc dễ thấy truyện chỉ treo câu hỏi. Cân nhắc giải bớt một mục cũ trước khi gieo thêm.'},
    mn_chk_head: {title: 'Trên trang, tới chương {n}'},
    mn_chk_default: {title: 'mặc định theo mức'},
    mn_chk_plant_ok: {title: 'Đã gieo {a} lần'},
    mn_chk_plant_miss: {title: 'Mới gieo {a} lần'},
    mn_chk_plant_none: {title: 'Chưa gieo lần nào'},
    mn_chk_feed_ok: {title: 'Đã nuôi {a} chương'},
    mn_chk_feed_miss: {title: 'Mới nuôi {a} chương'},
    mn_chk_feed_none: {title: 'Bắt đầu tính từ lần gieo đầu tiên'},
    mn_chk_gate_wait: {title: 'Chưa giải'},
    mn_chk_gate_open: {title: 'Đã tới lúc được giải'},
    mn_chk_due_left: {title: 'Còn {k} chương'},
    mn_chk_due_over: {title: 'Quá hạn {k} chương'},
    mn_chk_remind: {title: 'Nhắc mỗi {b} chương'},
    mn_chk_remind_ok: {title: 'Nhắc gần nhất ở chương {c}'},
    mn_chk_remind_none: {title: 'Chưa lên trang lần nào'},
    mn_chk_remind_late: {title: 'Đã {k} chương chưa nhắc'},
    mn_auto_dropped: {title: 'App tự bỏ ở chương {c}', body: 'Mục phụ do AI thêm, không có lời giải dự kiến, đã {k} chương không được nhắc. Mở lại nếu bạn vẫn cần.'},
    mn_fact_item: {title: 'Mục này là một sự thật ở màn Ai biết gì.', body: 'Bí mật và hiểu lầm sửa ở đó, cùng bảng ai biết.', button: 'Mở ở Ai biết gì'},
    mn_resolved: {title: 'Đã đánh dấu đã giải ở chương {c}. AI thôi nhận mục này.'},
    mn_dropped: {title: 'Đã bỏ mục "{title}". AI thôi nhận mục này; mở lại được ở nhóm cuối.', button: 'Mở lại'},
    mn_reopened: {title: 'Đã mở lại mục "{title}".'},
    mn_due_moved: {title: 'Đã dời hạn giải sang chương {c}.'},
    mn_due_dialog: {title: 'Dời hạn giải: {title}', button: 'Dời hạn'},
    mn_trashed: {title: 'Đã bỏ mục "{title}" vào thùng rác.', button: 'Hoàn tác'},
    mn_restored: {title: 'Đã lấy lại mục "{title}".'},
    mn_trash_date: {title: 'Thùng rác · bỏ ngày {date}'},
    mn_trash_plain: {title: 'Thùng rác'},
    mn_purge_title: {title: 'Xóa hẳn mục "{title}"?', body: 'Việc này không hoàn tác được.', button: 'Xóa hẳn'},
    mn_touch_empty: {title: 'Chưa có lần chạm nào.', body: 'Lần chạm được ghi khi dàn ý đã duyệt hay chữ chương đưa mục lên trang; bạn cũng ghi tay được.'},
    mn_touch_saved: {title: 'Đã ghi lần chạm ở chương {c}.'},
    mn_touch_partial: {title: 'Đã ghi lần giải một phần ở chương {c}; mục chuyển sang Giải một phần.'},
    mn_touch_resolved: {title: 'Đã ghi lần giải ở chương {c}; mục chuyển sang Đã giải.'},
    mn_touch_quote_missing: {title: 'Câu trích không có trong chương {c}.', body: 'Chép đúng một câu trong chữ chương, hoặc để trống ô này.'},
    mn_touch_quote_long: {title: 'Câu trích tối đa 500 ký tự.'},
    mn_touch_mode_mismatch: {title: 'Cách gieo chỉ dùng cho lần gợi và nhắc; cách giải chỉ dùng cho lần giải.'},
    mn_touch_delete_title: {title: 'Xóa lần chạm ở chương {c}?', body: 'Trạng thái của mục không tự đổi lại; nếu đây là lần giải, mở lại mục bằng tay.', button: 'Xóa'},
    mn_touch_src_author: {title: 'bạn ghi'},
    mn_touch_src_outline: {title: 'từ dàn ý'},
    mn_touch_src_ai: {title: 'máy ghi'},
    mn_touch_src_code: {title: 'app tự bỏ'},

    /* Ai biết gì */
    ab_empty: {title: 'Chưa có sự thật nào được theo dõi.', body: 'Ghi một sự thật khi có người giấu điều gì hay có người hiểu sai, để AI giữ đúng ai biết gì qua các chương.', button: 'Thêm sự thật'},
    ab_added: {title: 'Đã thêm sự thật "{title}".'},
    ab_saved: {title: 'Đã lưu sự thật. Bước Lập dàn ý nhận bản mới từ chương sau.'},
    ab_label_empty: {title: 'Tên gọi không được để trống, tối đa 200 ký tự.'},
    ab_content_empty: {title: 'Nội dung thật không được để trống, tối đa 4.000 ký tự.'},
    ab_none_know: {title: 'Chưa ai biết'},
    ab_group_watch: {title: 'Đang theo dõi ({k})'},
    ab_reader_from: {title: 'Người đọc biết từ chương {c}'},
    ab_reader_none: {title: 'Người đọc chưa biết'},
    ab_common_done: {title: 'Đã đánh dấu "{title}" là điều ai cũng biết. Sự thật chuyển xuống nhóm cuối.', button: 'Hoàn tác'},
    ab_trashed: {title: 'Đã bỏ sự thật "{title}" vào thùng rác.', button: 'Hoàn tác'},
    ab_restored: {title: 'Đã lấy lại sự thật "{title}".'},
    ab_purge_title: {title: 'Xóa hẳn sự thật "{title}"?', body: 'Việc này không hoàn tác được.', button: 'Xóa hẳn'},
    kn_saved: {title: 'Đã lưu điều {name} biết.'},
    kn_reset_done: {title: 'Đã đặt {name} về Chưa biết; dòng của {name} đã bỏ khỏi bảng.'},
    kn_belief_need: {title: 'Mức "Tin sai" cần ghi điều người đó tin.'},
    kn_belief_long: {title: 'Điều người đó tin tối đa 1.000 ký tự.'},
    kn_day_invalid: {title: 'Ngày truyện phải là số nguyên, hoặc để trống.'},
    kn_all_set: {title: 'Mọi nhân vật đã có dòng trong bảng.'},
    kn_hidden_count: {title: '{h} sự thật đang được giấu.'},
    kn_false_one: {title: '{name} đang tin sai một điều.'},
    kn_false_many: {title: '{k} người đang tin sai.'},

    /* ---- Lượt 5a: Tủ sách, Sách mới, Đăng nhập, Bắt đầu, Cài đặt, Công cụ ----
       {title} tên sách, {w} số chương có chữ, {all} số chương của sách, {d} ngày,
       {time} giờ, {k} số đếm, {name} tên nhà cung cấp, {model} tên model,
       {sec} số giây (một chữ số thập phân), {s} số giây đã chờ. */
    /* Tủ sách */
    sh_count: {title: '{k} cuốn'},
    sh_chapters: {title: '{w} / {all} chương có chữ'},
    sh_no_desc: {title: 'Chưa có giới thiệu.'},
    sh_no_chapter: {title: 'Chưa có chương nào có chữ'},
    sh_load_error: {title: 'Chưa tải được tủ sách mới nhất.', body: 'Đang hiện bản lúc {time}; sách nào sửa sau giờ đó có thể chưa đúng số chương và việc chờ. Kiểm tra xem cửa sổ chạy app còn mở không rồi bấm Tải lại.', button: 'Tải lại'},
    sh_way_ai: {title: 'Tạo sách cùng AI', body: 'Bạn nói điều mình muốn viết, một câu cũng được. AI hỏi thêm, đưa ra ba hướng truyện, rồi cùng bạn dựng thế giới và nhân vật.', button: 'Bắt đầu cùng AI'},
    sh_way_no_ai: {title: 'Cách này cần kết nối AI trước.', button: 'Kết nối AI'},
    sh_way_manual: {title: 'Tự tạo sách', body: 'Bạn đã biết mình viết gì. Điền tên sách, bối cảnh và cách viết qua bốn bước ngắn, bước nào chưa cần thì bỏ qua.'},
    sh_setup_part: {title: 'Phần {n} trong 6: {part}'},
    sh_setup_trash_ask: {title: 'Bỏ "{title}" vào thùng rác?', body: 'Ý tưởng, các gợi ý của AI và những gì bạn đã nhận vẫn còn nguyên. Bạn lấy lại ở Thùng rác bất cứ lúc nào.', button: 'Bỏ vào thùng rác'},
    sh_setup_trash_running: {title: 'AI đang chạy cho cuốn này sẽ dừng lại.'},
    sh_setup_elapsed: {title: 'đã chạy {time}'},
    sh_setup_scenes_running: {title: 'AI đang nghĩ bốn cảnh mở đầu'},
    sh_setup_questions_running: {title: 'AI đang đọc ý tưởng của bạn'},
    sh_setup_directions_running: {title: 'AI đang nghĩ ba hướng truyện'},
    sh_setup_scenes_error: {title: 'AI chưa trả lời được'},
    sh_setup_questions_error: {title: 'AI chưa trả lời được'},
    sh_setup_directions_error: {title: 'AI chưa đưa được ba hướng truyện'},
    sh_setup_scenes_waiting: {title: 'Bốn cảnh mở đầu chờ bạn chọn'},
    sh_setup_questions_waiting: {title: 'AI có vài câu muốn hỏi bạn'},
    sh_setup_mismatch_waiting: {title: 'Có một chỗ chưa khớp chờ bạn xem'},
    sh_setup_directions_waiting: {title: 'Ba hướng truyện chờ bạn chọn'},
    sh_setup_direction_chosen: {title: 'Đã chọn hướng truyện, chưa dựng thế giới'},
    sh_setup_world_running: {title: 'AI đang dựng thế giới'},
    sh_setup_world_error: {title: 'AI chưa dựng được thế giới'},
    sh_setup_world_waiting: {title: 'Gợi ý thế giới chờ bạn xem'},
    sh_setup_card_running: {title: 'AI đang viết hồ sơ nhân vật'},
    sh_setup_card_error: {title: 'AI chưa viết được hồ sơ nhân vật'},
    sh_setup_card_waiting: {title: 'Hồ sơ nhân vật chờ bạn chọn'},
    sh_setup_plan_running: {title: 'AI đang chia phần đầu thành các chặng'},
    sh_setup_plan_error: {title: 'AI chưa chia được các chặng'},
    sh_setup_plan_waiting: {title: 'Kế hoạch mở đầu chờ bạn xem'},
    sh_rename_saved: {title: 'Đã đổi tên sách.'},
    sh_title_need: {title: 'Tên sách không được để trống.'},
    sh_edit_saved: {title: 'Đã lưu tên và giới thiệu của sách.'},
    sh_trash_ask: {title: 'Bỏ "{title}" vào thùng rác?', body: 'Sách không hiện ở tủ sách nữa nhưng còn nguyên {w} chương có chữ cùng sổ truyện. Lấy lại ở Thùng rác bất cứ lúc nào.', button: 'Bỏ vào thùng rác'},
    sh_trashed: {title: 'Đã bỏ "{title}" vào thùng rác.', button: 'Hoàn tác'},
    sh_trash_empty: {title: 'Thùng rác trống.', body: 'Bỏ một cuốn vào đây thì cuốn ấy vẫn còn nguyên, lấy lại lúc nào cũng được.'},
    sh_trash_row: {title: '{w} chương có chữ · bỏ vào ngày {d}'},
    sh_trash_row_none: {title: 'Chưa có chương nào · bỏ vào ngày {d}'},
    sh_trash_row_setup: {title: 'Đang thiết lập, dừng ở phần {part} · bỏ vào ngày {d}'},
    sh_restored: {title: 'Đã lấy lại "{title}". Sách đã về tủ.'},
    sh_purge_ask: {title: 'Xóa hẳn "{title}"?', body: 'Mọi chương, nhân vật, sổ truyện của sách mất hẳn và không lấy lại được trong app. Nếu chưa chắc, sao lưu trước ở Công cụ.', button: 'Xóa hẳn sách'},
    sh_purge_all_ask: {title: 'Xóa hẳn {k} sách trong thùng rác?', body: 'Mọi chương, nhân vật, sổ truyện của các sách này mất hẳn và không lấy lại được trong app. Nếu chưa chắc, sao lưu trước ở Công cụ.', button: 'Xóa hẳn {k} sách'},
    sh_backup_first: {title: 'Sao lưu trước'},
    sh_purged: {title: 'Đã xóa hẳn "{title}".'},
    sh_purged_all: {title: 'Đã xóa hẳn {k} sách trong thùng rác.'},
    sh_purge_part: {title: 'Đã xóa hẳn {k} trong {all} sách.', body: 'Các sách còn lại vẫn ở thùng rác. Bấm Dọn thùng rác để thử lại.'},
    sh_edited: {title: 'sửa {when}'},
    sh_created: {title: 'tạo {when}'},
    sh_no_act: {title: 'Chưa có hồi'},
    sh_wait_outline: {title: 'Dàn ý chương {n} chờ bạn duyệt', button: 'Duyệt dàn ý chương {n}'},
    sh_wait_error: {title: 'Lượt viết chương {n} dừng vì lỗi', button: 'Xem chương {n}'},
    sh_wait_running: {title: 'Lượt viết chương {n} đang chạy', button: 'Xem chương {n}'},
    sh_wait_proposals: {title: '{k} đề xuất chờ bạn duyệt', button: 'Xem đề xuất'},
    sh_wait_none: {title: 'Không có việc nào chờ bạn', button: 'Viết chương {n}'},

    /* Việc bị gián đoạn khi mở lại app (8b.2). {step} là tên bước như ở ô lượt viết. */
    gd_title: {title: 'Lần trước app tắt khi còn việc đang chạy'},
    gd_body: {title: '{k} việc dưới đây chưa xong. Các bước đã xong vẫn được giữ; chạy tiếp thì bước đang làm dở được làm lại từ đầu.'},
    gd_row: {title: 'Dừng ở bước {step} lúc {time}.'},
    gd_row_drafting: {title: 'Dừng ở bước Viết chương lúc {time}. Dàn ý đã duyệt và bản giao từng cảnh vẫn còn; phần chữ đang viết dở không được giữ.'},
    gd_row_update: {title: 'Dừng ở bước Cập nhật sổ truyện lúc {time}. Chương đã có chữ; chạy tiếp thì bước này làm lại từ đầu.'},
    gd_later: {title: 'Để sau thì các việc này hiện ở Tổng quan của từng sách, nhãn "Dừng vì lỗi".', button: 'Để sau'},
    gd_resuming: {title: 'Đang chạy tiếp'},
    narrow_note: {title: 'App làm cho màn máy tính. Trên màn hẹp vẫn dùng được, nhưng đọc và viết sẽ chật.', button: 'Đã hiểu'},

    /* Sách mới */
    wz_step: {title: 'Bước {n} trong 4'},
    wz_unnamed: {title: 'Chưa đặt tên'},
    wz_skipped: {title: 'Chưa xem, sẽ dùng mặc định'},
    wz_name_need: {title: 'Ghi tên sách trước đã.', body: 'Tên là ô duy nhất bắt buộc; các bước sau bỏ qua được.'},
    wz_dup: {title: 'Tủ sách đã có "{title}" ({w} chương có chữ).', body: 'Vẫn tạo được, nhưng hai sách trùng tên dễ nhầm khi chọn. Nên thêm một chữ để phân biệt, ví dụ "{title} (bản viết lại)".', button: 'Mở sách đang có'},
    wz_draft_found: {title: 'Bạn đang tạo dở một sách: "{title}", tới bước {step}.', body: 'Trình duyệt này giữ bản nháp từ {time}.', button: 'Làm tiếp bản nháp'},
    wz_draft_drop: {title: 'Bỏ nháp, bắt đầu lại'},
    wz_draft_dropped: {title: 'Đã bỏ bản nháp. Bắt đầu lại từ bước 1.'},
    wz_draft_reopened: {title: 'Đã mở lại bản nháp "{title}".'},
    wz_draft_saved: {title: 'Bản nháp tự lưu trên trình duyệt này lúc {time}. Đóng trang rồi mở lại vẫn làm tiếp được.'},
    wz_quick: {title: 'Phần bối cảnh và cách viết để mặc định. Xem lại các mục rồi bấm Tạo sách.'},
    wz_narrator_later: {title: 'Người kể chọn sau, khi sách đã có nhân vật (ở Thế giới, mục Bối cảnh).'},
    wz_style_default: {title: 'Để nguyên thì sách theo Thiết lập chung: {len} từ mỗi chương, mật độ {density}, {style}. Sửa lúc nào cũng được ở Thiết lập của sách.'},
    wz_style_none: {title: 'chưa có văn phong riêng'},
    wz_len_invalid: {title: 'Độ dài chương phải là số từ 500 đến 20.000.'},
    wz_style_long: {title: 'Văn phong tối đa 1.000 ký tự.'},
    wz_review_note: {title: 'App tạo sách trống, chưa có chương. Sau khi tạo, trang Sẵn sàng của sách chỉ cho bạn từng việc cần làm trước chương 1: thêm nhân vật chính, lập kế hoạch hồi 1.'},
    wz_creating: {title: 'Đang tạo sách…', body: 'Bấm thêm cũng không tạo cuốn thứ hai.'},
    wz_create_error: {title: 'Chưa tạo được sách.', body: 'Máy chủ của app không trả lời. Những gì bạn nhập vẫn còn ở đây và trong bản nháp của trình duyệt. Bấm Tạo sách lần nữa; nếu vẫn lỗi, xem lại cửa sổ chạy app.', button: 'Tạo sách'},
    wz_created: {title: 'Đã tạo "{title}".'},
    wz_all_default: {title: 'Để mặc định'},
    wz_style_shared: {title: 'Theo Thiết lập chung ({len} từ, mật độ {density})'},
    wz_style_own_note: {title: 'có văn phong riêng'},
    wz_style_unknown: {title: 'Để nguyên thì sách theo Thiết lập chung. Sửa lúc nào cũng được ở Thiết lập của sách.'},
    wz_facts_count: {title: '{k} điều'},
    wz_facts_none: {title: 'Chưa ghi điều nào'},
    wz_fact_long: {title: 'Dòng {n} dài quá 500 ký tự.', body: 'Mỗi dòng là một điều. Tách dòng này thành hai, hoặc để phần giải thích vào Sổ thiết lập sau khi tạo sách.'},
    wz_create_failed: {title: 'Chưa tạo được sách.', body: 'Những gì bạn nhập vẫn còn ở đây và trong bản nháp của trình duyệt. Đọc lý do bên dưới, sửa rồi bấm Tạo sách lần nữa.', button: 'Tạo sách'},

    /* Đăng nhập */
    dn_first: {title: 'Tạo mật khẩu cho app', body: 'Đây là lần đầu bạn mở app. Mật khẩu giữ sách của bạn khi có người khác dùng chung máy hay mở app qua mạng.', button: 'Tạo mật khẩu và vào app'},
    dn_login: {title: 'Mời bạn đăng nhập', body: 'Nhập mật khẩu đã tạo lần đầu mở app.', button: 'Đăng nhập'},
    dn_pw_short: {title: 'Mật khẩu phải có ít nhất 8 ký tự.'},
    dn_pw_mismatch: {title: 'Hai ô mật khẩu chưa khớp.', body: 'Gõ lại ô "Nhập lại mật khẩu" cho giống ô trên.'},
    dn_already_set: {title: 'App đã có mật khẩu từ trước.', body: 'Đăng nhập bằng mật khẩu đó. Quên thì đặt lại bằng lệnh trong thư mục app.', button: 'Sang đăng nhập'},
    dn_not_set: {title: 'App chưa có mật khẩu.', body: 'Tạo mật khẩu lần đầu để vào app.', button: 'Tạo mật khẩu'},
    dn_wrong: {title: 'Mật khẩu chưa đúng.', body: 'Nhập lại; sai 8 lần trong 10 phút thì app tạm khóa đăng nhập 10 phút.'},
    dn_locked: {title: 'App tạm khóa đăng nhập vì nhập sai nhiều lần.', body: 'Thử lại sau {m} phút. Đây là cách giữ sách an toàn, không phải lỗi.'},
    dn_locked_until: {title: 'Mở lại lúc {time}.'},
    dn_forgot: {title: 'Quên mật khẩu?', body: 'Mở cửa sổ lệnh trong thư mục app, chạy python -m app.auth.reset_password rồi nhập mật khẩu mới hai lần. Sách không mất; mọi nơi đang đăng nhập sẽ phải đăng nhập lại.'},
    dn_waiting: {title: 'Đang chờ app khởi động', body: 'Máy chủ của app chưa trả lời. Thường mất vài giây sau khi bạn chạy app.'},
    dn_waiting_long: {title: 'Đã chờ {s} giây.', body: 'Kiểm tra xem cửa sổ chạy app (run.bat) còn mở không. Nếu đã đóng, chạy lại rồi bấm Tải lại trang.', button: 'Tải lại trang'},
    dn_error: {title: 'Chưa đăng nhập được.', body: 'Máy chủ của app báo lỗi. Thử lại; nếu vẫn lỗi, xem chi tiết kỹ thuật bên dưới và cửa sổ chạy app.'},

    /* Thiết lập sách */
    bs_part: {title: 'Phần {n} trong 6'},
    bs_skip_note: {title: 'Không cần đi hết các phần.', button: 'Vào viết luôn'},
    bs_idea_label: {title: 'Bạn muốn viết truyện gì?', body: 'Một câu, một nhân vật, một cảnh bạn thích, hay điều bạn không muốn có trong truyện. Viết thế nào cũng được.'},
    bs_ctx_lead: {title: 'Biết rồi thì chọn, AI sẽ theo đúng. Chưa biết thì cứ để nguyên.'},
    bs_unknown: {title: 'Chưa biết, để AI gợi ý'},
    bs_later: {title: 'Để đó, về Tủ sách'},
    bs_clash: {title: 'Có một chỗ chưa khớp.', body: 'Bạn đổi một trong hai để AI biết theo bên nào.'},
    bs_stopped: {title: 'Đã dừng. Những gì bạn đã viết và chọn vẫn còn nguyên.'},
    bs_round_changed: {title: 'AI đã hỏi lượt khác, nên câu trả lời ở màn này chưa lưu được.', body: 'Có thể sách đang mở ở một cửa sổ khác. Tải lại trang để xem các câu mới nhất.'},
    bs_ai_incomplete: {title: 'AI trả lời dở dang.', body: 'App đã nhờ AI trả lời lại một lần mà vẫn thiếu, nên chưa dùng kết quả ấy.'},
    bs_ai_again: {title: 'Nếu thử lại vẫn lỗi, bạn có thể đổi model ở Thiết lập chung, mục Vai AI.'},
    bs_ai_settings: {title: 'Mở Cài đặt để kiểm tra nhà cung cấp và khóa API, rồi quay lại đây bấm Thử lại.', button: 'Mở Cài đặt'},
    bs_dir_later: {title: 'Về sau: {text}'},
    bs_dir_check: {title: 'Hướng này dựa vào những điều dưới đây. Bạn biết chỗ nào khác đi thì chọn hướng này rồi ghi vào ô thêm hay đổi. Không chắc thì cứ để đó, sau này vẫn sửa được.'},
    bs_dir_check_chosen: {title: 'Hướng này dựa vào những điều dưới đây. Bạn biết chỗ nào khác đi thì ghi vào ô "Bạn muốn thêm hay đổi gì ở hướng này?" bên dưới. Không chắc thì cứ để đó, sau này vẫn sửa được.'},
    bs_dir_elsewhere: {title: 'Bạn đang chọn "{title}" ở {where}.'},
    bs_dir_old: {title: 'Bạn đã sửa ý tưởng hoặc câu trả lời sau khi AI đưa các hướng này.', body: 'Các hướng dưới đây vẫn theo ý cũ. Bạn dùng tiếp cũng được, hoặc xin ba hướng theo ý mới. Các hướng cũ không mất.'},
    bs_world_none: {title: 'Bạn chưa nhờ AI dựng thế giới cho sách này. Làm bây giờ, hoặc sau này tự điền ở mục Thế giới của sách.', button: 'Nhờ AI dựng thế giới'},
    bs_world_old: {title: 'Phần Ý tưởng hoặc hướng truyện đã đổi sau khi dựng thế giới.', body: 'Các mục dưới đây viết theo ý cũ, có thể không còn khớp. App không tự xóa mục nào bạn đã nhận.'},
    bs_world_redo_ask: {title: 'Gợi ý lại từ đầu?', body: 'Các mục chưa nhận sẽ được thay bằng gợi ý mới, kể cả {n} mục bạn đã sửa. Mục nào đã ở trong sách thì vẫn còn.', button: 'Gợi ý lại'},
    bs_world_check: {title: 'Đây là điều AI nhớ lại, có thể sai. Mục nào bạn nhận thì mới vào truyện; chưa xem thì cứ để đây.'},
    bs_item_blank: {title: 'Ô nội dung đang trống. Muốn bỏ mục này thì bấm Thôi rồi bỏ dấu tích.'},
    bs_power_blank: {title: 'Ô này đang trống. Viết một câu để AI nhớ, hoặc bấm Thôi để giữ câu cũ.'},
    bs_power_fact_none: {title: 'Trong truyện không ai có sức mạnh hay khả năng khác thường.'},
    bs_power_fact_soft: {title: 'Trong truyện có người có khả năng đặc biệt, nhưng không có cấp bậc.'},
    bs_power_fact_ranked: {title: 'Sức mạnh trong truyện chia thành bậc rõ ràng, bậc cao hơn thì mạnh hơn.'},
    bs_power_old: {title: '{n} mục về sức mạnh bên dưới viết theo mức cũ, có thể không còn khớp.'},
    bs_power_old_kept: {title: 'Trong sách đang có {n} mục về sức mạnh viết theo mức cũ, có thể không còn khớp. Muốn bỏ hẳn mục nào thì xóa ở mục Thế giới của sách.'},
    bs_power_none: {title: 'Chưa có mục nào về sức mạnh cho mức này.'},
    bs_power_dropped: {title: 'Đã bỏ các mục về sức mạnh. Muốn lấy lại mục nào thì tích lại mục đó.'},
    bs_people_old: {title: 'Bạn đã đổi hướng truyện sau khi xem những người này.', body: 'Hướng mới có thể cần người khác. App không tự xóa ai bạn đã nhận.'},
    bs_people_no_main: {title: 'Chưa có ai là nhân vật chính. Bấm Sửa ở một người rồi đánh dấu "Là nhân vật chính".'},
    bs_people_nobody: {title: 'Bạn chưa chọn ai. Tích ít nhất một người, hoặc bấm "Vào viết luôn" để thêm nhân vật sau.'},
    bs_person_no_name: {title: 'Người này chưa có tên.'},
    bs_person_age: {title: 'Tuổi chỉ ghi số, ví dụ 27. Chưa rõ thì để trống.'},
    bs_person_editing: {title: 'Bạn đang sửa dở một người. Bấm Lưu hoặc Thôi trước đã.'},
    bs_card_running: {title: 'AI đang viết ba hồ sơ khác nhau để bạn chọn. Trong lúc chờ, bạn cứ xem phần xưng hô bên dưới.'},
    bs_card_busy: {title: 'AI đang viết hồ sơ của một người. Đợi viết xong, hoặc bấm Dừng ở thẻ hồ sơ đó trước.'},
    bs_card_error: {title: 'AI chưa viết được hồ sơ của {name}.', body: 'Những người bạn đã nhận vẫn còn nguyên trong sách. Thử lại bây giờ, hoặc để sau và làm ở mục Nhân vật.'},
    bs_card_none: {title: 'Chưa có hồ sơ. Khi viết chương, AI chỉ biết về {name} qua phần giới thiệu ngắn ở trên.'},
    bs_card_pick: {title: 'Ba cách hiểu về cùng một người. Chọn cách bạn thích, chữ trong hồ sơ sửa lại sau ở mục Nhân vật.'},
    bs_card_thin: {title: 'Chưa cần hồ sơ kỹ. Chỉ giữ phần giới thiệu ngắn ở trên, để truyện bồi dần.'},
    bs_card_blank: {title: 'Để trống. Bạn chưa kể gì về phần này nên AI không tự thêm.'},
    bs_card_split: {title: 'AI tách riêng những điều này vì chúng sẽ đổi khi truyện đi tiếp:'},
    bs_card_other: {title: 'AI còn tách ra {n} điều khác. Bạn xem và nhận ở thẻ của {name}, trong mục Nhân vật của sách.'},
    bs_addr_lead: {title: 'App chọn theo quan hệ của hai người. Cặp nào chưa đúng ý thì mở ra sửa.'},
    bs_addr_age: {title: '{n} cặp app chỉ đoán cách gọi theo tuổi nên dễ sai. Mở từng cặp để ghi hoặc sửa quan hệ, cách gọi sẽ đổi theo.'},
    bs_addr_unsure: {title: 'App chưa biết chắc cách gọi cho quan hệ này. Bạn xem lại hai dòng bên dưới.'},
    bs_addr_leave: {title: 'Bỏ cách gọi đang ghi dở?', body: 'Cặp {pair} còn chữ chưa lưu. Muốn giữ thì ở lại điền đủ hai ô "tự xưng" và "gọi". Đi tiếp thì chữ vừa gõ mất.'},
    bs_addr_half: {title: 'Điền cả hai ô, "tự xưng" và "gọi", thì app mới lưu cách gọi này.'},
    bs_addr_rest: {title: 'Cặp nào sớm nói chuyện với nhau trong truyện thì nên đặt. Để trống thì AI tự đoán khi viết.'},
    bs_pov_nobody: {title: 'Bạn chưa thêm nhân vật nào. Thêm rồi thì chọn người kể ở mục Thế giới của sách.'},
    bs_words_range: {title: 'Mỗi chương từ 500 đến 20.000 từ.'},
    bs_voice_from_idea: {title: 'Có câu nào nói về kiểu văn bạn thích thì chép lên ô trên. Khi viết chương, AI chỉ đọc ô trên, không đọc lại phần Ý tưởng.'},
    bs_voice_long: {title: 'Ô giọng kể chỉ chứa được 1.000 ký tự. Bạn chép riêng câu cần dùng nhé.'},
    bs_box_blank: {title: 'Ô này đang trống.'},
    bs_box_editing: {title: 'Bạn đang sửa dở một chỗ. Bấm Lưu hoặc Thôi trước đã.'},
    bs_opening_count: {title: 'Số chương phải từ 1 đến 60.'},
    bs_stage_count: {title: 'Mỗi chặng từ 1 đến 20 chương.'},
    bs_stages_long: {title: 'Các chặng cộng lại dài quá 3.000 ký tự. Bạn viết gọn bớt rồi lưu nhé.'},
    bs_stage_dropped: {title: 'Đã bỏ chặng {n}. Bấm Chia lại nếu muốn AI đề xuất lại.'},
    bs_cast_nobody: {title: 'Chưa có nhân vật nào nên AI chưa xếp được.'},
    bs_threads_lead: {title: 'Bí mật và hiểu lầm nằm dưới câu chuyện. Giữ dấu tích ở điều bạn thích, AI sẽ gài dần vào các chương.'},
    bs_plan_error: {title: 'AI chưa chia được các chặng.', body: 'Phần bạn viết ở trên vẫn còn. Thử lại, hoặc cứ vào viết rồi lập kế hoạch sau ở mục Cốt truyện.'},
    bs_plan_busy: {title: 'AI đang chia chặng cho phần đầu truyện. Đợi xong, hoặc bấm Dừng ở phần Kế hoạch mở đầu trước.'},
    bs_plan_changed: {title: 'AI đã chia lại các chặng, nên chỗ bạn vừa sửa ở màn này chưa lưu được.', body: 'Có thể sách đang mở ở một cửa sổ khác. Tải lại trang để xem các chặng mới nhất.'},
    bs_opening_old: {title: 'Bạn đã đổi hướng truyện sau khi lập kế hoạch này.'},
    bs_opening_old_stages: {title: 'Các chặng dưới đây viết theo hướng cũ.'},
    bs_opening_old_boxes: {title: 'Hai ô dưới đây viết theo hướng cũ.'},
    bs_direction_long: {title: 'Lời bạn nói thêm dài hơn 2.000 ký tự nên AI chỉ đọc được đoạn đầu. Muốn AI đọc đủ thì rút gọn lời ấy ở phần Hướng truyện.'},
    bs_have_no_world: {title: 'Chưa có. AI viết theo bốn câu bối cảnh và tự nghĩ nơi chốn.'},
    bs_have_no_people: {title: 'Chưa có ai. AI chưa biết truyện kể về người nào, nên thêm ít nhất nhân vật chính.'},
    bs_have_no_stages: {title: 'Chưa chia chặng. AI vẫn viết được, nhưng dễ đi lan man hơn.'},
    bs_now_empty: {title: 'Viết ý tưởng hoặc chọn một câu bối cảnh trước đã. Muốn một cuốn trống thì về Tủ sách, bấm Tự tạo sách.'},
    bs_now_ask: {title: 'Vào viết luôn?', body: 'Những gì bạn đã chọn và nhận đều giữ nguyên. Gợi ý nào chưa nhận thì không vào truyện.', button: 'Vào viết'},
    bs_now_idea: {title: 'Sách mới có ý tưởng của bạn. AI sẽ đọc ý tưởng này mỗi khi lập dàn ý, còn lại phải tự nghĩ. Bạn xem và sửa ý tưởng ở mục Cốt truyện.'},
    bs_now_context: {title: 'Sách mới chỉ có bối cảnh, nên AI sẽ phải tự nghĩ gần hết.'},
    bs_now_old: {title: 'Bạn đã đổi hướng truyện sau khi lập kế hoạch mở đầu, nên kế hoạch ấy không vào sách. Sách lấy phần đầu truyện của hướng mới. Muốn dùng kế hoạch cũ thì mở phần Kế hoạch mở đầu và bắt đầu viết từ đó.'},
    bs_now_long: {title: 'Phần này dài hơn 2.000 ký tự nên AI chỉ đọc được đoạn đầu. Muốn AI đọc đủ thì rút gọn lại trước khi vào viết.'},
    bs_now_rest: {title: 'Các phần chưa làm, sau này tự điền được:'},
    bs_now_where: {title: 'Làm bù ở {where} của sách.'},
    bs_already_ready: {title: 'Sách này đã bắt đầu viết.', body: 'Phần thiết lập không sửa được nữa. Mở sách để sửa bối cảnh, nhân vật và kế hoạch.'},
    bs_leave_ask: {title: 'Rời màn khi còn chữ chưa lưu?', body: 'Lần lưu vừa rồi bị lỗi. Đi bây giờ thì mất những gì bạn sửa từ lần lưu trước.', button: 'Đi mà không lưu'},

    /* Bắt đầu */
    st_ai_done: {title: 'Đã kết nối {name}, model {model}. Thử kết nối được lúc {time}.', button: 'Xem ở Cài đặt'},
    st_ai_saved: {title: 'Đã lưu kết nối {name}, model {model}.', button: 'Xem ở Cài đặt'},
    st_ai_failed: {title: 'Đã lưu kết nối {name}, nhưng lần thử vừa rồi chưa được. Mở Cài đặt để xem lý do và thử lại.', button: 'Mở Cài đặt'},
    st_ai_todo: {title: 'Dán khóa API của nhà cung cấp, ví dụ Google AI Studio. Không có khóa thì vẫn viết tay được, chỉ chưa dùng AI.', button: 'Kết nối'},
    st_book_done: {title: '"{title}" đã có trong tủ sách.'},
    st_book_todo: {title: 'Tạo cùng AI thì bạn nói điều muốn viết, AI giúp dựng truyện. Tự tạo thì chỉ cần đặt tên sách, bối cảnh và cách viết điền sau cũng được.'},
    st_book_setup: {title: '"{title}" đang thiết lập dở, ở phần {part}.', button: 'Làm tiếp'},
    st_prep: {title: 'Thêm nhân vật chính và lập kế hoạch hồi 1. Thiết lập của sách có trang Sẵn sàng liệt kê việc còn thiếu, bấm vào là tới đúng chỗ.'},
    st_auto: {title: 'Trang này tự hiện cho tới khi bạn có sách đầu tiên.', button: 'Bỏ qua, vào tủ sách'},

    /* Hộp Kết nối AI nhanh (từ Bắt đầu, Cài đặt). Lỗi của lần thử dùng các câu ai_err_* ở lượt 2. */
    qa_intro: {title: 'Ba ô dưới đây là đủ để bắt đầu. Thêm model khác ở Cài đặt; model dự phòng cho từng vai đặt ở Thiết lập.'},
    qa_testing: {title: 'Đang thử… đã chờ {s} giây.'},
    qa_ok: {title: 'Kết nối được. {model} trả lời sau {sec} giây. Đã lưu.', button: 'Xong'},
    qa_no_key: {title: 'Chưa nhập khóa API.', body: 'Dán khóa API của nhà cung cấp vào ô Khóa API rồi bấm Thử và lưu.'},
    qa_fail: {title: 'Đã lưu, nhưng chưa kết nối được.', body: 'Đọc lý do bên dưới, sửa ô liên quan rồi bấm Thử và lưu lần nữa. Trong lúc này bạn vẫn viết tay được.'},

    /* Cài đặt */
    cd_no_provider: {title: 'Chưa kết nối AI', body: 'App vẫn dùng được để viết tay. Lập dàn ý, viết chương, sửa văn cần một nhà cung cấp AI và khóa API.', button: 'Kết nối AI'},
    cd_key_saved: {title: 'Đã lưu, đuôi …{tail}. Để trống nếu không đổi.'},
    cd_saved: {title: 'Đã lưu nhà cung cấp {name}.', body: 'Các lần gọi AI sau dùng thông tin mới. Bấm Thử kết nối để chắc AI trả lời được.'},
    cd_test_ok_unsaved: {title: 'Kết nối được', body: '{model} trả lời sau {sec} giây. Các ô bạn vừa sửa chưa lưu; bấm Lưu để app dùng thông tin này.'},
    cd_provider_added: {title: 'Đã thêm nhà cung cấp {name}.', body: 'Thêm model của nhà cung cấp này ở bảng Model bên dưới để dùng.'},
    cd_provider_removed: {title: 'Đã bỏ nhà cung cấp {name}.'},
    cd_provider_dup: {title: 'Đã có nhà cung cấp tên {name}.', body: 'Đặt tên khác để phân biệt.'},
    cd_provider_remove_ask: {title: 'Bỏ nhà cung cấp {name}?', body: 'Địa chỉ và khóa API của nhà cung cấp này bị xóa khỏi máy. Muốn dùng lại thì bạn phải dán lại khóa.', button: 'Bỏ nhà cung cấp'},
    cd_model_added: {title: 'Đã thêm model {model}.', body: 'Chọn model này cho từng vai ở Thiết lập, trang Vai AI.'},
    cd_model_saved: {title: 'Đã lưu model {model}.'},
    cd_model_removed: {title: 'Đã bỏ model {model}.'},
    cd_model_dup: {title: 'Model này đã có trong danh sách.', body: 'Muốn đổi nhà cung cấp hay số chữ ra tối đa thì mở menu của model đó, chọn Sửa model.'},
    cd_model_remove_ask: {title: 'Bỏ model {model}?', body: 'App không gọi model này nữa. Bạn thêm lại lúc nào cũng được.', button: 'Bỏ model'},
    cd_model_name_fixed: {title: 'Tên model không sửa được. Muốn dùng tên khác thì thêm model mới rồi bỏ model này.'},
    cd_model_is_default: {title: 'Đây là model mặc định.', body: 'Chọn model mặc định khác trước rồi mới bỏ được.'},
    cd_default_saved: {title: 'Model mặc định giờ là {model}.'},
    cd_used_default: {title: 'Mặc định · {k} vai'},
    cd_used_none: {title: 'Chưa vai nào dùng'},
    cd_used_book: {title: '{roles} (sách {book})'},
    cd_used_fallback: {title: '{roles} (dự phòng)'},
    cd_list_get: {title: 'Lấy danh sách model'},
    cd_list_need_key: {title: 'Điền địa chỉ và khóa API trước rồi mới lấy được danh sách model.'},
    cd_list_loading: {title: 'Đang lấy danh sách model…'},
    cd_list_ready: {title: 'Nhà cung cấp có {k} model. Gõ vài chữ để lọc, bấm một dòng để chọn.', body: 'Danh sách có thể gồm cả model không viết chữ được, ví dụ model làm ảnh. Chọn xong nên thử kết nối.'},
    cd_list_no_match: {title: 'Không có model nào khớp. App sẽ dùng đúng tên bạn gõ.'},
    cd_list_empty: {title: 'Nhà cung cấp trả về danh sách trống.', body: 'Bạn vẫn gõ tên model bằng tay được, đúng như họ ghi.'},
    cd_model_list_fail: {title: 'Chưa lấy được danh sách model từ {name}.', body: 'Khóa hay địa chỉ có thể sai, hoặc nhà cung cấp không cho lấy danh sách này. Bạn vẫn gõ tên model bằng tay được, đúng như họ ghi.', button: 'Thử lại'},
    cd_testing: {title: 'Đang thử kết nối… đã chờ {s} giây.', body: 'Bạn đổi ô nào ở trên thì lần thử này tự hủy, khỏi lẫn kết quả cũ.', button: 'Thôi'},
    cd_test_cancelled: {title: 'Đã hủy lần thử.'},
    cd_test_changed: {title: 'Bạn vừa đổi ô kết nối, lần thử trước đã hủy.', body: 'Bấm Thử kết nối để thử lại.'},
    cd_test_ok: {title: 'Kết nối được', body: '{model} trả lời sau {sec} giây, lúc {time}.'},
    cd_test_fail: {title: 'Chưa kết nối được tới {name}.', body: 'Đọc lý do bên dưới, sửa ô liên quan rồi thử lại.'},
    cd_key_rejected: {title: 'Nhà cung cấp từ chối khóa API.', body: 'Khóa có thể đã bị xóa hoặc dán thiếu ký tự. Lấy lại khóa ở trang quản lý khóa của nhà cung cấp, dán vào ô Khóa API rồi thử lại.'},
    cd_key_rejected_tag: {title: 'Khóa bị từ chối'},
    cd_provider_in_use: {title: '{k} model đang dùng nhà cung cấp này.', body: 'Bỏ các model đó hoặc chuyển chúng sang nhà cung cấp khác trước.'},
    cd_model_in_use: {title: 'Đang có vai dùng model này.', body: 'Đổi model của các vai đó ở Thiết lập trước; nếu đây là model mặc định thì chọn model mặc định khác.'},
    cd_test_all: {title: 'Thử mọi model đang dùng · {time}'},
    cd_fallback_where: {title: 'Model dự phòng đặt riêng cho từng vai ở Thiết lập, trang Vai AI.', body: 'App không tự đổi sang model dự phòng. Khi lượt viết dừng vì lỗi, trang viết có nút "Chạy tiếp bằng model dự phòng" để bạn chọn dùng cho lần đó.', button: 'Mở Vai AI'},
    cd_theme_system: {title: 'Máy đang để chế độ {mode}, nên app hiện {theme}.'},
    cd_notify_denied: {title: 'Trình duyệt đang chặn thông báo của app, nên công tắc đã về Tắt.', body: 'Muốn bật, hãy cho phép thông báo cho trang này trong phần cài đặt trang web của trình duyệt, rồi bật lại công tắc. App vẫn báo ngay trong trang như thường.'},
    cd_notify_unsupported: {title: 'Trình duyệt này không hiện được thông báo ra màn hình, nên công tắc đã về Tắt.', body: 'App vẫn báo ngay trong trang như thường.'},
    cd_pw_note: {title: 'Đổi xong, những nơi khác đang đăng nhập sẽ phải đăng nhập lại.'},
    cd_pw_changed: {title: 'Đã đổi mật khẩu. Những nơi khác đang đăng nhập đã bị đăng xuất.'},
    cd_pw_old_wrong: {title: 'Mật khẩu cũ không đúng.', body: 'Nhập lại; sai 8 lần trong 10 phút thì app tạm khóa 10 phút.'},
    cd_pw_mismatch: {title: 'Hai lần nhập mật khẩu mới chưa khớp.'},

    /* Công cụ */
    cc_backing_up: {title: 'Đang sao lưu…', body: 'Xong sau vài giây; bấm thêm không tạo bản thứ hai.'},
    cc_backup_done: {title: 'Đã tạo bản sao lưu lúc {time}.'},
    cc_backup_none: {title: 'Chưa có bản sao lưu nào.'},
    cc_backup_row_key: {title: '{size} · có kèm khóa API, cất ở nơi an toàn'},
    cc_backup_row_nokey: {title: '{size} · không kèm khóa API'},
    cc_backup_where: {title: 'Các bản nằm trong thư mục data\\backups của app. Chép thư mục đó sang ổ khác thì giữ được cả khi máy hỏng.'},
    cc_restore_ask: {title: 'Khôi phục bản sao lưu ngày {d}?', button: 'Khôi phục bản này'},
    cc_restore_replace: {title: 'Toàn bộ dữ liệu hiện tại được thay bằng bản này: mọi sách, chương, sổ truyện, Thiết lập.', body: 'Chữ viết sau {d} sẽ không còn trong app.'},
    cc_restore_safety: {title: 'App tự sao lưu bản hiện tại trước khi thay, nên vẫn quay lại được.'},
    cc_restore_password: {title: 'Mật khẩu đăng nhập cũng trở về như lúc sao lưu.', body: 'Nếu app đưa bạn về trang đăng nhập, dùng mật khẩu của thời điểm đó.'},
    cc_restore_config: {title: 'Kết nối AI và model ở Cài đặt giữ như hiện tại.', body: 'Bản có kèm khóa API cũng vậy: app không thay tệp cấu hình đang dùng.'},
    cc_restored: {title: 'Đã khôi phục bản ngày {d}.', body: 'Bản trước khi khôi phục được lưu thành bản sao lưu lúc {time}.'},
    cc_restore_bad: {title: 'Bản sao lưu này không dùng được.', body: 'Tệp bị hỏng hoặc không phải bản sao lưu của app, nên app chưa đụng vào dữ liệu hiện tại. Chọn một bản khác.'},
    cc_restore_missing: {title: 'Không còn thấy tệp sao lưu này.', body: 'Có thể tệp vừa bị xóa hay đổi tên trong thư mục data\\backups. Tải lại trang để xem danh sách mới.', button: 'Tải lại'},
    cc_license: {title: 'GNU AGPL-3.0. Bạn được dùng, sửa, chia sẻ lại mã của app theo giấy phép này.'},

    /* ---- Lượt 5b: Thiết lập, lưu và việc dở ----
       {role} là tên vai như ở trang Vai AI; {scope} là "Thiết lập của sách" hay "Thiết lập chung". */
    /* Thiết lập: chung cho các trang có ô sửa */
    set_scope_no_book: {title: 'Mở một sách ở Tủ sách trước.'},
    set_own: {title: 'Riêng cho sách này'},
    set_follow: {title: 'Theo Thiết lập chung'},
    set_back_to_global: {title: 'Ô này sẽ theo Thiết lập chung sau khi bạn lưu.'},
    set_dirty: {title: '{k} thay đổi chưa lưu.', body: 'Rời trang lúc này thì app hỏi lại trước.'},
    set_discarded: {title: 'Đã bỏ thay đổi.'},
    set_saved_at: {title: 'Đã lưu lúc {time}'},
    set_saved: {title: 'Đã lưu {scope}.', body: 'Các lần gọi AI sau dùng giá trị mới; chương đã viết không đổi.'},
    set_save_failed: {title: 'Chưa lưu được {scope}.', body: 'Đọc lý do bên dưới, sửa ô liên quan rồi lưu lại. Các ô bạn vừa sửa vẫn còn trên trang.'},
    set_len_range: {title: 'Độ dài chương phải là số nguyên từ 500 đến 20.000 từ.'},
    set_style_long: {title: 'Văn phong dài tối đa 1.000 ký tự; ô đang có {k} ký tự.'},
    set_extra_long: {title: 'Lời dặn thêm cho vai {role} dài tối đa 4.000 ký tự.'},
    set_notes_long: {title: 'Ghi chú cho mọi vai dài tối đa 4.000 ký tự.'},
    set_temp_range: {title: 'Nhiệt độ của vai {role} phải là một số từ 0 đến 2.'},
    set_out_invalid: {title: 'Số chữ ra tối đa của vai {role} phải là số nguyên lớn hơn 0.'},
    set_out_over_model: {title: 'Số chữ ra tối đa của vai {role} ({k} token) lớn hơn giới hạn của model {model} ({cap} token).', body: 'Hạ số này xuống, hoặc để trống để theo giới hạn của model.'},
    set_budget_range: {title: 'Ngân sách đầu vào của vai {role} phải là số nguyên từ 1.000 đến 500.000 ký tự.'},
    /* Hai nơi cùng sửa Thiết lập (8b.2) */
    set_conflict: {title: '{scope} vừa được lưu ở một thẻ khác lúc {time}, sau khi bạn mở trang này.', body: 'Thay đổi của bạn chưa ghi đè lên bản đó. Chọn giữ bên nào cho từng ô; ô chỉ một bên đổi thì giữ thay đổi ấy.'},
    set_conflict_mine_only: {title: 'Giữ của bạn'},
    set_conflict_theirs_only: {title: 'Giữ bản kia'},
    set_conflict_saved: {title: 'Đã lưu theo lựa chọn của bạn.'},
    set_conflict_took_theirs: {title: 'Đã bỏ thay đổi của bạn; trang hiện bản vừa lưu.'},

    set_load_failed: {title: 'Chưa tải được Thiết lập.', body: 'Kiểm tra cửa sổ chạy app còn mở không, rồi tải lại.', button: 'Tải lại'},

    /* Sẵn sàng. {next} là chương sắp viết. Mỗi dòng: title là câu tóm, body là "App xét thế nào". */
    ready_load_failed: {title: 'Chưa xét được sách đã sẵn sàng chưa.', body: 'Kiểm tra cửa sổ chạy app còn mở không, rồi tải lại.', button: 'Tải lại'},
    ready_name_ai: {title: 'Kết nối AI'},
    ready_name_models: {title: 'Model cho các vai'},
    ready_name_profile: {title: 'Hồ sơ bối cảnh'},
    ready_name_main: {title: 'Nhân vật chính'},
    ready_name_act: {title: 'Kế hoạch hồi {act}'},
    ready_name_act_none: {title: 'Kế hoạch hồi'},
    ready_name_outline: {title: 'Dàn ý chương {n}'},
    ready_name_run: {title: 'Lượt viết chương {n}'},
    ready_name_resave: {title: 'Biên niên chương {n}'},
    ready_name_cast: {title: 'Vai trong hồi {act}'},
    ready_name_address: {title: 'Xưng hô'},
    ready_name_style: {title: 'Cách viết'},
    ready_title: {title: 'Trước khi viết chương {next}'},
    ready_ok: {title: 'Đủ'},
    ready_miss: {title: 'Còn thiếu'},
    ready_soon: {title: 'Nên làm sớm'},
    ready_wait: {title: 'Chờ bạn'},
    ready_how: {title: 'App xét thế nào:'},
    ready_note: {title: 'App xét lại mỗi khi bạn mở trang này, bằng mã, không gọi AI. Chỉ thiếu kết nối AI mới chặn lượt viết; các dòng khác giúp chương viết ra đúng hơn.'},
    ready_ai_ok: {title: '{provider}, model mặc định {model}.', body: 'App có nhà cung cấp và khóa API trong tệp cấu hình. Muốn chắc AI trả lời được thì bấm Thử kết nối ở Cài đặt.', button: 'Mở Cài đặt'},
    ready_ai_miss: {title: 'Chưa có nhà cung cấp AI. Viết bằng AI chưa được; viết tay vẫn được.', body: 'App chưa có khóa API nào. Mọi bước của lượt viết, từ Lập dàn ý tới Cập nhật sổ truyện, đều cần một kết nối.', button: 'Kết nối AI'},
    ready_models_ok: {title: '{k} vai đều có model; {own} vai đặt riêng cho sách này.', body: 'Vai nào không chọn model riêng thì dùng model mặc định ở Cài đặt. App xét thêm model các vai chọn còn có trong Cài đặt không.', button: 'Xem vai AI'},
    ready_models_ok_shared: {title: '{k} vai đều có model, sách không đặt riêng vai nào.', body: 'Vai nào không chọn model riêng thì dùng model mặc định ở Cài đặt. App xét thêm model các vai chọn còn có trong Cài đặt không.', button: 'Xem vai AI'},
    ready_models_gone: {title: 'Vai {role} chọn model {model}, nhưng model này không còn trong Cài đặt.', body: 'Lượt viết vẫn bắt đầu được, nhưng sẽ dừng vì lỗi khi tới bước {role}. Chọn model khác cho vai này.', button: 'Mở vai {role}'},
    ready_models_gone_unused: {title: 'Vai {role} chọn model {model}, nhưng model này không còn trong Cài đặt.', body: 'Lượt viết hiện không dùng vai này nên không bị dừng, nhưng khi bạn gọi vai {role} thì sẽ báo lỗi. Chọn model khác cho vai này.', button: 'Mở vai {role}'},
    ready_models_low_out: {title: 'Model {model} của vai {role} chỉ ra được tối đa {k} token, nên để từ {min} trở lên.', body: 'Model dùng một phần số này để suy nghĩ trước khi viết, nên chương dài dễ bị cắt giữa chừng ở bước {role}. Mở Cài đặt, nâng "Số chữ ra tối đa" của model này.', button: 'Mở Cài đặt'},
    ready_models_low_out_role: {title: 'Vai {role} đang đặt tối đa {k} token, nên để từ {min} trở lên.', body: 'Model dùng một phần số này để suy nghĩ trước khi viết, nên chương dài dễ bị cắt giữa chừng ở bước {role}. Mở Vai AI, nâng "Số chữ ra tối đa" của vai này hoặc để trống.', button: 'Mở Vai AI'},
    ready_profile_ok: {title: '{summary}', body: 'Hồ sơ bối cảnh đã có nếp sống, thời, sức mạnh khác thường và ngôi kể.', button: 'Mở Thế giới'},
    ready_profile_missing: {title: 'Hồ sơ bối cảnh còn chưa chọn {field}.', body: 'Lập dàn ý và Viết chương nhận hồ sơ này; thiếu thì AI dễ dùng cách gọi, đồ vật lệch với thời và nơi của truyện.', button: 'Mở Thế giới'},
    ready_main_ok: {title: '{k} nhân vật chính đều có Thông tin cơ bản.', body: 'App đếm nhân vật hạng Chính có mục Thông tin cơ bản. Lúc này đủ cả {k} người.', button: 'Mở Nhân vật'},
    ready_main_ok_one: {title: '{name} là nhân vật chính, đã có Thông tin cơ bản.', body: 'App đếm nhân vật hạng Chính có mục Thông tin cơ bản.', button: 'Mở Nhân vật'},
    ready_main_missing: {title: '{name} là nhân vật chính mà Thông tin cơ bản còn trống.', body: 'AI nhận mục này mỗi khi {name} có mặt trong cảnh; trống thì AI tự đoán người này là ai.', button: 'Mở thẻ của {name}'},
    ready_main_none: {title: 'Sách chưa có nhân vật chính.', body: 'Không có ai ở hạng Chính thì AI không biết truyện xoay quanh ai.', button: 'Mở Nhân vật'},
    ready_act_ok: {title: 'Có mục đích, điểm ngoặt và {k} chặng.', body: 'Chương {next} thuộc chặng {stage} "{title}".', button: 'Mở Arc và hồi'},
    ready_act_ok_no_stage: {title: 'Có mục đích, điểm ngoặt và {k} chặng.', body: 'App chưa biết chương {next} thuộc chặng nào, vì có chặng chưa ghi số chương.', button: 'Mở Arc và hồi'},
    ready_act_past_stages: {title: 'Có mục đích, điểm ngoặt và {k} chặng.', body: 'Các chặng đã ghi chỉ tới chương {last}, nên chương {next} chưa thuộc chặng nào.', button: 'Mở Arc và hồi'},
    ready_act_missing: {title: 'Kế hoạch hồi {act} còn trống {field}.', body: 'Lập dàn ý đọc kế hoạch này để biết chương {next} đi tới đâu trong hồi; ô trống thì AI phải tự đoán.', button: 'Mở Arc và hồi'},
    ready_act_none: {title: 'Chương {next} chưa thuộc hồi nào.', body: 'Không có kế hoạch hồi thì Lập dàn ý không biết chương này nằm ở đâu trong mạch truyện.', button: 'Mở Arc và hồi'},
    ready_outline_wait: {title: 'AI đã lập dàn ý, đang chờ bạn duyệt.', body: 'Lượt viết chương {next} dừng ở bước Bạn duyệt dàn ý; duyệt xong máy viết tiếp.', button: 'Duyệt dàn ý'},
    ready_run_error: {title: 'Lượt viết chương {n} dừng ở bước {step}.', body: 'Chạy tiếp thì bước này làm lại từ đầu, các bước đã xong được giữ.', button: 'Mở trang viết'},
    ready_resave: {title: 'Chương {n} đã sửa sau lần ghi biên niên gần nhất.', body: 'Viết chương {next} lúc này thì app hỏi lại, vì sổ truyện còn theo chữ cũ. Lưu lại biên niên trước cho sổ khớp chữ.', button: 'Mở chương {n}'},
    ready_cast_ok: {title: 'Hồi {act} có {k} nhân vật trọng tâm.', body: 'Lập dàn ý nhận danh sách vai này nên biết chương xoay quanh ai.', button: 'Xem danh sách vai'},
    ready_cast_missing: {title: 'Hồi {act} chưa có nhân vật trọng tâm.', body: 'Không có danh sách thì khi lập dàn ý, AI chỉ biết nhân vật chính và người xuất hiện trong khoảng 15 chương gần đây.', button: 'Lập danh sách vai'},
    ready_address_missing: {title: '{b} đã có cách gọi {a}, mà {a} gọi {b} thế nào thì chưa có.', body: 'Chưa có xưng hô thì AI tự chọn cách gọi, mỗi chương có thể một kiểu.', button: 'Đặt xưng hô'},
    ready_address_ok: {title: 'Cặp nào đã có cách gọi thì có đủ cả hai chiều.', body: 'App xét các cặp xưng hô đang dùng, xem cặp nào mới có một chiều.', button: 'Xem xưng hô'},
    ready_address_none: {title: 'Chưa có cặp xưng hô nào.', body: 'Chưa có xưng hô thì AI tự chọn cách gọi, mỗi chương có thể một kiểu.', button: 'Đặt xưng hô'},
    ready_address_more: {title: 'Còn {k} cặp nữa cũng thiếu một chiều.'},
    ready_style_summary: {title: '{len} từ mỗi chương, nhịp {density}.'},
    ready_style_ok: {title: '{summary}', body: 'Văn phong đang dùng có {k} ký tự.', button: 'Xem cách viết'},
    ready_style_empty: {title: 'Chưa có văn phong.', body: 'Viết chương và Sửa văn nhận văn phong ở mọi chương; trống thì AI viết theo giọng chung của lời dặn.', button: 'Xem cách viết'},

    /* Vai AI */
    rl_default: {title: '{model} (mặc định)'},
    rl_follow: {title: 'Theo Thiết lập chung: {model}'},
    rl_model_gone: {title: '{model} (không còn trong Cài đặt)', body: 'Chọn model khác; giữ nguyên thì bước của vai này sẽ lỗi khi chạy.'},
    rl_fb_none: {title: 'Không có'},
    rl_own_tag: {title: 'Riêng cho sách'},
    rl_testing: {title: 'Đang thử {model}… đã chờ {s} giây.', button: 'Thôi'},
    rl_test_cancelled: {title: 'Đã hủy lần thử.'},
    rl_test_ok: {title: 'Kết nối được', body: '{model} trả lời sau {sec} giây.'},
    rl_test_fail: {title: '{model} chưa trả lời được.', body: 'Đọc lý do bên dưới. Lỗi khóa hay địa chỉ thì sửa ở Cài đặt; model quá tải thì thử lại sau, hoặc chọn model khác cho vai này.'},
    rl_testall_title: {title: 'Thử mọi model các vai đang dùng'},
    rl_testall_note: {title: 'Mỗi model chỉ thử một lần dù nhiều vai cùng dùng. Lúc {time}.'},
    rl_testall_slow: {title: 'Chậm', body: 'Vẫn dùng được; lượt viết sẽ lâu hơn.'},
    rl_prompt_label: {title: 'Lời dặn gốc · chỉ để đọc'},
    rl_prompt_version: {title: 'Phiên bản {v}.'},
    rl_prompt_none: {title: 'Vai này chưa có lời dặn gốc.'},
    rl_prompt_note: {title: 'Lời dặn gốc do người làm app viết, đổi theo bản cập nhật của app.', body: 'Muốn thêm ý của bạn thì dùng ô "Lời dặn thêm cho vai này" hoặc "Ghi chú cho mọi vai".'},
    rl_notes_line: {title: 'Gửi kèm lời dặn của mọi vai. {state}'},
    rl_notes_empty: {title: 'Đang trống.'},
    rl_hidden_roles: {title: 'Hai vai Gợi ý và Hỏi nhanh chưa có chức năng nào gọi tới nên không hiện ở đây.'},

    /* Bộ luật máy */
    lu_load_failed: {title: 'Chưa tải được bộ luật máy.', body: 'Kiểm tra cửa sổ chạy app còn mở không, rồi tải lại.', button: 'Tải lại'},
    lu_block: {title: 'Ưu tiên sửa'},
    lu_observe: {title: 'Nên xem'},
    lu_rf_must: {title: 'Sửa văn phải sửa', body: 'Chỗ này được gửi cho vai Sửa văn với dấu "ưu tiên sửa".'},
    lu_rf_may: {title: 'Sửa văn sửa nếu hợp', body: 'Chỗ này được gửi cho vai Sửa văn; vai đó sửa khi câu sửa vẫn giữ ý.'},
    lu_rf_note: {title: 'Chỉ nhắc, sửa văn không đụng', body: 'Vai Sửa văn chỉ được nhắc chỗ này, không phải sửa. Bạn xem ở trang Kiểm tra.'},
    lu_count: {title: 'luật trong bộ'},
    lu_off_book: {title: 'đang tắt ở sách này'},
    lu_off_global: {title: 'đang tắt ở mọi sách'},
    lu_filter_none: {title: 'Không có luật nào khớp bộ lọc.', button: 'Bỏ lọc'},
    lu_rule_off: {title: 'Đã tắt luật "{rule}".', body: 'Từ lần lưu chương sau, máy không báo chỗ này nữa; những chỗ đã báo trước đó còn ở trang Kiểm tra tới lần lưu ấy.'},
    lu_rule_on: {title: 'Đã bật lại luật "{rule}".', body: 'Máy bắt chỗ này từ lần lưu chương sau.'},
    lu_ngke_off: {title: 'Đã tắt luật người kể nhắc tới chính câu chuyện cho sách này.', body: 'Từ lần lưu chương sau, máy không báo những câu như "như đã kể" nữa.'},
    lu_ngke_note: {title: 'Tắt khi truyện có nhân vật là nhà văn hay người kể chuyện, và câu như "câu chuyện của chúng ta" là chữ bạn cố ý viết.'},
    lu_set_above: {title: '{state}, đặt ở ô trên'},
    lu_test_empty: {title: 'Dán một đoạn vào ô trước đã.'},
    lu_test_note: {title: 'Dùng đúng các luật đang bật ở trên. Không gọi AI, không ghi gì vào sách.'},
    lu_test_long: {title: 'Đoạn này dài quá 20.000 ký tự. Dán đoạn ngắn hơn rồi kiểm tra lại.'},
    lu_test_more: {title: 'và {k} chỗ nữa'},
    lu_test_stale: {title: 'Đoạn chữ hoặc bộ luật đã đổi sau lần kiểm tra này. Bấm Kiểm tra lại để xem kết quả mới.'},
    lu_test_none: {title: 'Máy không bắt chỗ nào trong đoạn này với các luật đang bật.'},
    lu_test_fix: {title: 'Cách sửa: {fix}'},

    /* Danh sách tránh */
    av_load_failed: {title: 'Chưa tải được danh sách tránh.', body: 'Kiểm tra cửa sổ chạy app còn mở không, rồi tải lại.', button: 'Tải lại'},
    av_count: {title: '{k} / 12 cặp'},
    av_empty: {title: 'Chưa có cặp tránh nào', body: 'Ghi những chữ AI hay dùng mà bạn không thích, kèm chữ nên dùng thay nếu có.'},
    av_prefer_auto: {title: 'Để AI tự chọn'},
    av_need_a: {title: 'Ghi chữ cần tránh trước đã.'},
    av_added: {title: 'Đã thêm "{a}" vào danh sách tránh.'},
    av_merged: {title: '"{a}" đã có trong danh sách, nên app ghi chữ dùng thay và ghi chú mới vào dòng cũ.'},
    av_edited: {title: 'Đã sửa cặp "{a}".'},
    av_removed: {title: 'Đã bỏ cặp "{a}".', button: 'Hoàn tác'},
    av_full: {title: 'Đã đủ 12 cặp. Bỏ một cặp cũ thì thêm được cặp mới.'},

    /* Lưu và việc dở (8b.2): hiện trên trang viết. {n} là chương, {time} giờ. */
    sf_draft_found: {title: 'Trình duyệt này còn giữ chữ bạn gõ lúc {time} mà chưa kịp lưu.', body: 'Bản nháp khác bản đã lưu ở {k} đoạn, đánh dấu bên trái. Bản đã lưu lúc {saved}, cũ hơn bản nháp.'},
    sf_draft_first: {title: 'Trình duyệt này còn giữ chữ bạn gõ lúc {time} mà chưa kịp lưu.', body: 'Chương này chưa có bản lưu nào.'},
    sf_draft_older: {title: 'Bản nháp này cũ hơn bản đã lưu lúc {saved}.', body: 'Có thể chương đã được lưu ở nơi khác sau khi bạn gõ. Xem khác gì trước khi dùng lại.'},
    sf_draft_use: {title: 'Dùng lại chữ chưa lưu'},
    sf_draft_used: {title: 'Đã đưa chữ chưa lưu trở lại. Bấm Lưu để ghi vào sách.'},
    sf_draft_drop: {title: 'Bỏ bản nháp'},
    sf_draft_dropped: {title: 'Đã bỏ bản nháp; trang hiện bản đã lưu lúc {saved}.'},
    sf_draft_dropped_typing: {title: 'Đã bỏ bản nháp. Chữ bạn đang gõ trên trang vẫn còn nguyên và chưa lưu.'},
    sf_draft_dropped_new: {title: 'Đã bỏ bản nháp.'},
    sf_draft_where: {title: 'Bản nháp chỉ nằm trên trình duyệt này; mở app ở máy hay trình duyệt khác sẽ không thấy.'},
    sf_draft_full: {title: 'Trình duyệt hết chỗ nên không giữ được bản nháp.', body: 'Bấm Lưu để chữ vào sách; đóng trang khi chưa lưu thì chữ vừa gõ mất.'},
    sf_compare: {title: 'Xem khác gì'},
    sf_conflict: {title: 'Chưa lưu: chương {n} vừa được lưu ở {where} lúc {time}.', body: 'Chữ của bạn còn nguyên trên trang này và chưa ghi đè lên bản kia. Xem hai bản khác nhau ở đâu rồi chọn. Bên nào không được chọn vẫn còn trong Phiên bản của chương.'},
    sf_where_tab: {title: 'một thẻ khác'},
    sf_where_run: {title: 'lượt viết'},
    sf_keep_mine: {title: 'Giữ bản của tôi'},
    sf_kept_mine: {title: 'Đã lưu bản của bạn. Bản kia vẫn nằm trong Phiên bản.'},
    sf_use_theirs: {title: 'Dùng bản vừa lưu'},
    sf_used_theirs: {title: 'Trang đã hiện bản vừa lưu. Chữ của bạn được giữ thành một bản trong Phiên bản.'},
    sf_diff_draft: {title: 'Bản nháp và bản đã lưu'},
    sf_diff_conflict: {title: 'Bản của bạn và bản vừa lưu'},
    sf_diff_note: {title: 'Chỉ hiện đoạn khác nhau; đoạn giống nhau gập lại.'},
    sf_diff_same: {title: 'Đoạn {k} giống nhau.'},
    sf_run_editing: {title: 'Máy đang {step} chương {n}.', body: 'Bạn vẫn sửa tay được. Lưu lúc máy chưa xong thì kết quả bước {step} không được ghi và lượt viết dừng; bấm Chạy tiếp thì máy làm lại bước đó trên chữ bạn vừa lưu. Muốn sửa lâu thì dừng lượt viết trước.'},
    sf_run_stop: {title: 'Dừng lượt viết để sửa tay'},
    sf_run_stopped: {title: 'Đã dừng lượt viết ở bước {step}. Chương {n} giữ bản đã lưu gần nhất; bạn sửa tay được.'},
    sf_run_wait: {title: 'Chờ máy xong'},
    sf_run_wait_ok: {title: 'Trang sẽ báo khi bước {step} xong.'},
    sf_run_stale: {title: 'Chữ chương {n} đã đổi trong lúc AI chạy, nên kết quả bước {step} không được ghi.', body: 'Lượt viết dừng ở bước này. Bấm Chạy tiếp để máy làm lại trên chữ mới.', button: 'Chạy tiếp'},
    sf_new_version: {title: '{who} vừa lưu bản mới của chương {n} lúc {time}.', body: 'Trang này vẫn hiện bản trước để chỗ bạn đang đọc không nhảy.'},
    sf_new_open: {title: 'Mở bản mới'},
    sf_new_opened: {title: 'Đã mở bản mới của chương {n}.'},
    sf_leave_title: {title: 'Rời chương {n} khi còn chữ chưa lưu?'},
    sf_leave_title_name: {title: 'Rời chương {n} khi tên chương chưa lưu?'},
    sf_leave_body: {title: 'Bạn sửa {k} đoạn từ {time}. Đi mà không lưu thì chữ chưa vào sách, nhưng trình duyệt này vẫn giữ một bản nháp; mở lại chương {n} sẽ thấy lời mời dùng lại hay bỏ.'},
    sf_leave_body_full: {title: 'Bạn sửa {k} đoạn từ {time}. Trình duyệt hết chỗ nên không giữ được bản nháp, vì vậy đi mà không lưu thì chữ ấy mất.'},
    sf_leave_stay: {title: 'Ở lại'},
    sf_leave_go: {title: 'Đi mà không lưu'},
    sf_leave_save: {title: 'Lưu rồi đi'},
    sf_left_unsaved: {title: 'Chữ chưa lưu chưa vào sách. Trình duyệt này giữ bản nháp tới khi bạn mở lại chương {n}.'},
    sf_saved_left: {title: 'Đã lưu chương {n}.'},
    sf_overwrite_manual: {title: 'Chỗ bạn sửa tay ở {what} cũng bị thay.', body: 'Muốn giữ thì chép chữ ra trước, hoặc sửa từng cảnh thay vì lập lại.'},
    /* Bản thiết kế nhân vật đã cũ: mục bạn sửa sau giờ AI soạn (so với author_edit) mang nhãn này. Khung báo dùng cs_stale. */
    cs_stale_field: {title: 'Bạn sửa mục này lúc {time}, sau khi AI soạn'},

    /* ---- Lượt 6: câu cho các lỗi còn lại trong mã ----
       Bảng đối chiếu từng chỗ báo lỗi trong mã (tệp, dòng) với khóa ở đây:
       02-ke-hoach/mau-giao-dien-8b/LOI_MA_DOI_CHIEU.md. Mã app hiện chỉ trả câu
       tiếng Việt viết thẳng, chưa có mã lỗi; 8b.1 gắn mã theo bảng đó. Câu lỗi
       của từng màn đã viết ở lượt 1–5b (xh_*, tr_*, pd_*, lg_*, kt_refine_*,
       ah_*, mn_*, bn_*, set_*, cd_*…) vẫn dùng như cũ; khóa dưới đây lấp phần
       còn thiếu. Chữ gốc của lỗi vẫn nằm trong khối gập "Chi tiết kỹ thuật". */

    /* Lỗi chung, màn nào cũng có thể gặp. */
    er_unknown: {title: 'Việc vừa rồi chưa xong vì một lỗi app không lường trước.', body: 'Tải lại trang để xem việc đã được ghi hay chưa, rồi làm lại nếu cần. Lỗi lặp lại thì chép phần Chi tiết kỹ thuật để báo lỗi.', button: 'Tải lại'},
    er_server_unreachable: {title: 'Trang không kết nối được tới app.', body: 'Cửa sổ chạy app (run.bat) có thể đã tắt. Mở lại app, đợi vài giây rồi bấm lại. Chữ bạn đang gõ vẫn còn trên trang này, nên đừng tải lại trang trước khi app chạy lại.'},
    er_session_expired: {title: 'Phiên đăng nhập đã hết.', body: 'Đăng nhập lại rồi làm tiếp. Việc chưa kịp lưu trước lúc này thì làm lại sau khi vào.', button: 'Đăng nhập lại'},
    er_shown_above: {title: '{title} Lời báo đầy đủ nằm ở đầu trang.', button: 'Xem lời báo'},
    er_saved_not_reloaded: {title: 'Đã lưu xong, nhưng màn này chưa tải lại được nên có thể chưa hiện phần vừa lưu.', body: 'Đừng nhập lại lần nữa. Tải lại trang để xem.', button: 'Tải lại'},
    er_load_failed: {title: 'Chưa tải được {what}.', body: 'Tải lại trang. Nếu vẫn không được, xem cửa sổ chạy app còn mở không.', button: 'Tải lại'},
    er_busy: {title: 'Việc này đang chạy.', body: 'Đợi nó xong rồi hãy bấm lại. Bấm thêm lúc này không làm nó nhanh hơn.'},
    er_internal_request: {title: 'App gửi đi dữ liệu sai khuôn nên việc này chưa làm được.', body: 'Đây là lỗi của app, không phải do bạn nhập sai. Tải lại trang rồi làm lại; nếu lặp lại, chép phần Chi tiết kỹ thuật để báo lỗi.', button: 'Tải lại'},
    er_app_file_broken: {title: 'Một tệp cài sẵn của app bị thiếu hoặc hỏng.', body: 'App chưa làm được những việc cần tệp này. Nếu bạn vừa sửa tệp trong thư mục app, trả tệp về như cũ rồi mở lại app; nếu không, chép phần Chi tiết kỹ thuật để báo lỗi.'},
    er_stale_page: {title: 'Màn này đã cũ so với dữ liệu của app.', body: 'Có thể bạn vừa đổi ở một cửa sổ khác, hoặc máy vừa ghi sổ. Tải lại trang rồi làm lại.', button: 'Tải lại'},
    er_not_found: {title: 'Không tìm thấy {thing}.', body: 'Có thể {thing} vừa bị xóa hẳn ở một cửa sổ khác. Tải lại trang để xem danh sách mới.', button: 'Tải lại'},
    er_trashed: {title: 'Việc này chưa làm được vì {thing} đang ở Thùng rác.', body: 'Lấy lại ở Thùng rác trước, rồi làm lại.'},
    er_book_preparing: {title: 'Sách này đang thiết lập nên chưa viết chương được.', body: 'Về Tủ sách, bấm Làm tiếp để thiết lập nốt, hoặc chọn Vào viết luôn.'},
    er_parent_trashed: {title: 'Mục cha đang ở Thùng rác.', body: 'Lấy lại mục cha trước, rồi mới lấy lại mục này.'},
    er_purge_not_trashed: {title: 'Chỉ xóa hẳn được {thing} khi nó đang ở Thùng rác.', body: 'Bỏ vào Thùng rác trước, rồi xóa hẳn ở đó.'},
    er_already_handled: {title: 'Mục này đã được xử lý.', body: 'Có thể bạn vừa nhận hay bỏ qua nó ở một cửa sổ khác. Tải lại trang để xem.', button: 'Tải lại'},
    er_already_closed: {title: 'Việc này chưa làm được vì {thing} đã đóng.', body: 'Tải lại trang để xem trạng thái mới.', button: 'Tải lại'},
    er_parent_loop: {title: 'Không chọn được mục cha là chính mục này hay một mục con của nó.', body: 'Chọn một mục cha nằm ngoài nhánh này.'},
    er_same_person: {title: 'Hãy chọn hai người khác nhau.', body: 'Một người không có xưng hô, thẻ đôi hay quan hệ với chính mình.'},
    er_field_long: {title: '{field} tối đa {max} ký tự.', body: 'Viết gọn lại rồi lưu.'},
    er_encoding: {title: 'Chữ có ký tự lỗi (dấu �) nên chưa lưu được.', body: 'Ký tự này thường xuất hiện khi chép từ một tệp sai bảng mã. Dán lại đoạn đó từ bản gốc rồi lưu.'},

    /* {thing} của các câu er_* ở trên. App chọn theo thứ đang làm. */
    er_thing_book: {title: 'sách này'},
    er_thing_chapter: {title: 'chương này'},
    er_thing_version: {title: 'phiên bản chương này'},
    er_thing_character: {title: 'nhân vật này'},
    er_thing_pair: {title: 'thẻ đôi này'},
    er_thing_relation: {title: 'quan hệ này'},
    er_thing_state: {title: 'dòng tình trạng này'},
    er_thing_goal: {title: 'mục tiêu này'},
    er_thing_address: {title: 'cách xưng hô này'},
    er_thing_calendar: {title: 'mốc ngày này'},
    er_thing_lore: {title: 'mục này của Sổ thiết lập'},
    er_thing_fixed: {title: 'điều luôn đúng này'},
    er_thing_thread: {title: 'tuyến truyện này'},
    er_thing_unit: {title: 'arc hay hồi này'},
    er_thing_foreshadow: {title: 'mục mạch ngầm này'},
    er_thing_touch: {title: 'lần chạm này'},
    er_thing_event: {title: 'sự kiện này'},
    er_thing_fact: {title: 'sự thật này'},
    er_thing_knowledge: {title: 'dòng Ai biết gì này'},
    er_thing_proposal: {title: 'mục chờ duyệt này'},
    er_thing_run: {title: 'lượt viết này'},
    er_thing_step: {title: 'lần gọi AI này'},
    er_thing_ledger: {title: 'dòng Sổ đã đổi này'},
    er_thing_avoid: {title: 'cặp tránh này'},
    er_thing_finding: {title: 'chỗ cần xem này'},

    /* Kết nối AI và gói gửi AI, ngoài các loại lỗi ai_err_* của lượt 2. */
    er_ai_not_set: {title: 'Chưa có nhà cung cấp AI.', body: 'Việc này cần AI. Mở Cài đặt, điền nhà cung cấp và khóa API rồi lưu. Trong lúc chưa có, bạn vẫn viết tay được.', button: 'Mở Cài đặt'},
    er_model_missing: {title: 'Model {model} không còn trong Cài đặt.', body: 'Vai đang chọn model này không gọi AI được. Thêm lại model ở Cài đặt, hoặc chọn model khác cho vai ở Thiết lập, trang Vai AI.', button: 'Mở Vai AI'},
    er_model_none: {title: 'Chưa có model mặc định.', body: 'Mở Cài đặt, chọn một model làm mặc định rồi lưu.', button: 'Mở Cài đặt'},
    er_model_bad_config: {title: 'Model {model} chưa có số chữ ra tối đa hợp lệ.', body: 'Mở Cài đặt, ghi số chữ ra tối đa cho model này rồi lưu.', button: 'Mở Cài đặt'},
    er_ctx_window: {title: 'Gói gửi cho {model} quá sức chứa của model, nên app chưa gửi.', body: 'Gói dài khoảng {k} token, model nhận tối đa {window} token. Chọn model nhận được nhiều hơn cho vai này ở Thiết lập, trang Vai AI; hoặc hạ ngân sách đầu vào hay số chữ ra tối đa của vai.', button: 'Mở Vai AI'},
    er_ctx_budget: {title: 'Phần AI bắt buộc phải nhận dài {k} ký tự, quá ngân sách đầu vào {budget} ký tự.', body: 'Riêng các điều luôn đúng đã chiếm {f} ký tự. Rút gọn điều luôn đúng ở Thế giới, hoặc tăng ngân sách đầu vào của vai ở Thiết lập, trang Vai AI.'},
    er_input_over_budget: {title: 'Bước {step} chưa chạy vì phần đưa cho AI dài {k} ký tự, quá ngân sách {budget} ký tự.', body: 'Tăng ngân sách đầu vào của vai {step} ở Thiết lập, trang Vai AI, rồi bấm lại.', button: 'Mở Vai AI'},
    /* Việc gọi AI một lần, ngoài lượt viết: Thiết kế nhân vật, Chia chặng, Gộp hồi, Lưu lại biên niên, Sửa văn.
       {reason} là title của câu ai_err_* tương ứng; riêng ai_err_auth_error thì dùng nguyên câu đó, kể cả nút. */
    er_ai_action: {title: '{task} chưa xong: {reason}', body: 'Sách giữ nguyên như trước lần bấm. Bấm lại sau một lúc; lỗi lặp lại thì xem lần gọi ở trang Lần gọi AI.'},
    er_ai_shape_twice: {title: '{task} chưa xong vì AI trả lời sai khuôn hai lần.', body: 'App chưa ghi gì. Bấm lại sau một lúc; nếu vẫn vậy, đổi model cho vai làm việc này ở Thiết lập, trang Vai AI.'},

    /* Lượt viết, biên niên, sửa văn. */
    run_ai_encoding: {title: 'Chữ AI viết có ký tự lỗi (dấu �), nên không được lưu.', body: 'Bấm Chạy tiếp để AI viết lại; nếu lặp lại, thử model dự phòng.', button: 'Chạy tiếp'},
    run_draft_cut: {title: 'Chương vẫn bị cụt sau lần AI viết tiếp.', body: 'Bản AI đã viết được lưu thành một phiên bản để bạn xem. Bấm Chạy tiếp để viết lại, hoặc tăng số chữ ra tối đa của vai Viết chương ở Thiết lập trước khi chạy.', button: 'Chạy tiếp'},
    run_draft_mid_sentence: {title: 'Bản nháp dừng giữa câu nên chương bị cụt.', body: 'Lượt viết dừng trước bước Sửa văn. Bản đã viết được lưu thành một phiên bản; bấm Chạy tiếp để viết lại.', button: 'Chạy tiếp'},
    run_already_ended: {title: 'Lượt viết đã kết thúc nên không còn gì để dừng.', body: 'Tải lại trang để xem kết quả của lượt viết.', button: 'Tải lại'},
    ch_chron_empty: {title: 'Chương {n} chưa có chữ nên chưa ghi biên niên được.', body: 'Viết hay dán chữ vào chương, lưu, rồi ghi biên niên.'},
    ch_chron_stale: {title: 'Chữ chương {n} đổi trong lúc máy ghi biên niên, nên kết quả không được lưu.', body: 'Lưu chương rồi bấm Lưu lại biên niên lần nữa.'},
    ch_chron_update_failed: {title: 'Đã ghi biên niên chương {n}, nhưng bước Cập nhật sổ truyện bị lỗi.', body: 'Sổ truyện chưa đổi theo chương này. Bấm Lưu lại biên niên lần nữa: biên niên được ghi lại và bước Cập nhật sổ truyện chạy lại.'},
    ch_update_need_chron: {title: 'Chương {n} chưa có biên niên nên chưa cập nhật sổ được.', body: 'Bấm Lưu lại biên niên ở trang viết; bước Cập nhật sổ truyện chạy ngay sau đó.'},
    kt_refine_stale: {title: 'Chữ chương {n} hay Thiết lập của sách đổi trong lúc AI sửa văn, nên bản sửa không được lưu.', body: 'Bản đang dùng giữ nguyên. Bấm Sửa văn lần nữa để AI sửa trên chữ mới.'},
    kt_refine_saved_check_failed: {title: 'Đã lưu bản sửa văn của chương {n}, nhưng app chưa dò lại được chữ mới.', body: 'Chữ mới đã vào sách, bản trước vẫn còn trong Phiên bản. Danh sách vấn đề của chương này có thể còn là của bản trước; lần sau bạn lưu chương, app sẽ dò lại.'},
    pd_bundle_broken: {title: 'Gói cập nhật sổ của chương {n} bị hỏng nên không nhận được.', body: 'Bỏ gói này, rồi lưu lại biên niên chương {n} để máy soạn gói mới.'},

    /* Nhân vật, thẻ đôi, xưng hô, Ai biết gì. */
    char_name_long: {title: 'Tên tối đa 100 ký tự.', body: 'Ghi tên gọi trong truyện; phần mô tả để ở hồ sơ.'},
    char_name_taken: {title: 'Sách đã có một người tên {name}.', body: 'Thêm một chữ để phân biệt, ví dụ kèm cách gọi hay quê quán, rồi lưu.'},
    char_alias_many: {title: 'Mỗi người có tối đa 20 tên gọi khác.', body: 'Bỏ bớt những tên ít dùng.'},
    char_alias_long: {title: 'Mỗi tên gọi khác tối đa 100 ký tự.'},
    char_alias_dup: {title: 'Tên gọi khác "{term}" ghi hai lần.', body: 'Bỏ bớt một lần.'},
    char_age_invalid: {title: 'Tuổi phải là một số nguyên từ 0 trở lên.', body: 'Chưa rõ tuổi thì để trống.'},
    char_now_value_empty: {title: 'Dòng tình trạng chưa có nội dung.', body: 'Ghi một câu nói tình trạng của nhân vật lúc này rồi lưu.'},
    char_locked_run: {title: 'Đang có lượt viết chạy nên chưa sửa được nhân vật.', body: 'Đợi lượt viết xong, hoặc bấm Dừng ở ô lượt viết, rồi sửa.'},
    char_no_prev: {title: 'Không còn bản trước để trả về.', body: 'Hồ sơ chưa có lần lưu nào trước đó để quay về.'},
    color_hue_range: {title: 'Sắc màu phải là một số từ 0 đến 359.'},
    color_hex_invalid: {title: 'Mã màu phải có dạng dấu # và sáu ký tự 0–9, a–f, ví dụ #8a3b2c.'},
    color_need_slot: {title: 'Chọn một màu lời thoại trước, rồi mới chỉnh tay mã màu.'},
    color_low_contrast: {title: 'Màu {hex} khó đọc trên nền {theme}: độ tương phản {ratio}:1, cần ít nhất 4,5:1.', body: 'Chọn màu đậm hơn cho Giấy dó, nhạt hơn cho Sơn mài, hoặc dùng một ô màu có sẵn.'},
    merge_trashed: {title: 'Không gộp được vào người đang ở Thùng rác.', body: 'Lấy lại người đó trước, hoặc chọn người khác.'},
    merge_alias_over: {title: 'Gộp xong, {name} sẽ có quá 20 tên gọi khác.', body: 'Bỏ bớt tên gọi khác của một trong hai người rồi gộp lại.'},
    cs_tier_only: {title: 'Chỉ thiết kế hồ sơ cho nhân vật hạng Chính hoặc Phụ.', body: 'Nâng {name} lên hạng Phụ hay Chính ở thẻ nhân vật trước.'},
    cs_routed_long: {title: 'Mục thứ {k} dài quá {max} ký tự.', body: 'Rút gọn mục đó rồi nhận lại.'},
    cs_routed_bond_long: {title: 'Nối mục thứ {k} vào lịch sử chung thì phần này sẽ dài quá {max} ký tự.', body: 'Rút gọn mục đó, hoặc rút gọn lịch sử chung ở thẻ đôi trước.'},
    pd_core_draft_cameo: {title: 'Chưa nhận được hồ sơ soạn sẵn vì {name} đang ở hạng Thoáng qua.', body: 'Nâng {name} lên hạng Phụ hay Chính ở thẻ nhân vật, rồi nhận lại.'},
    pair_exists: {title: 'Hai người này đã có thẻ đôi.', body: 'Mở thẻ đôi đang có để sửa.'},
    pair_day_before_open: {title: 'Ngày bắt đầu không được sớm hơn ngày {d}, ngày bắt đầu của thái độ đang dùng.', body: 'Chọn ngày {d} hoặc muộn hơn.'},
    kn_teller_same: {title: 'Người kể phải là một người khác trong sách.', body: 'Chọn người đã nói cho nhân vật này biết.'},
    xh_alt_self_many: {title: 'Tối đa 10 cách xưng khác.', body: 'Giữ những cách hay dùng nhất.'},
    xh_alt_call_many: {title: 'Tối đa 10 cách gọi khác.', body: 'Giữ những cách hay dùng nhất.'},
    xh_change_reason_long: {title: 'Lý do đổi tối đa 200 ký tự.'},

    /* Thế giới, Cốt truyện, Biên niên. */
    cn_content_empty: {title: 'Điều luôn đúng không được để trống.', body: 'Ghi một câu, hoặc bỏ điều này vào Thùng rác.'},
    mn_label_long: {title: 'Tên gọi tối đa 200 ký tự.'},
    mn_content_long: {title: 'Nội dung thật tối đa 2.000 ký tự.'},
    mn_solution_long: {title: 'Lời giải dự kiến tối đa 2.000 ký tự.'},
    mn_ch_order: {title: 'Chương giải phải từ chương gieo trở về sau.'},
    mn_keywords_invalid: {title: 'Từ khóa lộ lời giải: tối đa 20 từ, mỗi từ tối đa 50 ký tự.', body: 'Bỏ bớt từ, hoặc rút gọn từ quá dài.'},
    vh_cast_stale: {title: 'Danh sách vai có người đã bị xóa hay không còn trong sách.', body: 'Tải lại trang để danh sách cập nhật, rồi lưu lại.', button: 'Tải lại'},
    ah_add_arc_closed: {title: 'Chỉ thêm được hồi vào arc chưa đóng.', body: 'Mở lại arc, hoặc thêm hồi vào arc đang viết.'},
    ah_close_arc_open_acts: {title: 'Arc còn hồi chưa đóng.', body: 'Đóng các hồi của arc này trước, rồi đóng arc.'},
    ah_open_arc_blocked: {title: 'Sách đang có một arc đang viết.', body: 'Đóng arc ấy trước rồi mới mở viết arc này.'},
    ah_reopen_arc_not_active: {title: 'Arc chứa hồi này không còn đang viết, nên chưa mở lại hồi được.', body: 'Mở lại arc trước, rồi mở lại hồi.'},
    ah_cons_need_closed: {title: 'Chỉ gộp được hồi đã đóng và có chương đã viết.', body: 'Đóng hồi trước rồi bấm Gộp hồi.'},
    ah_cons_arc_need_closed: {title: 'Chỉ gộp được arc đã đóng.', body: 'Đóng arc trước rồi bấm gộp.'},
    ah_cons_acts_first: {title: 'Arc còn hồi chưa gộp.', body: 'Gộp từng hồi của arc trước, rồi gộp arc.'},
    ah_plan_closed: {title: 'Arc hay hồi đã đóng nên AI không chia chặng được.', body: 'Mở lại nếu bạn muốn lập lại kế hoạch.'},
    ah_prop_solution_long: {title: 'Ghép thêm phần đề xuất thì lời giải dự kiến sẽ dài quá 2.000 ký tự.', body: 'Rút gọn ô Lời giải dự kiến của mục này ở màn Mạch ngầm, rồi nhận lại.'},
    ah_prop_need_act_first: {title: 'Nhận hồi này trước, rồi mới nhận mạch ngầm của nó.'},
    ah_prop_stages_empty: {title: 'Danh sách chặng không được để trống.', body: 'Giữ ít nhất một chặng, hoặc bỏ qua mục này.'},

    /* Cài đặt, sao lưu. */
    cd_provider_name_invalid: {title: 'Tên nhà cung cấp chỉ gồm chữ thường không dấu, số, dấu gạch ngang hay gạch dưới, dài từ 1 đến 40 ký tự.'},
    cd_url_invalid: {title: 'Địa chỉ nhà cung cấp phải bắt đầu bằng http:// hoặc https://.', body: 'Chép đúng địa chỉ trong hướng dẫn của nhà cung cấp.'},
    cd_model_name_empty: {title: 'Chưa ghi tên model.', body: 'Ghi đúng tên model như nhà cung cấp đặt.'},
    cd_max_tokens_range: {title: 'Số chữ ra tối đa phải là số nguyên từ 256 đến 65.536.'},
    cd_config_broken: {title: 'Tệp cấu hình kết nối AI (config.toml) bị hỏng.', body: 'App chưa đọc được nhà cung cấp và model. Nếu bạn vừa sửa tệp này bằng tay, trả về như cũ, hoặc đối chiếu với config.example.toml trong thư mục app.'},
    cd_config_save_failed: {title: 'Chưa lưu được kết nối AI.', body: 'Đọc lý do trong Chi tiết kỹ thuật, sửa ô liên quan rồi lưu lại.'},
    cc_backup_verify_failed: {title: 'Đã tạo bản sao lưu, nhưng đọc lại thì không được.', body: 'Đừng dựa vào bản này. Bấm Sao lưu ngay lần nữa; nếu vẫn lỗi, xem ổ đĩa còn chỗ trống không.'},

    /* ---- GĐ8c: chữ chung ---- */
    sh_skip: {title: 'Bấm hoặc gõ phím bất kỳ để vào ngay'},
    sh_next_book: {title: 'Cuốn tiếp theo', body: 'Vẫn còn là nét phác'},
    nav_theme_day: {title: 'Nền Giấy dó', body: 'Đổi sang nền Giấy dó'},
    nav_theme_night: {title: 'Nền Sơn mài', body: 'Đổi sang nền Sơn mài'},
    ov_todo_done: {title: 'Không còn việc nào chờ bạn.'},
    ov_num_chapters: {title: 'chương đã có chữ, trong {t} chương dự kiến'},
    ov_num_words: {title: 'chữ, tính trên các bản đã lưu'},
    ov_act_closed: {title: 'Hồi {h} đã khép lại', body: '{title} có thêm một ngọn núi'},
    ed_chapter_head: {title: 'Chương {n}: {title}'},
    ch_title_kept: {title: 'Chương cần có tên nên app giữ tên cũ.'},
    save_both: {title: 'Tên chương: {a}. Chữ chương: {b}.'},
    save_part_saved: {title: 'đã lưu lúc {time}'},
    save_part_dirty: {title: 'có thay đổi chưa lưu'},
    save_part_saving: {title: 'đang lưu'},
    save_part_failed: {title: 'chưa lưu được'},
    save_nothing: {title: 'Không có thay đổi nào cần lưu.'},
    live_back_editor: {title: 'Về chương đang sửa'},
    live_back_ai: {title: 'Về Lần gọi AI'},
    live_done_count: {title: '{k} chữ, viết trong {time}'},
    live_done_note_old: {title: 'Đây là chữ của lượt viết này. Chương {n} đã được viết lại sau đó.'},
    live_done_note: {title: 'Chữ đã vào chương {n}. Bạn đọc lại và sửa được như mọi chương khác.'},
    live_saved_running: {title: 'Chữ đã vào chương {n}. Rời màn này không làm dừng lượt viết.'},
    live_not_saved: {title: 'Chữ ở trên chỉ để xem, chưa vào chương {n}.'},
    live_stage_wait: {title: 'Chờ chữ đầu'},
    live_stage_receive: {title: 'Đang nhận chữ'},
    live_stage_check: {title: 'Kiểm tra và sửa văn'},
    live_stage_ledger: {title: 'Ghi vào sổ truyện'},
    live_stage_failed: {title: '{stage}: dừng vì lỗi'},
    live_stage_stopped: {title: '{stage}: bạn đã dừng'},
    ready_progress: {title: '{k} trong {t} phần đã đủ'},
    ready_count_miss: {title: '{k} phần còn thiếu'},
    ready_count_soon: {title: '{k} phần nên làm sớm'},
    ready_count_wait: {title: '{k} phần chờ bạn'},
    ready_sketch_note: {title: 'Chỗ còn là nét phác là phần chưa đủ.'},
    ready_all: {title: 'Thuyền đã sẵn sàng rời bến', body: 'Cả {t} phần cần cho chương {n} đều đã đủ.'},
    bn_moon: {title: 'Trăng đêm ấy'},

    /* ---- GĐ8c: 8c.2 ---- */
    nav_expand: {title: 'Mở rộng'},
    nav_collapse: {title: 'Thu gọn'},
    nav_char_dot: {title: '{k} đề xuất chờ xem'},
    ask_ai: {title: 'Nhờ AI'},
    ask_ai_chapter: {title: 'Nhờ AI làm với chương {n}'},
    ask_ai_pack: {title: 'Xem AI sẽ nhận gì', body: 'Những phần app gửi cho AI ở từng bước.'},
    ask_ai_calls: {title: 'Lần gọi AI', body: 'Xem AI đã nhận gì, trả gì và tốn bao nhiêu.'},
    ask_ai_rewrite: {title: 'Viết lại chương này…', body: 'AI lập dàn ý mới, bạn duyệt rồi AI viết lại từ đầu.'},
    edit_stay: {title: 'Ở lại sửa'},
    edit_leave: {title: 'Bỏ và đi tiếp'},

    /* ---- GĐ8c: 8c.3 ---- */
    sh_first_book: {title: 'Tủ sách đang trống', body: 'Cuốn đầu tiên của bạn mới chỉ là nét phác trong sương.'},
    sh_writing_group: {title: 'Đang viết', body: '{k} cuốn'},
    sh_interrupted: {title: 'Việc còn dở'},
    st_more_book: {title: 'Tạo cuốn khác'},

    /* ---- GĐ8c: 8c.4 ---- */
    ov_act_done: {title: 'Chương {a} đến {b}, đã viết xong'},
    ov_act_writing: {title: 'Chương {a} đến {b}, đang viết'},
    ov_act_no_outline: {title: 'Chương {a} đến {b}, chưa có dàn ý'},
    ov_ch_work: {title: '{k} việc'},
    ov_ch_no_work: {title: 'Không còn việc nào ở chương này.'},
    ov_act_earlier: {title: 'Xem {k} chương trước của hồi này'},
    ov_act_earlier_work: {title: 'Xem {k} chương trước của hồi này, {m} chương còn việc'},
    ov_earlier: {title: 'Xem {k} chương trước'},
    ov_earlier_work: {title: 'Xem {k} chương trước, {m} chương còn việc'},
    ov_ch_manual: {title: '{k} chữ, bạn đã sửa tay'},
    ov_ch_failed: {title: 'Lượt viết dừng vì lỗi kết nối'},
    ov_todo_findings: {title: '{k} chỗ máy thấy ở {m} chương'},
    ov_todo_findings_one: {title: '{k} chỗ máy thấy ở chương {n}.', button: 'Mở xem'},
    ov_todo_pending: {title: '{k} mục sổ chờ duyệt ở {m} chương'},
    ov_todo_pending_one: {title: '{k} mục sổ chờ duyệt ở chương {n}.', button: 'Mở xem'},
    ov_todo_refine: {title: 'Sửa văn chưa đạt ở {m} chương'},
    ov_todo_refine_one: {title: 'Sửa văn chưa đạt ở chương {n}.', button: 'Mở xem'},
    ov_todo_no_focus: {title: '{act} chưa có nhân vật trọng tâm.', button: 'Chọn vai'},
    ov_todo_more: {title: 'Còn {k} chương nữa, xem đủ ở Kiểm tra.'},
    ov_menu_write: {title: 'Viết', body: 'Mở trang viết của chương này.'},
    ov_menu_rewrite: {title: 'Cho AI viết lại chương…'},

    /* ---- GĐ8c: 8c.5 ---- */
    ed_ai_resave: {title: 'Lưu lại biên niên', body: 'Máy đọc lại chữ hiện tại để ghi sổ truyện cho khớp.'},
    ed_ai_resave_due: {title: 'Nên làm: chữ chương đã đổi sau lần ghi gần nhất.'},
    ed_ai_rewrite_empty: {title: 'Chương chưa có chữ. Duyệt dàn ý để AI viết.'},
    ed_refined_count: {title: '{k} đoạn AI vừa sửa văn'},
    ed_work_findings: {title: '{k} chỗ nên xem'},
    ed_work_pending: {title: '{k} đề xuất chờ duyệt'},
    ed_findings_count: {title: '{k} chỗ máy thấy nên xem'},
    ed_refining: {title: 'AI đang sửa văn. Bạn đọc được, chữ chưa đổi cho tới khi xong.'},
    ed_refined_mark: {title: 'Vừa được sửa văn. Bấm để xem đoạn cũ'},
    ed_side_panel: {title: 'Chi tiết chương'},
    ed_ledger_stale: {title: 'Chưa khớp chữ hiện tại'},
    ed_ledger_fresh: {title: 'Đã khớp chữ hiện tại'},
    ed_export_saved: {title: 'Tải bản đã lưu'},
    sf_save_first: {title: 'Chương còn chữ chưa lưu.', body: 'App lưu lại trước rồi mới nhờ AI sửa, nên AI sửa trên đúng chữ bạn đang thấy.', button: 'Lưu rồi sửa văn'},
    sf_save_failed: {title: 'Chưa lưu được chữ của chương nên app chưa gọi AI.', body: 'Chữ bạn gõ còn nguyên trên trang.', button: 'Lưu lại rồi sửa văn'},
    sf_copy_first: {title: 'Muốn giữ thì chép chữ ra trước.'},

    /* ---- GĐ8c: 8c.7 ---- */
    ask_ai_outline: {title: 'Nhờ AI làm với dàn ý chương {n}'},
    ol_ai_redo: {title: 'Lập lại dàn ý…', body: 'AI bỏ dàn ý này và lập một dàn ý mới theo định hướng của bạn.'},
    ol_notes_both: {title: '{k} chỗ ưu tiên sửa và {m} chỗ nên xem'},
    ol_notes_block: {title: '{k} chỗ ưu tiên sửa'},
    ol_notes_observe: {title: '{k} chỗ nên xem'},
    ol_notes_pairs: {title: 'trong đó {c} cặp người chưa có xưng hô'},
    ol_notes_open: {title: 'Xem từng chỗ'},
    ol_notes_close: {title: 'Thu lại'},
    ol_pairs: {title: 'Chưa có xưng hô', body: 'Cách gọi ghi dưới mỗi cặp là gợi ý theo tuổi.'},
    ol_scene_more: {title: 'Xem chi tiết cảnh'},
    ol_scene_less: {title: 'Thu chi tiết'},
    ol_beat_open_line: {title: 'Nhịp mở, AI tự quyết kết thúc thế nào.'},
    ol_person_known: {title: 'Là {name}, đã có trong sách'},
    ol_editing: {title: 'Đang sửa {part}, chưa lưu.'},
    ol_scene_need_person: {title: 'Cảnh phải có ít nhất một người.'},
    ol_redo_running: {title: 'AI đang lập lại dàn ý chương {n}.', body: 'Xong thì dàn ý mới hiện ngay ở đây, chờ bạn duyệt.'},
    ol_redo_done: {title: 'Dàn ý mới đã xong, chờ bạn duyệt.'},
    kt_filter_empty: {title: 'Không có chương nào cần sửa lại.'},
    kt_chapters_done: {title: 'Mọi chương đều hết việc.'},
    kt_pick_many: {title: 'Chọn nhiều chỗ'},
    kt_pick_stop: {title: 'Thôi chọn'},
    lc_shared: {title: 'Việc chung của truyện'},
    lc_filter: {title: 'Xem dòng về'},
    lc_filter_all: {title: 'mọi người và mọi việc'},
    cmp_by_change: {title: 'Từng đoạn đổi'},
    cmp_position: {title: '{i} trong {k} chỗ đổi'},
    cmp_prev: {title: 'Chỗ đổi trước'},
    cmp_next: {title: 'Chỗ đổi sau'},
    cmp_para_added: {title: 'Đoạn {p}, mới thêm'},
    cmp_para_dropped: {title: 'Đoạn bị bỏ, từng đứng sau đoạn {p}'},
    cmp_hint: {title: 'Phím mũi tên trái, phải cũng chuyển chỗ.', body: 'Trả lại một đoạn thì app lưu thành một bản mới của chương.'},
    ai_total: {title: 'Cả sách đã gọi AI {k} lần, gửi đi {a} token, nhận về {b} token, mất {time}.', body: 'Trong đó {c} token là suy nghĩ, {d} token lấy từ bộ đệm.'},
    ai_open_errors: {title: 'Lỗi chưa xử lý'},
    ai_error_at: {title: '{name} dừng ở bước {step}, lúc {time}'},
    ai_call_detail: {title: 'Chi tiết lần gọi'},
    ai_outside_chapter: {title: 'Việc ngoài chương'},
    ai_col_sent: {title: 'Gửi đi'},
    ai_col_received: {title: 'Nhận về'},
    ai_tokens_sent: {title: 'Token gửi đi'},
    ai_tokens_received: {title: 'Token nhận về'},
    ai_tokens_thinking: {title: 'Trong đó suy nghĩ'},
    ai_tokens_cached: {title: 'Lấy từ bộ đệm'},
    ai_no_text_yet: {title: 'Chưa có chữ nào'},
    ai_no_text: {title: 'Không nhận được chữ nào.'},
    ai_background_fix: {title: 'Mở Tổng quan để chạy lại. Nếu lỗi lặp lại, xem chi tiết lần gọi để biết AI đã trả gì.'},

    /* ---- GĐ8c: 8c.7b ---- */
    ai_run_write: {title: 'Viết chương {n}'},
    ai_run_refine: {title: 'Sửa văn lại chương {n}'},
    ai_run_resave: {title: 'Lưu lại biên niên chương {n}'},
    ai_run_consolidate: {title: 'Gộp hồi'},

    /* ---- GĐ8c: 8c.8 ---- */
    char_views: {title: 'Cách xem nhân vật'},
    char_view_person: {title: 'Từng người'},
    char_view_cast: {title: 'Cả dàn'},
    char_now_pick: {title: 'Xem như sau chương nào', body: 'Thẻ hiện đúng như lúc hết chương ấy, chỉ để xem.'},
    char_line_hint: {title: 'Bấm vào một dòng để sửa, ghim hoặc xem dòng ấy do ai ghi.'},
    char_by_you: {title: 'Bạn ghi dòng này'},
    char_pinned: {title: 'Đã ghim.'},
    char_none_goal: {title: 'Chưa ghi mục tiêu đang theo đuổi.'},
    char_none_know: {title: 'Chưa ghi hiểu biết đời thường.'},
    char_none_both: {title: 'Chưa ghi mục tiêu đang theo đuổi và hiểu biết đời thường.'},
    char_core_todo: {title: 'Chưa ghi'},
    char_notes_empty: {title: 'Ghi chú riêng là chỗ của bạn, AI không đọc.', button: 'Viết ghi chú'},
    char_edit_leave: {title: 'Bỏ chữ đang sửa?', body: 'Bạn đang sửa hồ sơ mà chưa lưu. Đi tiếp thì chữ vừa gõ mất.'},
    add_new_leave: {title: 'Bỏ người mới đang ghi dở?', body: 'Thẻ "Người mới" còn chữ chưa lưu. Nâng hạng xong thì hộp này đóng và chữ ấy mất.'},
    char_text_leave: {title: 'Bỏ chữ vừa gõ?', body: 'Phần bạn đang viết chưa được lưu. Đi tiếp thì chữ vừa gõ mất.'},
    char_extra_note: {title: 'Người thoáng qua chỉ cần phác họa. Nếu còn quay lại nhiều lần thì nâng hạng để có hồ sơ đủ phần, tình trạng và quan hệ.', button: 'Nâng lên Phụ hoặc Chính…'},
    prop_card_waiting: {title: '{k} đề xuất của AI đang chờ bạn xem'},
    prop_log_accepted: {title: 'Đã nhận: {what}'},
    prop_log_skipped: {title: 'Đã bỏ qua: {what}'},
    prop_card_done: {title: 'Bạn đã xem hết đề xuất cho {name}.'},
    prop_card_others: {title: 'Còn chờ xem ở thẻ của:'},
    ask_ai_character: {title: 'Nhờ AI làm với {name}', body: 'AI chỉ đề xuất. Bạn nhận thì thẻ mới đổi.'},
    char_ai_waiting: {title: '{k} chỗ đang chờ bạn xem.'},
    char_ai_none: {title: 'Không có đề xuất nào đang chờ.'},
    char_ai_design: {title: 'Thiết kế nhân vật', body: 'Dán vài dòng ghi chú, AI soạn ba hướng hồ sơ để bạn chọn.'},
    char_ai_last: {title: 'Bản AI soạn lần trước, vẫn điền vào hồ sơ được.'},
    rel_tab: {title: 'Quan hệ và xưng hô'},
    rel_count: {title: '{name} đã có quan hệ hoặc cách gọi với {k} người.'},
    rel_half_count: {title: '{k} người mới có một chiều.'},
    rel_side: {title: '{name} nói với {other}'},
    rel_terms: {title: 'xưng {self}, gọi {call}'},
    rel_terms_none: {title: 'chưa có cách gọi'},
    rel_prop_terms: {title: 'AI đề xuất từ chương {n}: {name} xưng "{self}", gọi "{call}".'},
    rel_prop_pair: {title: 'AI đề xuất thẻ đôi cho hai người này.', button: 'Xem đề xuất'},
    rel_met: {title: 'Đã cùng có mặt mà chưa ghi cách gọi ({k})', body: 'Hai người ít nói chuyện với nhau thì để vậy cũng được. Cần thì đặt.'},
    rel_met_count: {title: 'cùng có mặt ở {k} chương'},
    rel_set: {title: 'Đặt cách {name} gọi {other}'},
    rel_edit: {title: 'Sửa cách gọi'},
    rel_delete: {title: 'Xóa cách gọi…'},
    rel_set_other: {title: 'Đặt xưng hô với người khác'},
    pair_start_missing: {title: 'Chưa ghi điểm xuất phát của hai người. Vẫn lưu được, nhưng AI sẽ không biết trước đây hai người ra sao với nhau.'},
    cast_range: {title: 'chương {a} đến {b}'},
    cast_range_written: {title: 'chương {a} đến {b}, đã viết {k}'},
    cast_no_roles: {title: 'chưa có danh sách vai'},
    cast_focus_mark: {title: 'trọng tâm của hồi'},
    cast_strip_note: {title: 'mỗi vạch một chương, vạch đậm là có mặt'},
    cast_help: {title: 'Cách đọc bảng'},
    cast_edit: {title: 'Sửa vai trong hồi'},
    cast_edit_leave: {title: 'Bỏ danh sách đang sửa?', body: 'Danh sách hồi {act} chưa lưu. Đi tiếp thì các lựa chọn vừa đổi mất.'},
    trash_char_count: {title: '{k} người trong thùng rác'},
    trash_char_back: {title: 'Về danh sách nhân vật'},

    /* ---- GĐ8c: 8c.9 ---- */
    ah_loose_acts: {title: 'Hồi chưa gắn arc ({k})'},
    ah_arc_empty: {title: 'Arc này chưa có hồi nào.'},
    ah_prop_act: {title: 'AI đề xuất cho hồi {n}'},
    ah_prop_arc: {title: 'AI đề xuất chia hồi cho arc {n}'},
    ah_prop_new: {title: 'có {k} mục mới'},
    ah_beats_edit: {title: 'Các chặng, mỗi dòng một chặng'},
    ah_ai_arc_note: {title: 'Đề xuất vài hồi cho arc này, bạn nhận từng hồi.'},
    ah_arc_not_merged: {title: 'Chưa gộp arc này.'},
    ah_arc_merge_again: {title: 'Gộp lại arc'},
    ah_merge_failed_tag: {title: 'Gộp chưa được'},
    ah_merge_running: {title: 'AI đang gộp. Bản tóm tắt cũ vẫn dùng tới khi bản mới xong.'},
    ah_summary_use: {title: 'AI đọc trước khi lập dàn ý'},
    ah_name_missing: {title: 'Ghi tên hồi trước khi lưu.'},
    ah_arc_name_missing: {title: 'Ghi tên arc trước khi lưu.'},
    th_chapters_optional: {title: 'Để trống hai ô chương nếu chưa định.'},
    th_strip_note: {title: 'Mỗi vạch cao là một chương có dàn ý nhắc tới tuyến, hoặc là chương gần nhất mà tuyến có tiến.'},
    th_no_question: {title: 'Chưa ghi câu hỏi của tuyến.'},
    th_group_done: {title: 'Đã xong, tạm gác, thùng rác ({k})'},
    mn_strip_note: {title: 'Chấm đặc là lần gieo mục mới, chấm rỗng là lần giải.'},
    mn_group_done: {title: 'Đã giải, đã bỏ, thùng rác ({k})'},
    mn_due_cleared: {title: 'Mục này không còn hạn giải.'},
    mn_drop_note: {title: 'AI thôi nhận mục này. Mở lại được ở nhóm cuối.'},
    mn_touch_deleted: {title: 'Đã xóa lần chạm.'},
    mn_advanced: {title: 'Nâng cao: chương, giới hạn và luật nuôi', body: 'Chỉ mở khi cần đặt giới hạn chương. Ô nào để trống thì theo mức.'},
    ab_group_done: {title: 'Ai cũng biết, chỉ tác giả giữ, thùng rác ({k})'},

    /* ---- GĐ8c: 8c.10 ---- */
    lr_list_open: {title: 'Các mục ({k})'},
    lr_filter_new: {title: 'Mới'},
    lr_filter_ai: {title: 'Luôn đưa vào AI'},
    lr_filter_secret: {title: 'Bí mật'},
    lr_filter_blank: {title: 'Chưa có nội dung'},
    bn_recent_chapters: {title: '12 chương gần nhất'},
    bn_mark_add: {title: 'Thêm mốc lịch'},
    bn_mark_edit: {title: 'Sửa nhãn mốc lịch'},
    bn_more_fields: {title: 'người liên quan, người biết lén, việc ngoài trang'},

    /* ---- GĐ8c: 8c.11 ---- */
    set_shared_note: {title: 'Giá trị ở đây dùng cho mọi sách không đặt riêng.'},
    cd_all_model_gone: {title: 'Lỗi: model không còn được phục vụ.'},
    cd_provider_new: {title: 'Nhà cung cấp mới'},
    cd_provider_adding: {title: 'Bạn đang thêm một nhà cung cấp AI.'},
    cd_key_hint: {title: 'Dán khóa API vào đây. Khóa chỉ nằm trong máy của bạn.'},
    cd_models_unused: {title: 'Model chưa vai nào dùng ({k})'},
    cd_reply_ok: {title: 'Kết nối được, trả lời sau {time}'},
    cd_reply_slow: {title: 'Chậm, trả lời sau {time}'},
    cc_backup_older: {title: 'Xem thêm {k} bản cũ hơn'},

    /* ---- GĐ8c: 8c.12 ---- */
    bs_notice: {title: '{title}: {what}.', button: 'Làm tiếp'},
    bs_world_skipped: {title: 'Chưa dựng thế giới cho sách này'},
    bs_next_questions: {title: 'Tiếp: xem câu AI hỏi'},
    bs_scene_own: {title: 'Nói thêm, hoặc viết điều bạn thích hơn'},
    bs_save_failed: {title: 'Chưa lưu được phần vừa sửa.'},
    bs_ai_busy: {title: 'AI đang làm một việc khác cho cuốn này. Đợi xong, hoặc bấm Dừng trước.'},
    bs_card_fold: {title: 'Thu hồ sơ lại'},
    bs_card_reopen: {title: 'Xem lại hồ sơ'},
  },

  /* ------------------------------------------------------------------------
     VIỆC TIẾP THEO
     Mỗi màn một danh sách, xét từ trên xuống, dùng dòng đầu tiên có điều kiện
     đúng. "calm" là dòng nhạt (không có việc gấp); thiếu "button" thì không
     có nút chính.
     ------------------------------------------------------------------------ */
  next: {
    /* Khu Nhân vật, màn thẻ nhân vật. "Người đang mở" là người có thẻ đang hiện. */
    char_card: [
      {id: 'no_character',
        when: 'Sách không có nhân vật nào (không tính người trong thùng rác).',
        text: 'Sách chưa có nhân vật. Thêm nhân vật chính đầu tiên để AI biết truyện xoay quanh ai.',
        button: 'Thêm nhân vật'},
      {id: 'editing',
        when: 'Đang sửa một khối trên thẻ (một mục hồ sơ, thẻ đôi, mục tiêu mới, hồ sơ soạn sẵn). Nút Lưu của khối là nút chính, dòng này không có nút (Q235 (1)). {what} là việc đang làm, ví dụ "tạo thẻ đôi cho Thành và Toàn", "xem hồ sơ AI soạn sẵn cho Bà hàng xôi".',
        text: 'Bạn đang {what}. Lưu xong, AI dùng bản mới từ chương {next}.',
        calm: true},
      {id: 'viewing_past',
        when: 'Thẻ đang ở chế độ xem như sau một chương cũ.',
        text: 'Bạn đang xem {name} như lúc hết chương {n}. Xem xong thì về lúc này để sửa.',
        button: 'Về lúc này', calm: true},
      {id: 'open_is_new',
        when: 'Người đang mở là người mới AI thấy trong chữ, mục "Người mới" của họ còn chờ duyệt.',
        text: '{name} mới có ở chương {n} và đang chờ bạn xem: là người mới hay là người đã có.',
        button: 'Làm theo lựa chọn'},
      {id: 'open_core_draft',
        when: 'Người đang mở có hồ sơ soạn sẵn chờ xem (AI soạn khi gộp hồi, sau khi bạn nâng người này khỏi hạng thoáng qua). {act} là hồi được gộp.',
        text: 'AI đã soạn sẵn hồ sơ cho {name} khi gộp {act}. Xem, sửa từng phần rồi lưu; chưa lưu thì hồ sơ giữ như cũ.',
        button: 'Xem hồ sơ soạn sẵn'},
      {id: 'open_redrafting',
        when: 'Mọi mục chờ duyệt của người đang mở đều đang được AI soạn lại. {n} là chương sinh ra các mục ấy.',
        text: 'AI đang soạn lại các đề xuất từ chương {n}. Xong thì đề xuất mới về {name} hiện ở đây.',
        calm: true},
      {id: 'open_has_proposals',
        when: 'Người đang mở có mục chờ duyệt khác (sửa hồ sơ, thẻ đôi mới, xưng hô mới, đổi xưng hô). {n} là chương sinh ra mục mới nhất.',
        text: 'Sau chương {n}, AI đề xuất đổi thẻ của {name} ở {k} chỗ. Bạn xem rồi nhận hoặc bỏ qua.',
        button: 'Xem {k} đề xuất'},
      {id: 'open_recheck',
        when: 'Thẻ người đang mở còn chỗ "Nên xem lại" chưa đánh dấu. {first} là chỗ đầu tiên theo thứ tự: dàn ý chương sắp viết, thẻ đôi, phần Lúc này, mục chờ duyệt.',
        text: 'Hồ sơ của {name} vừa đổi. Còn {k} chỗ có nhắc tới {name} nên xem lại cho khớp, bắt đầu từ {first}.',
        button: 'Mở {first}'},
      {id: 'open_profile_missing',
        when: 'Người đang mở ở hạng Chính hoặc Phụ mà Thông tin cơ bản hoặc Vốn sống và cách thể hiện còn trống. {field} là mục trống đầu tiên theo thứ tự đó.',
        text: 'Hồ sơ của {name} chưa có {field}. AI cần mục này mỗi khi {name} tham gia một cảnh.',
        button: 'Viết {field}'},
      {id: 'other_is_new',
        when: 'Có người mới AI thấy trong chữ (người khác người đang mở) còn chờ duyệt. Chọn người ở chương sớm nhất.',
        text: '{other} mới có ở chương {n} và đang chờ bạn xem: là người mới hay là người đã có.',
        button: 'Mở thẻ của {other}'},
      {id: 'other_has_proposals',
        when: 'Có người khác còn mục chờ duyệt. Chọn người có nhiều mục nhất; bằng nhau thì người ở hạng cao hơn, rồi theo tên.',
        text: 'Thẻ của {name} không còn việc chờ. {other} còn {k} đề xuất chờ xem.',
        button: 'Mở thẻ của {other}'},
      {id: 'act_without_cast',
        when: 'Hồi chứa chương sắp viết chưa có danh sách nhân vật trọng tâm.',
        text: 'Thẻ nhân vật không còn việc chờ. Hồi {act} chưa có danh sách nhân vật trọng tâm; lập trước khi viết chương {next}.',
        button: 'Lập danh sách hồi {act}'},
      {id: 'nothing',
        when: 'Còn lại.',
        text: 'Thẻ nhân vật không còn việc chờ.',
        calm: true}
    ],

    /* ---- Lượt 2: trang viết ----
       "Lượt viết của sách" là lượt viết mới nhất chưa xong của sách (mỗi lúc
       nhiều nhất một lượt chạy; nếu có hơn một thì lấy lượt ở chương số lớn
       nhất). {n} là chương của lượt ấy, {step} là bước của nó, {next} là chương
       sắp viết (chương sau chương có chữ mới nhất), {act} là hồi chứa {next}. */

    /* Tổng quan sách */
    overview: [
      {id: 'no_chapter',
        when: 'Sách chưa có chương nào (không tính chương trong thùng rác).',
        text: 'Sách chưa có chương nào. Viết chương 1: AI lập dàn ý trước, bạn duyệt rồi AI mới viết.',
        button: 'Viết chương 1'},
      {id: 'run_error',
        when: 'Lượt viết của sách đang ở trạng thái lỗi (dừng vì lỗi, bạn bấm Dừng, hay app tắt khi đang chạy).',
        text: 'Lượt viết chương {n} dừng ở bước {step}. Các bước đã xong được giữ; chạy tiếp để làm lại bước này.',
        button: 'Chạy tiếp'},
      {id: 'outline_waiting',
        when: 'Lượt viết của sách đang chờ duyệt dàn ý.',
        text: 'Dàn ý chương {n} đã xong và đang chờ bạn duyệt. Duyệt xong AI mới viết.',
        button: 'Duyệt dàn ý chương {n}'},
      {id: 'run_running',
        when: 'Lượt viết của sách đang chạy một bước.',
        text: 'Lượt viết chương {n} đang ở bước {step}. Trong lúc chờ, bạn vẫn đọc và sửa được các chương khác.',
        calm: true},
      {id: 'last_needs_resave',
        when: 'Chương có chữ mới nhất đã sửa sau lần ghi biên niên gần nhất, hoặc sổ của chương ấy đã được hoàn tác mà chưa ghi lại. {p} là chương ấy.',
        text: 'Chữ chương {p} đã đổi sau lần ghi sổ gần nhất. Lưu lại biên niên trước, để dàn ý chương {next} dựa đúng vào chữ đã sửa.',
        button: 'Lưu lại biên niên chương {p}'},
      {id: 'act_without_cast',
        when: 'Hồi chứa chương sắp viết chưa có danh sách nhân vật trọng tâm.',
        text: 'Hồi {act} chưa có danh sách nhân vật trọng tâm. Lập trước khi viết chương {next}, để AI biết hồi này xoay quanh ai.',
        button: 'Lập danh sách hồi {act}'},
      {id: 'write_next',
        when: 'Còn lại.',
        text: 'Chương {next} chưa viết. Viết tiếp: AI lập dàn ý trước, bạn duyệt rồi AI mới viết.',
        button: 'Viết chương {next}'}
    ],

    /* Duyệt dàn ý. {notes} là số chỗ ưu tiên sửa và số chỗ nên xem (ol_notes_*), chỉ kể loại có thật. */
    outline: [
      {id: 'editing',
        when: 'Đang sửa một cảnh hay mục tiêu chương. Nút Lưu của khối là nút chính, dòng này không có nút (Q235 (1)).',
        text: 'Bạn đang sửa {what}. Lưu xong rồi duyệt; AI viết theo dàn ý lúc bạn bấm Duyệt và viết.',
        calm: true},
      {id: 'not_waiting',
        when: 'Lượt viết của chương không còn ở bước chờ duyệt dàn ý (đã duyệt, đã dừng, hay đang lập lại).',
        text: 'Dàn ý này không còn chờ duyệt. Xem lượt viết đang ở đâu trên trang viết.',
        button: 'Mở trang viết'},
      {id: 'has_issues',
        when: 'Dàn ý còn chỗ ưu tiên sửa hoặc chỗ nên xem. Nút "Lập lại dàn ý…" là nút thường đứng cạnh.',
        text: 'Còn {notes}. Bạn vẫn duyệt được; AI sẽ tự xử lý phần còn thiếu theo cách nó đoán.',
        button: 'Duyệt và viết'},
      {id: 'clean',
        when: 'Còn lại.',
        text: 'Dàn ý không còn chỗ nào cần sửa. Duyệt để AI viết chương {n}.',
        button: 'Duyệt và viết'}
    ],

    /* Trình sửa chương. "Chương đang mở" là chương trên tờ giấy, {cur} là số của nó. */
    editor: [
      {id: 'save_conflict',
        when: 'Lần lưu vừa rồi của chương đang mở bị từ chối vì chương vừa có bản lưu mới ở nơi khác (thẻ khác hay lượt viết). Các nút nằm ở khung báo nên dòng này không có nút (8b.2).',
        text: 'Chương {cur} chưa lưu được vì vừa có bản mới lưu ở nơi khác. Chọn giữ bản nào ở khung báo ngay dưới.'},
      {id: 'local_draft',
        when: 'Trình duyệt còn bản nháp của chương đang mở, khác bản đã lưu, mà bạn chưa chọn dùng lại hay bỏ. Các nút nằm ở khung báo (8b.2).',
        text: 'Trình duyệt còn giữ chữ bạn gõ ở chương {cur} mà chưa lưu. Chọn dùng lại hay bỏ ở khung báo ngay dưới.'},
      {id: 'new_version',
        when: 'Chương đang mở vừa có bản mới lưu ở nơi khác mà trang vẫn hiện bản trước, và bạn chưa sửa gì. Các nút nằm ở khung báo (8b.2).',
        text: 'Chương {cur} vừa có bản mới. Mở bản mới hay so hai bản ở khung báo ngay dưới, khi bạn sẵn sàng.',
        calm: true},
      {id: 'running_here_after_draft',
        when: 'Lượt viết đang chạy ở chương đang mở và đã qua bước Viết chương (đang Sửa văn, Biên niên hay Cập nhật sổ truyện). {step} là bước đang chạy. Các nút nằm ở khung báo.',
        text: 'Máy đang {step} chương này. Lưu lúc này thì kết quả bước ấy không được ghi; đọc khung báo ngay dưới trước khi sửa tay.',
        calm: true},
      {id: 'run_error',
        when: 'Lượt viết của sách đang ở trạng thái lỗi.',
        text: 'Lượt viết chương {n} dừng ở bước {step}. Các bước đã xong được giữ; chạy tiếp để làm lại bước này.',
        button: 'Chạy tiếp'},
      {id: 'outline_waiting',
        when: 'Lượt viết của sách đang chờ duyệt dàn ý.',
        text: 'Dàn ý chương {n} đã xong và đang chờ bạn duyệt.',
        button: 'Duyệt dàn ý'},
      {id: 'running_here',
        when: 'Lượt viết của sách đang chạy, và đó là lượt của chương đang mở.',
        text: 'AI đang viết chương này. Chữ chỉ hiện trên tờ giấy khi bước Viết chương xong và đã qua kiểm tra; muốn xem trước thì mở chữ đang hiện.',
        button: 'Xem chữ đang hiện', calm: true},
      {id: 'running_other',
        when: 'Lượt viết của sách đang chạy ở chương khác. {k} = 0 dùng text_no_check; lượt ở chương khác đã qua bước Viết chương (đang Sửa văn, Biên niên hay Cập nhật sổ truyện) dùng text_after_draft (ưu tiên hơn text_no_check); còn lại dùng text.',
        text: 'AI đang viết chương {n}. Trong lúc chờ, bạn sửa chương {cur} hoặc xem {k} việc ở Kiểm tra.',
        text_no_check: 'AI đang viết chương {n}. Trong lúc chờ, bạn sửa chương {cur}.',
        text_after_draft: 'Lượt viết chương {n} đang ở bước {step}. Trong lúc chờ, bạn vẫn đọc và sửa được các chương khác.',
        calm: true},
      {id: 'cur_needs_resave',
        when: 'Chương đang mở là chương có chữ mới nhất, và chữ đã sửa sau lần ghi biên niên gần nhất hoặc sổ của nó đã được hoàn tác.',
        text: 'Chữ chương {cur} đã đổi sau lần ghi sổ gần nhất. Lưu lại biên niên để sổ truyện khớp với chữ.',
        button: 'Lưu lại biên niên'},
      {id: 'cur_has_work',
        when: 'Chương đang mở còn chỗ máy kiểm tra thấy chưa xử lý hoặc đề xuất đổi sổ chưa duyệt. {k} là tổng, đúng số trên nút Kiểm tra.',
        text: 'Chương {cur} còn {k} việc chờ bạn xem ở Kiểm tra.',
        button: 'Mở Kiểm tra'},
      {id: 'last_has_work',
        when: 'Chương có chữ mới nhất, khác chương đang mở, còn việc ở Kiểm tra. {n} là chương ấy, {k} là số việc.',
        text: 'Chương {n} còn {k} việc chờ bạn xem ở Kiểm tra.',
        button: 'Mở Kiểm tra'},
      {id: 'middle',
        when: 'Chương đang mở không phải chương có chữ mới nhất.',
        text: 'Chương {cur} không còn việc chờ. Sửa chữ ở đây không cập nhật sổ truyện; AI viết tiếp từ chương {next}.',
        calm: true},
      {id: 'write_next',
        when: 'Còn lại.',
        text: 'Chương {cur} không còn việc chờ. Viết chương {next}: AI lập dàn ý trước, bạn duyệt rồi AI mới viết.',
        button: 'Viết chương {next}'}
    ],

    /* Lần gọi AI (trang chỉ để xem: nút đưa về trang viết, không chạy gì ở đây) */
    ai: [
      {id: 'run_error',
        when: 'Lượt viết của sách đang ở trạng thái lỗi. {reason} là câu lỗi của lần gọi cuối cùng (mục ai_err_*).',
        text: 'Lượt viết chương {n} dừng ở bước {step}: {reason} Chạy tiếp ở trang viết.',
        button: 'Về trang viết'},
      {id: 'run_running',
        when: 'Lượt viết của sách đang chạy một bước.',
        text: 'Lượt viết chương {n} đang ở bước {step}. Trang này chỉ để xem.',
        button: 'Xem chữ đang hiện', calm: true},
      {id: 'nothing',
        when: 'Còn lại.',
        text: 'Không có lần gọi nào đang lỗi. Lần gọi gần nhất xong lúc {time}.',
        calm: true}
    ],

    /* ---- Lượt 3: các màn còn lại của trang Nhân vật, trang Kiểm tra ----
       {next} là chương sắp viết, {act} là hồi được nói tới. "Hồi đang viết" là
       hồi chứa {next}. "Dấu nhắc" là luật của bảng Nhân vật theo chương: người
       trọng tâm của hồi có mặt dưới bốn phần mười số chương đã viết của hồi (khi
       hồi có từ bốn chương viết xong), hoặc vắng mười chương liền tới chương mới
       nhất (Q236 (5)). {warn} là câu mx_warn_low hay mx_warn_gap. */

    /* Nhân vật theo chương */
    matrix: [
      {id: 'no_written',
        when: 'Sách chưa có chương nào viết xong.',
        text: 'Chưa có chương nào viết xong nên bảng chưa có số. Viết chương đầu ở trang viết.',
        button: 'Mở Tổng quan sách', calm: true},
      {id: 'focus_flag',
        when: 'Hồi đang viết có người trọng tâm bị dấu nhắc. Chọn người hạng cao hơn, rồi người vắng lâu hơn. {plan} là câu thêm khi dàn ý chương sắp viết có người ấy, ví dụ " Dàn ý chương 9 có Hạnh ở cảnh 4."',
        text: '{name} là trọng tâm của hồi {act} nhưng {warn}.{plan}',
        button: 'Xem dòng thời gian của {name}'},
      {id: 'act_without_cast',
        when: 'Hồi đang viết chưa có danh sách nhân vật.',
        text: 'Hồi {act} chưa có danh sách nhân vật trọng tâm nên bảng chưa nhắc được ai vắng. Lập trước khi viết chương {next}.',
        button: 'Lập danh sách hồi {act}'},
      {id: 'nothing',
        when: 'Còn lại.',
        text: 'Người trọng tâm của hồi {act} đều có mặt đều đặn. Không có việc gì ở màn này.',
        calm: true}
    ],

    /* Vai trong hồi. {first} là chương đầu tiên của hồi mà AI sẽ dùng danh sách: chương sắp viết nếu nó thuộc hồi ấy, không thì chương đầu của hồi. */
    acts: [
      {id: 'editing',
        when: 'Đang lập hay sửa danh sách của một hồi. Nút Lưu của hồi ấy là nút chính.',
        text: 'Đang lập danh sách hồi {act}. Lưu xong, AI dùng danh sách này từ khi lập dàn ý chương {first}.',
        button: 'Lưu danh sách hồi {act}'},
      {id: 'cast_missing',
        when: 'Có hồi chưa có danh sách nhân vật, xét từ hồi đang viết trở đi theo thứ tự; lấy hồi đầu tiên như vậy.',
        text: 'Hồi {act} chưa có danh sách nhân vật. Lập trước khi viết chương {first}, để AI biết hồi này xoay quanh ai.',
        button: 'Lập danh sách hồi {act}'},
      {id: 'focus_missing',
        when: 'Như luật cast_missing, nhưng hồi ấy đã có danh sách mà chưa chọn ai làm trọng tâm.',
        text: 'Hồi {act} đã có danh sách nhân vật nhưng chưa có ai là trọng tâm. Chọn trước khi viết chương {first}, để AI biết hồi này xoay quanh ai.',
        button: 'Chọn trọng tâm hồi {act}'},
      {id: 'no_acts',
        when: 'Sách chưa có hồi nào.',
        text: 'Sách chưa chia hồi nên chưa cần danh sách nhân vật cho từng hồi. Không có việc gì ở màn này.',
        calm: true},
      {id: 'focus_flag',
        when: 'Hồi đang viết có người trọng tâm bị dấu nhắc (như luật focus_flag của bảng Nhân vật theo chương).',
        text: '{name} là trọng tâm của hồi {act} nhưng {warn}. Nếu đúng ý bạn thì cứ để vậy.',
        button: 'Xem theo chương', calm: true},
      {id: 'nothing',
        when: 'Còn lại.',
        text: 'Hồi đang viết và các hồi sau đều đã có danh sách nhân vật. Không còn việc gì ở màn này.',
        calm: true}
    ],

    /* Xưng hô. "Người đang mở" là người đang chọn ở cột trái. "Cặp thiếu một chiều": người kia đã có cách gọi người này mà chiều ngược lại chưa có (người kia không ở thùng rác). */
    address: [
      {id: 'need_two',
        when: 'Sách có dưới hai nhân vật (không tính người trong thùng rác).',
        text: 'Cần ít nhất hai nhân vật mới đặt được xưng hô.',
        button: 'Thêm nhân vật'},
      {id: 'open_missing',
        when: 'Người đang mở có cặp thiếu một chiều. Ưu tiên cặp có cả hai người trong dàn ý chương sắp viết, rồi cặp cùng có mặt ở nhiều chương nhất. {plan} là câu thêm khi dàn ý chương sắp viết có cả hai, ví dụ " Dàn ý chương 9 có cả hai người, nên đặt trước khi viết."',
        text: '{other} đã có cách gọi {name} mà {name} chưa có cách gọi {other}.{plan}',
        button: 'Đặt cách {name} gọi {other}'},
      {id: 'other_missing',
        when: 'Người đang mở không thiếu chiều nào, mà người khác còn. Chọn người hạng cao nhất có cặp thiếu, rồi theo tên.',
        text: '{name} không còn cặp nào thiếu một chiều. {other} còn {k} cặp thiếu.',
        button: 'Xem {other}', calm: true},
      {id: 'nothing',
        when: 'Còn lại.',
        text: 'Không còn cặp nào thiếu một chiều. Không có việc gì ở màn này.',
        calm: true}
    ],

    /* Thùng rác nhân vật */
    trash: [
      {id: 'has_people',
        when: 'Thùng rác có người.',
        text: 'Thùng rác có {k} người. Không có việc gì cần làm; lấy lại khi cần.',
        calm: true},
      {id: 'nothing',
        when: 'Còn lại.',
        text: 'Thùng rác trống. Không có việc gì ở màn này.',
        calm: true}
    ],

    /* Kiểm tra. {n} là chương đang xem; {k} số chỗ máy thấy còn mở, {m} số mục chờ duyệt còn mở. Thẻ con đang mở (Phát hiện, Chờ duyệt, Sổ đã đổi, So hai bản) là một phần của điều kiện. */
    check: [
      {id: 'load_failed',
        when: 'Lần tải danh sách gần nhất lỗi; trang đang hiện bản cũ. {time} là giờ của bản đang hiện.',
        text: 'Danh sách chưa tải lại được; những gì đang hiện là bản lúc {time}. Tải lại rồi xem tiếp.',
        button: 'Tải lại'},
      {id: 'no_text',
        when: 'Chương đang xem chưa có chữ.',
        text: 'Chương {n} chưa có chữ nên chưa có gì để kiểm tra. Viết chương ở trang viết.',
        button: 'Mở trang viết', calm: true},
      {id: 'refining',
        when: 'Đang sửa văn chương này (bấm từ trang này).',
        text: 'AI đang sửa văn chương {n}; xong thì kết quả hiện ngay ở đây.',
        calm: true},
      {id: 'bundle_pending',
        when: 'Chương có gói cập nhật sổ chờ duyệt (sửa văn chưa đạt nên sổ chưa tự ghi). Xét trước luật sửa văn chưa đạt, vì sổ cần khớp trước khi viết chương sau.',
        text: 'Sổ truyện chưa ghi gì từ chương {n}: mọi thay đổi nằm trong một gói chờ bạn duyệt.',
        button: 'Xem gói cập nhật sổ'},
      {id: 'refine_failed_latest',
        when: 'Thẻ báo "Sửa văn chưa đạt" của chương còn mở (bạn chưa chọn Giữ bản đang dùng, tức chưa bỏ qua phát hiện sửa văn chưa đạt), và chương là chương có chữ mới nhất.',
        text: 'Sửa văn chương {n} chưa đạt nên chương giữ bản cũ. Cho AI sửa lại, hoặc giữ bản đang dùng và sửa tay chỗ máy thấy.',
        button: 'Sửa lại chương {n}'},
      {id: 'refine_failed_older',
        when: 'Thẻ báo "Sửa văn chưa đạt" của chương còn mở, và chương đã có chương sau viết tiếp. {p} là đoạn của việc chính; không còn chỗ nào thì nút mở chương.',
        text: 'Sửa văn chương {n} chưa đạt nên chương giữ bản cũ. Chương này đã có chương sau nên AI không sửa lại được; xem chỗ máy thấy và sửa tay.',
        button: 'Mở đoạn {p} trong trang viết'},
      {id: 'refine_failed_older_nopos',
        when: 'Như refine_failed_older, nhưng không còn chỗ máy thấy, hoặc việc chính không gắn với đoạn nào.',
        text: 'Sửa văn chương {n} chưa đạt nên chương giữ bản cũ. Chương này đã có chương sau nên AI không sửa lại được; xem chỗ máy thấy và sửa tay.',
        button: 'Mở chương {n} trong trang viết'},
      {id: 'findings_open',
        when: 'Đang ở Phát hiện và còn chỗ máy thấy chưa bỏ qua. {ledger} là " và 3 mục sổ chờ bạn duyệt" khi còn mục chờ duyệt. {p} là đoạn của việc chính (mức cao nhất, rồi đứng trước).',
        text: 'Chương {n} còn {k} chỗ máy kiểm tra thấy{ledger}. Xem chỗ ở đoạn {p} trước.',
        button: 'Mở đoạn {p} trong trang viết'},
      {id: 'findings_open_nopos',
        when: 'Như findings_open, nhưng việc chính không gắn với đoạn nào.',
        text: 'Chương {n} còn {k} chỗ máy kiểm tra thấy{ledger}. Chỗ cần xem trước không gắn với đoạn nào; mở chương ở trang viết để xem.',
        button: 'Mở chương {n} trong trang viết'},
      {id: 'findings_clear',
        when: 'Đang ở Phát hiện, không còn chỗ mở, còn mục chờ duyệt.',
        text: 'Chữ chương {n} không còn chỗ nào cần xem. Còn {m} mục sổ chờ bạn duyệt.',
        button: 'Xem Chờ duyệt'},
      {id: 'pending_new',
        when: 'Đang ở Chờ duyệt và còn người mới chờ. Chọn người có vẻ trùng tên trước, rồi theo thứ tự xuất hiện. {dup} là ", vì có vẻ trùng tên" khi người ấy có vẻ trùng.',
        text: '{m} mục sổ chờ duyệt. {c} người mới cần bạn xem riêng, bắt đầu từ {name}{dup}; các mục còn lại nhận được một lần.',
        button: 'Xem {name}'},
      {id: 'pending_core_draft',
        when: 'Đang ở Chờ duyệt và còn hồ sơ soạn sẵn chờ xem.',
        text: 'AI đã soạn sẵn hồ sơ cho {name} khi gộp {act}. Xem, sửa từng phần rồi lưu ở thẻ của {name}.',
        button: 'Mở thẻ của {name}'},
      {id: 'pending_rest',
        when: 'Đang ở Chờ duyệt và chỉ còn mục nhận được một lần.',
        text: '{m} mục sổ chờ duyệt, đều nhận được một lần. Xem qua, bỏ qua mục sai rồi nhận phần còn lại.',
        button: 'Chọn {m} mục nhận được một lần'},
      {id: 'ledger_filtered',
        when: 'Đang ở Sổ đã đổi, lọc theo một người.',
        text: 'Đây là những gì sổ ghi về {name} từ chương {n}, cả phần máy tự ghi lẫn phần bạn nhận. Dòng nào sai thì hoàn tác dòng đó.',
        calm: true},
      {id: 'ledger_empty',
        when: 'Đang ở Sổ đã đổi mà chương chưa làm sổ đổi gì. {rest} là " Chương 20 còn 4 mục sổ đang đợi bạn ở Chờ duyệt." khi thẻ khác còn việc.',
        text: 'Sổ chưa ghi thay đổi nào từ chương {n}.{rest}',
        calm: true},
      {id: 'ledger_left',
        when: 'Đang ở Sổ đã đổi mà Phát hiện hoặc Chờ duyệt còn việc. {left} như ở nothing_here.',
        text: 'Sổ đã ghi các thay đổi dưới đây từ chương {n}; thấy dòng nào sai thì hoàn tác dòng đó. Chương {n} còn {left}.',
        calm: true},
      {id: 'ledger',
        when: 'Đang ở Sổ đã đổi.',
        text: 'Sổ đã ghi các thay đổi dưới đây từ chương {n}. Không có việc gì phải làm; thấy dòng nào sai thì hoàn tác dòng đó.',
        calm: true},
      {id: 'compare',
        when: 'Đang ở So hai bản và chương có bản sửa văn. {changes} là các số khác 0, ví dụ "đổi 3 đoạn, thêm 1 đoạn, bỏ 2 đoạn".',
        text: 'Bước sửa văn {changes}. Đoạn nào bản trước hay hơn thì trả lại từng đoạn.',
        calm: true},
      {id: 'nothing_here',
        when: 'Thẻ đang mở không có việc nhưng thẻ khác còn. {left} là phần còn lại, ví dụ "8 chỗ máy kiểm tra thấy ở Phát hiện".',
        text: 'Ở đây không có việc gì. Chương {n} còn {left}.',
        calm: true},
      {id: 'nothing',
        when: 'Còn lại.',
        text: 'Chương {n} không còn việc gì: không còn chỗ máy thấy, không còn mục chờ duyệt.',
        calm: true}
    ],

    /* ---- Lượt 4a: Thế giới và Biên niên ---- */
    /* Thế giới: Bối cảnh (hồ sơ bối cảnh và Điều luôn đúng) */
    world: [
      {id: 'editing',
        when: 'Đang sửa hồ sơ bối cảnh hay một điều luôn đúng. Nút Lưu của khối là nút chính, dòng này không có nút (Q235 (1)). {what} là việc đang làm, ví dụ "sửa hồ sơ bối cảnh", "sửa điều số 4".',
        text: 'Bạn đang {what}. Lưu xong, AI dùng bản mới từ lần gọi sau; bản trước vào Lịch sử sửa.',
        calm: true},
      {id: 'profile_unset',
        when: 'Một trong ba câu đầu về bối cảnh còn chưa chọn. {fields} là tên các câu ấy.',
        text: 'Hồ sơ bối cảnh còn chưa chọn: {fields}. Chọn đủ để AI biết người trong truyện xưng hô và dùng từ thế nào.',
        button: 'Sửa hồ sơ'},
      {id: 'narrator_missing',
        when: 'Ngôi kể là ngôi thứ nhất hoặc ngôi thứ ba theo một nhân vật, mà chưa chọn người kể hoặc người kể đang ở thùng rác. {pov} là tên ngôi kể.',
        text: 'Truyện kể ở {pov} nhưng chưa có người kể. Chọn người kể để AI biết truyện bám theo ai.',
        button: 'Sửa hồ sơ'},
      {id: 'canon_long',
        when: 'Điều luôn đúng có quá 12 điều (ngưỡng tạm, Q236 (5)).',
        text: 'Danh sách "Điều luôn đúng" có {k} điều. Chuyển những điều chỉ cần ở vài chương sang Sổ thiết lập để AI nhớ chắc những điều còn lại.',
        button: 'Mở Sổ thiết lập'},
      {id: 'canon_empty',
        when: 'Chưa có điều luôn đúng nào (không tính thùng rác).',
        text: 'Chưa có điều luôn đúng nào. Ghi vài điều AI không được viết trái suốt truyện, ví dụ tuổi, quan hệ họ hàng, chỗ ở của các nhân vật chính.',
        button: 'Thêm điều đầu tiên'},
      {id: 'nothing',
        when: 'Còn lại.',
        text: 'Bối cảnh đã đủ để viết. Không có việc gì cần làm ở màn này.',
        calm: true}
    ],

    /* Thế giới: Sổ thiết lập. "Thứ tự cây" là thứ tự các mục hiện ở cột trái khi mở hết các nhánh. */
    lore: [
      {id: 'editing',
        when: 'Đang thêm hay sửa một mục. Nút Lưu của mục là nút chính, dòng này không có nút. {what} là việc đang làm, ví dụ "thêm một mục dưới Địa danh", "sửa mục Bến Vạn".',
        text: 'Bạn đang {what}. Lưu xong, mục có hiệu lực từ lần gọi AI sau.',
        calm: true},
      {id: 'trash_view',
        when: 'Đang xem thùng rác của sổ. {k} là số mục gốc trong thùng rác.',
        text: 'Thùng rác có {k} mục. Không có việc gì cần làm; lấy lại khi cần.',
        calm: true},
      {id: 'empty',
        when: 'Sổ không có mục nào (không tính thùng rác).',
        text: 'Sổ thiết lập còn trống. Ghi những điều AI cần biết về nơi chốn, nếp sống, đồ vật của truyện; mỗi điều một mục.',
        button: 'Viết mục đầu tiên'},
      {id: 'ai_no_content',
        when: 'Có mục bật "Luôn đưa vào AI" mà chưa có nội dung; lấy mục đầu tiên theo thứ tự cây.',
        text: 'Mục "{title}" đang gửi cho AI nhưng chưa có nội dung, nên AI chỉ biết cái tên. Viết vài câu cho mục này.',
        button: 'Mở mục này'},
      {id: 'chronicle_new',
        when: 'Có mục do bước Biên niên thêm sau chương có chữ mới nhất mà bạn chưa sửa lần nào. {k} là số mục, {n} là chương.',
        text: 'Biên niên vừa thêm {k} nơi chốn mới sau chương {n}. Xem lại, viết thêm nội dung để AI dùng được khi một cảnh diễn ra ở nơi ấy.',
        button: 'Xem mục mới'},
      {id: 'nothing',
        when: 'Còn lại. {a} là số mục đang bật "Luôn đưa vào AI".',
        text: 'Sổ thiết lập không có việc gì cần làm. {a} mục đang gửi cho AI ở mọi chương.',
        calm: true}
    ],

    /* Thế giới: Lịch sử sửa */
    world_history: [
      {id: 'empty',
        when: 'Chưa có lần sửa nào ở cả ba phần.',
        text: 'Chưa có lần sửa nào. Mỗi lần bạn sửa thế giới, app giữ bản trước và bản sau ở đây.',
        calm: true},
      {id: 'nothing',
        when: 'Còn lại.',
        text: 'Mỗi lần sửa thế giới đều có bản trước và bản sau. Khôi phục một bản cũ cũng là một lần sửa, nên luôn quay lại được.',
        calm: true}
    ],

    /* Biên niên. {n} là chương có chữ mới nhất. */
    timeline: [
      {id: 'backward',
        when: 'Có chương lùi ngày: ngày bắt đầu sớm hơn ngày bắt đầu của chương liền trước có ngày, bỏ qua chương có tầng truyện "Giấc mơ, hồi tưởng" (cách mã đang tìm). Lấy chương đầu tiên như vậy; {c} là chương ấy, {d} ngày bắt đầu của nó, {p} và {pd} là chương trước và ngày bắt đầu của chương trước.',
        text: 'Chương {c} bắt đầu ở ngày {d}, sớm hơn ngày bắt đầu của chương {p} (ngày {pd}). Sửa ngày của chương {c}; nếu chương là hồi tưởng hay giấc mơ thì đặt tầng truyện của chương cho đúng.',
        button: 'Mở chương {c}'},
      {id: 'stale',
        when: 'Chương có chữ mới nhất đã sửa sau lần ghi biên niên (bản đang dùng khác bản đã ghi biên niên).',
        text: 'Chương {n} đã sửa sau lần ghi biên niên, nên biên niên chưa có những thay đổi ấy. Lưu lại biên niên của chương {n} trong trang viết.',
        button: 'Mở chương {n}'},
      {id: 'empty',
        when: 'Biên niên chưa có sự kiện nào (không tính thùng rác).',
        text: 'Biên niên còn trống. Viết xong chương đầu, bước Biên niên sẽ ghi các việc của chương vào đây.',
        calm: true},
      {id: 'long',
        when: 'Còn lại, và sách có hồi đã gộp (các hồi ấy gập sẵn).',
        text: 'Biên niên đã cập nhật tới chương {n}. Các hồi đã xong được gập lại; bấm một hồi để xem.',
        calm: true},
      {id: 'nothing',
        when: 'Còn lại.',
        text: 'Biên niên đã cập nhật tới chương {n}. Không có việc gì cần làm.',
        calm: true}
    ],

    /* ---- Lượt 4b: Cốt truyện ----
       Arc và hồi. {n} là hồi được nói tới, {c} chương đầu của hồi ấy chưa viết. */
    arc: [
      {id: 'editing',
        when: 'Đang sửa kế hoạch hồi hay một chặng. Nút Lưu của khối là nút chính, dòng này không có nút (Q235 (1)).',
        text: 'Bạn đang sửa kế hoạch hồi {n}. Lưu xong, app đánh dấu những chỗ dựa trên phần cũ để bạn xem lại.',
        calm: true},
      {id: 'needs_review',
        when: 'Có chặng hay dàn ý chương mang nhãn "Cần xem lại" sau lần sửa kế hoạch hồi. {list} là các chỗ ấy, ví dụ "Chặng 4 và dàn ý chương 9"; nút trỏ tới dàn ý nếu có, không thì tới chặng đầu tiên.',
        text: '{list} cần xem lại vì kế hoạch hồi {n} vừa đổi phần {field}.',
        button: 'Xem {first}'},
      {id: 'proposal',
        when: 'Có đề xuất của AI cho một arc hay hồi còn phần chưa nhận, chưa bỏ qua. {unit} là "hồi 3" hay "arc 1".',
        text: 'AI đã đề xuất cho {unit}. Xem từng phần rồi nhận hoặc bỏ qua.'},
      {id: 'cons_redo',
        when: 'Một hồi đã đóng có trạng thái gộp "Cần gộp lại". Lấy hồi gần nhất.',
        text: 'Hồi {n} cần gộp lại: tóm tắt một chương trong hồi đã đổi sau lần gộp, nên các chương sau đang đọc bản tóm tắt cũ.',
        button: 'Gộp lại hồi {n}'},
      {id: 'cons_none',
        when: 'Hồi đóng gần nhất chưa gộp lần nào.',
        text: 'Hồi {n} đã đóng mà chưa gộp. Gộp để AI tóm lại hồi cho các chương sau đọc.',
        button: 'Gộp hồi {n}'},
      {id: 'plan_missing',
        when: 'Hồi đang viết, hoặc hồi Dự định ngay sau nó, chưa có chặng hay chưa có danh sách vai. {what} là phần còn thiếu, ví dụ "các chặng và danh sách vai".',
        text: 'Hồi {n} chưa có {what}. Lập trước khi viết chương {c}.',
        button: 'AI chia chặng cho hồi {n}'},
      {id: 'close_suggested',
        when: 'Hồi đang viết được gợi ý đóng: đã giải từ bốn phần năm số mạch ngầm chính, hoặc đã đủ số chương dự kiến. {reason} là lý do tương ứng.',
        text: 'Hồi {n} {reason}. Xem lại, rồi đóng hồi nếu việc của hồi đã xong.',
        button: 'Đóng hồi {n}…'},
      {id: 'arc_close',
        when: 'Mọi hồi của arc đang viết đã đóng.',
        text: 'Mọi hồi của arc {n} đã đóng. Đóng arc rồi gộp arc để AI tóm lại cả arc.',
        button: 'Đóng arc {n}…'},
      {id: 'empty',
        when: 'Sách chưa có arc hay hồi nào.',
        text: 'Chưa có arc hay hồi nào. Viết chương đầu thì app tự tạo arc 1 và hồi 1; muốn định hướng trước thì thêm một arc.',
        button: 'Thêm arc'},
      {id: 'nothing',
        when: 'Còn lại.',
        text: 'Hồi {n} đang viết theo kế hoạch. Không có việc gì cần làm.',
        calm: true}
    ],

    /* Tuyến truyện. {title} là tuyến được nói tới. */
    threads: [
      {id: 'editing',
        when: 'Đang sửa hay thêm một tuyến. Nút Lưu của khối là nút chính, dòng này không có nút.',
        text: 'Bạn đang sửa tuyến "{title}". Lưu xong, bước Lập dàn ý nhận bản mới từ chương sau.',
        calm: true},
      {id: 'overdue',
        when: 'Tuyến Đang viết mà chương sắp viết đã quá chương đóng. Lấy tuyến quá lâu nhất, tuyến chính trước.',
        text: 'Tuyến "{title}" định khép ở chương {c} mà vẫn đang viết. Cho tuyến khép ở chương {next}, dời chương đóng, hoặc đánh dấu đã xong.',
        button: 'Xem tuyến này'},
      {id: 'dormant_main',
        when: 'Có tuyến chính đứng yên quá ngưỡng (cách app tính tuyến ngủ quên). Lấy tuyến đứng yên lâu nhất.',
        text: 'Tuyến chính "{title}" đã {k} chương chưa tiến. Bước Lập dàn ý sẽ được dặn đẩy tuyến này ở chương {next}; muốn để yên thì tạm gác.',
        button: 'Xem tuyến này'},
      {id: 'count',
        when: 'Số tuyến chính hay tuyến phụ đang viết vượt mức nên có (mặc định 3 và 8).',
        text: 'Đang có {k} tuyến {level} đang viết, nhiều hơn mức nên có ({cap}). Cân nhắc gộp hay khép bớt một tuyến.'},
      {id: 'dormant_sub',
        when: 'Có tuyến phụ đứng yên quá ngưỡng. Lấy tuyến đứng yên lâu nhất.',
        text: 'Tuyến phụ "{title}" đã {k} chương chưa tiến. Cho tuyến tiến, hoặc tạm gác nếu chưa cần.',
        button: 'Xem tuyến này'},
      {id: 'empty',
        when: 'Chưa có tuyến nào (không tính thùng rác).',
        text: 'Chưa có tuyến truyện nào. Thêm tuyến khi muốn AI giữ một mạch chuyện qua nhiều chương.',
        button: 'Thêm tuyến'},
      {id: 'nothing',
        when: 'Còn lại.',
        text: 'Các tuyến đang tiến bình thường. Không có việc gì cần làm.',
        calm: true}
    ],

    /* Mạch ngầm. {title} là mục được nói tới. */
    foreshadows: [
      {id: 'overdue',
        when: 'Mục đang mở mà chương sắp viết đã quá "Nên giải trước chương". Lấy mục quá hạn lâu nhất, mục chính trước.',
        text: '"{title}" đã quá hạn giải (nên giải trước chương {c}). Giải ở chương {next}, hoặc dời hạn.',
        button: 'Mở mục này'},
      {id: 'due_unnurtured',
        when: 'Mục sắp tới hạn (còn 2 chương trở xuống) mà chưa đủ luật nuôi, nên AI chưa được giải.',
        text: '"{title}" sắp tới hạn ở chương {c} mà mới gieo {a} trong {b} lần, nên AI chưa được giải. Gieo thêm ở chương {next}, hoặc dời hạn.',
        button: 'Mở mục này'},
      {id: 'due_unfed',
        when: 'Mục sắp tới hạn (còn 2 chương trở xuống), đã gieo đủ lần mà chưa nuôi đủ số chương, nên AI chưa được giải.',
        text: '"{title}" nên giải trước chương {c}, nhưng mới gieo được {a} chương, chưa đủ {b} chương như đã đặt nên AI chưa được giải. Dời hạn giải, hoặc giảm số ở ô "Nuôi ít nhất mấy chương".',
        button: 'Mở mục này'},
      {id: 'due_soon',
        when: 'Mục sắp tới hạn (còn 2 chương trở xuống) và đã đủ luật nuôi.',
        text: '"{title}" sắp tới hạn ở chương {c}. Xem lời giải dự kiến trước khi lập dàn ý chương {next}.',
        button: 'Mở mục này'},
      {id: 'stale',
        when: 'Mục đã quá số chương "nhắc mỗi" kể từ lần chạm gần nhất. Lấy mục lâu nhất, mục chính trước.',
        text: '"{title}" đã {k} chương chưa nhắc. Bước Lập dàn ý sẽ được dặn đưa mục này lên trang ở chương {next}.',
        button: 'Mở mục này'},
      {id: 'auto_dropped',
        when: 'App vừa tự bỏ một mục sau chương có chữ mới nhất.',
        text: 'App vừa tự bỏ "{title}" vì đã {k} chương không được nhắc. Mở lại nếu bạn vẫn cần.',
        button: 'Xem mục này'},
      {id: 'acts_imbalance',
        when: 'Hồi đang viết gieo mục mới nhiều hơn số mục giải từ 3 trở lên (ngưỡng tạm, chỉnh được sau).',
        text: 'Hồi {n} gieo {a} mục mới mà mới giải {b}. Cân nhắc giải bớt một mục cũ trước khi gieo thêm.',
        calm: true},
      {id: 'empty',
        when: 'Chưa có mục nào (không tính thùng rác và sự thật ở Ai biết gì).',
        text: 'Chưa có mục mạch ngầm nào. Thêm một phục bút khi bạn cài một chi tiết định giải về sau.',
        button: 'Thêm mục'},
      {id: 'nothing',
        when: 'Còn lại.',
        text: 'Các mục đang ủ đúng luật. Không có việc gì cần làm.',
        calm: true}
    ],

    /* Ai biết gì */
    knowledge: [
      {id: 'empty',
        when: 'Chưa có sự thật nào (không tính thùng rác).',
        text: 'Chưa có sự thật nào được theo dõi. Ghi một sự thật khi có người giấu điều gì hay có người hiểu sai.',
        button: 'Thêm sự thật'},
      {id: 'nothing',
        when: 'Còn lại. {h} là số sự thật đang giấu (không phải "ai cũng biết", không phải "chỉ tác giả thấy"); {detail} ghép từ kn_hidden_count (chỉ khi có sự thật đang giấu), rồi kn_false_one hay kn_false_many (chỉ khi có người tin sai); không có gì thì để trống.',
        text: 'Không có việc gì cần làm. {detail}',
        calm: true}
    ],

    /* ---- Lượt 5a: Tủ sách, Sách mới, Bắt đầu, Cài đặt, Công cụ ----
       Màn Đăng nhập không có dòng Việc tiếp theo (không có thanh bên, chỉ một việc). */
    /* Tủ sách. "Việc chờ của một sách" xét theo thứ tự: lượt viết chờ duyệt dàn ý,
       lượt viết dừng vì lỗi hay bị gián đoạn, mục ở Chờ duyệt, rồi chương sắp viết. */
    shelf: [
      {id: 'load_error',
        when: 'Lần tải tủ sách gần nhất lỗi; màn đang hiện bản cũ. {time} là giờ của bản đang hiện.',
        text: 'Chưa tải được tủ sách mới nhất, đang hiện bản lúc {time}. Tải lại để thấy đúng việc chờ của từng sách.',
        button: 'Tải lại'},
      {id: 'trash_empty',
        when: 'Đang xem thùng rác của tủ sách và không có cuốn nào.',
        text: 'Thùng rác đang trống.',
        calm: true},
      {id: 'trash_view',
        when: 'Đang xem thùng rác của tủ sách.',
        text: 'Thùng rác có {k} cuốn. Sách trong thùng rác không hiện ở tủ sách; lấy lại thì mọi chương còn nguyên.',
        calm: true},
      {id: 'no_books',
        when: 'Tủ sách không có cuốn nào (không tính thùng rác).',
        text: 'Tủ sách chưa có cuốn nào. Chọn một trong hai cách dưới đây để bắt đầu cuốn đầu tiên.',
        calm: true},
      {id: 'setup_running',
        when: 'Cuốn sửa gần nhất của tủ sách đang thiết lập và AI đang chạy cho cuốn ấy. {wait} là việc AI đang làm.',
        text: '<b>{title}</b>: {wait}. Bạn làm việc khác cũng được, xong thì app báo ở đây.',
        calm: true},
      {id: 'setup_error',
        when: 'Cuốn sửa gần nhất của tủ sách đang thiết lập và lần gọi AI vừa rồi lỗi.',
        text: '<b>{title}</b>: {wait}. Những gì bạn đã viết vẫn còn nguyên.',
        button: 'Mở để thử lại'},
      {id: 'setup_waiting',
        when: 'Cuốn sửa gần nhất của tủ sách đang thiết lập và có kết quả của AI chờ tác giả. {wait} là câu ngắn về việc chờ.',
        text: '<b>{title}</b>: {wait}.',
        button: 'Làm tiếp'},
      {id: 'setup_recent',
        when: 'Cuốn sửa gần nhất của tủ sách là một cuốn đang thiết lập. {part} là tên phần đang làm.',
        text: '<b>{title}</b> đang thiết lập dở, ở phần {part}. Làm tiếp khi bạn sẵn sàng.',
        button: 'Làm tiếp'},
      {id: 'book_waiting',
        when: 'Có sách đang có việc chờ bạn. Chọn sách sửa gần nhất trong số đó. {wait} là câu ngắn về việc chờ, ví dụ "dàn ý chương 9 chờ bạn duyệt", "lượt viết chương 183 dừng vì lỗi"; {action} là chữ của nút, ví dụ "Duyệt dàn ý chương 9", "Xem chương 183".',
        text: 'Bạn đang viết dở <b>{title}</b>: {wait}.',
        button: '{action}'},
      {id: 'book_running',
        when: 'Sách sửa gần nhất đang có lượt viết chạy.',
        text: 'Lượt viết chương {n} của <b>{title}</b> đang chạy. Trong lúc chờ, bạn vẫn mở được sách khác.',
        button: 'Xem chương {n}', calm: true},
      {id: 'recent_book',
        when: 'Còn lại: chọn sách sửa gần nhất. {next} là chương sắp viết của sách đó.',
        text: 'Lần trước bạn sửa <b>{title}</b>. Viết tiếp chương {next} khi bạn sẵn sàng.',
        button: 'Viết chương {next}', calm: true}
    ],

    /* Thiết lập sách, phần Ý tưởng */
    book_setup: [
      {id: 'idea_empty',
        when: 'Đang ở phần Ý tưởng và ô ý tưởng còn trống.',
        text: 'Viết điều bạn đang nghĩ tới rồi bấm Tiếp. Chưa nghĩ ra gì thì để trống, AI sẽ đưa bốn cảnh để bạn chọn.',
        calm: true},
      {id: 'idea_written',
        when: 'Đang ở phần Ý tưởng và ô ý tưởng đã có chữ.',
        text: 'AI sẽ đọc ý của bạn, hỏi thêm vài câu, rồi đưa ra ba hướng truyện để bạn chọn.',
        calm: true},
      {id: 'idea_done',
        when: 'Đang xem lại phần Ý tưởng và AI đã đưa ba hướng theo đúng ý này.',
        text: 'AI đã đưa ba hướng theo ý này. Sửa phần đã viết thì AI hỏi lại theo ý mới, các hướng cũ vẫn còn.',
        calm: true},
      {id: 'ask_scenes',
        when: 'Tác giả để trống ô ý tưởng và AI đã đưa bốn cảnh.',
        text: 'Chọn một cảnh làm chỗ bắt đầu. Chưa ưng cảnh nào thì viết vài chữ về điều bạn thích hơn.',
        calm: true},
      {id: 'ask_clash',
        when: 'AI không hỏi thêm câu nào nhưng thấy chữ đã viết trái với bối cảnh đã chọn.',
        text: 'AI không cần hỏi thêm, chỉ có một chỗ chưa khớp. Đổi lại cho khớp, hoặc cứ xem ba hướng truyện.',
        calm: true},
      {id: 'ask',
        when: 'AI đã hỏi và còn chờ tác giả trả lời.',
        text: 'Trả lời để ba hướng truyện sát ý bạn hơn. Thấy đủ rồi thì xem hướng truyện luôn, không cần trả lời hết.',
        button: 'Đủ rồi, xem ba hướng truyện', calm: true},
      {id: 'wait_scenes',
        when: 'AI đang nghĩ bốn cảnh mở đầu.',
        text: 'AI đang nghĩ bốn cảnh mở đầu cho bạn chọn. Thường dưới một phút. Bạn về Tủ sách làm việc khác cũng được, bốn cảnh vẫn chờ ở đây.',
        calm: true},
      {id: 'wait_questions',
        when: 'AI đang đọc ý tưởng để hỏi thêm.',
        text: 'AI đang đọc ý của bạn để hỏi thêm vài câu. Thường dưới một phút. Bạn về Tủ sách làm việc khác cũng được, câu hỏi vẫn chờ ở đây.',
        calm: true},
      {id: 'wait_directions',
        when: 'AI đang nghĩ ba hướng truyện.',
        text: 'AI đang nghĩ ba hướng truyện. Phần này lâu nhất, thường mất một tới ba phút. Bạn về Tủ sách làm việc khác cũng được, ba hướng sẽ chờ ở đây.',
        calm: true},
      {id: 'error_questions',
        when: 'Lần gọi AI để hỏi thêm hay đưa bốn cảnh vừa lỗi.',
        text: 'AI chưa trả lời được lần này. Phần bạn viết vẫn còn nguyên, bấm để thử lại.',
        button: 'Thử lại'},
      {id: 'error_directions',
        when: 'Lần gọi AI để đưa ba hướng vừa lỗi.',
        text: 'AI chưa đưa được ba hướng truyện. Ý tưởng và câu trả lời của bạn vẫn còn nguyên, bấm để thử lại.',
        button: 'Thử lại'},
      {id: 'direction_pick',
        when: 'Đã có ba hướng truyện, chưa chọn hướng nào.',
        text: 'Đọc rồi chọn một hướng. Thích mỗi hướng một chút thì chọn hướng gần nhất, rồi ghi thêm điều muốn lấy từ hướng khác.',
        calm: true},
      {id: 'direction_chosen',
        when: 'Đã chọn một hướng truyện.',
        text: 'Bạn đã chọn hướng này. Muốn đổi thì chọn hướng khác, lúc nào cũng được.',
        calm: true},
      {id: 'wait_world',
        when: 'AI đang dựng thế giới theo hướng đã chọn.',
        text: 'AI đang dựng thế giới theo hướng bạn chọn. Thường khoảng một phút. Bạn về Tủ sách làm việc khác cũng được, gợi ý vẫn chờ ở đây.',
        calm: true},
      {id: 'wait_power',
        when: 'AI đang gợi ý lại riêng phần sức mạnh.',
        text: 'AI đang viết lại phần sức mạnh theo mức bạn chọn. Các mục khác giữ nguyên. Bạn về Tủ sách làm việc khác cũng được.',
        calm: true},
      {id: 'error_world',
        when: 'Lần gọi AI để dựng thế giới vừa lỗi.',
        text: 'AI chưa dựng được thế giới. Hướng truyện bạn chọn vẫn còn nguyên, bấm để thử lại.',
        button: 'Thử lại'},
      {id: 'error_power',
        when: 'Lần gọi AI để gợi ý lại riêng phần sức mạnh vừa lỗi.',
        text: 'AI chưa viết được phần sức mạnh. Các mục khác vẫn còn nguyên, bấm để thử lại.',
        button: 'Thử lại'},
      {id: 'world_none',
        when: 'Đang ở phần Thế giới mà chưa có gợi ý nào, vì tác giả đã bỏ qua phần này.',
        text: 'Phần này còn trống. Nhờ AI dựng thế giới, hoặc sang phần nhân vật luôn.',
        calm: true},
      {id: 'world_new',
        when: 'Có gợi ý thế giới, chưa nhận.',
        text: 'Đọc lướt một lượt. Mục nào không hợp thì bỏ dấu tích hoặc sửa, còn lại bấm nút ở dưới cùng màn hình một lần là nhận hết.',
        calm: true},
      {id: 'world_done',
        when: 'Đã nhận phần thế giới.',
        text: 'Các mục có dấu tích đã vào sách. Sửa ở đây hay ở mục Thế giới của sách đều được.',
        calm: true},
      {id: 'people_new',
        when: 'Có danh sách người từ hướng truyện, chưa nhận.',
        text: 'Đây là những người AI nghĩ ra cho hướng bạn chọn. Bỏ ai, sửa ai, thêm ai tùy bạn, rồi bấm nhận.',
        calm: true},
      {id: 'people_done',
        when: 'Đã nhận người vào sách.',
        text: 'Những người này đã vào sách. Xem lại cách họ gọi nhau và chọn một hồ sơ cho nhân vật chính, hoặc để sau làm ở mục Nhân vật.',
        calm: true},
      {id: 'writing',
        when: 'Đang ở phần Cách viết.',
        text: 'Mọi thứ đã chọn sẵn. Không muốn chỉnh gì thì bấm Tiếp luôn, sau này đổi ở Thiết lập của sách.',
        calm: true},
      {id: 'opening_new',
        when: 'Đang ở phần Kế hoạch mở đầu, AI chưa chia chặng.',
        text: 'Xem hai ô dưới đây đã đúng ý bạn chưa, rồi nhờ AI chia thành từng chặng vài chương.',
        button: 'Nhờ AI chia chặng'},
      {id: 'wait_plan',
        when: 'AI đang chia phần đầu truyện thành các chặng.',
        text: 'AI đang chia phần đầu thành các chặng. Thường chưa tới một phút.',
        calm: true},
      {id: 'error_plan',
        when: 'Lần gọi AI để chia chặng vừa lỗi.',
        text: 'AI chưa chia được các chặng. Bấm để thử lại.',
        button: 'Thử lại'},
      {id: 'opening_ready',
        when: 'Đã có các chặng của phần đầu truyện, chưa bắt đầu viết.',
        text: 'Đọc lướt các chặng, sửa chỗ chưa ưng, rồi bắt đầu viết.',
        calm: true}
    ],

    /* Sách mới */
    new_book: [
      {id: 'creating',
        when: 'Đã bấm Tạo sách, chưa có trả lời. Nút Tạo sách khóa kèm lý do nên dòng này không có nút.',
        text: 'Đang tạo sách. Bấm thêm cũng không tạo cuốn thứ hai.',
        calm: true},
      {id: 'create_error',
        when: 'Lần bấm Tạo sách gần nhất lỗi. Nút Tạo sách ở chân bước vẫn là nút chính nên dòng này không có nút.',
        text: 'Chưa tạo được sách. Những gì bạn nhập vẫn còn; bấm lại nút Tạo sách ở dưới cùng màn hình.'},
      {id: 'draft_found',
        when: 'Mở màn mà trình duyệt còn bản nháp tạo sách dở, và bạn chưa chọn làm tiếp hay bỏ. {step} là tên bước đang dở.',
        text: 'Bạn đang tạo dở "{title}", tới bước {step}. Làm tiếp bản nháp, hoặc bỏ nháp để bắt đầu lại.',
        button: 'Làm tiếp bản nháp'},
      {id: 'name_dup',
        when: 'Tên sách trùng tên một cuốn đang ở tủ sách (so không phân biệt hoa thường).',
        text: 'Tủ sách đã có "{title}". Vẫn tạo được; thêm một chữ vào tên để sau này dễ phân biệt.',
        calm: true},
      {id: 'review',
        when: 'Đang ở bước 4, Xem lại và tạo. Nút Tạo sách ở chân bước là nút chính.',
        text: 'Xem lại các mục rồi bấm Tạo sách. Mọi phần đều sửa lại được sau khi tạo.',
        calm: true},
      {id: 'steps',
        when: 'Còn lại (bước 1 đến 3).',
        text: 'Chỉ tên sách là bắt buộc. Các bước sau bỏ qua được; app dùng mặc định và bạn sửa lại sau.',
        calm: true}
    ],

    /* Bắt đầu */
    start: [
      {id: 'no_ai',
        when: 'Tủ sách chưa có cuốn nào và chưa nhà cung cấp AI nào có khóa API.',
        text: 'Kết nối AI để app lập dàn ý và viết chương. Muốn viết tay trước thì tạo sách luôn, kết nối sau.',
        button: 'Kết nối AI'},
      {id: 'ai_failed',
        when: 'Vừa lưu kết nối AI ở trang này nhưng thử chưa được, và tủ sách chưa có cuốn nào.',
        text: 'Đã lưu kết nối AI nhưng thử chưa được. Mở Cài đặt để sửa, hoặc tạo sách trước rồi sửa sau.',
        button: 'Mở Cài đặt'},
      {id: 'no_book',
        when: 'Đã kết nối AI, tủ sách chưa có cuốn nào.',
        text: 'Đã kết nối AI. Giờ tạo cuốn sách đầu tiên.',
        button: 'Tạo sách cùng AI'},
      {id: 'book_setup',
        when: 'Tủ sách chưa có cuốn nào đang viết, nhưng có cuốn đang thiết lập dở. {part} là tên phần đang làm.',
        text: 'Bạn đang thiết lập dở <b>{title}</b>, ở phần {part}.',
        button: 'Làm tiếp'},
      {id: 'has_book',
        when: 'Còn lại: vừa tạo sách đầu tiên (trang này chỉ hiện tới lúc đó).',
        text: 'Sách "{title}" đã tạo. Trang Sẵn sàng của sách chỉ từng việc còn thiếu trước chương 1.',
        button: 'Xem việc trước chương 1'}
    ],

    /* Cài đặt */
    settings: [
      {id: 'no_provider',
        when: 'Chưa có nhà cung cấp AI nào.',
        text: 'Chưa kết nối AI. Thêm một nhà cung cấp và dán khóa API để dùng các bước có AI.',
        button: 'Kết nối AI'},
      {id: 'testing',
        when: 'Đang thử kết nối. Nút Thôi nằm ngay ở dòng đang thử nên dòng này không có nút.',
        text: 'Đang thử kết nối với {name}. Kết quả hiện ngay dưới các ô của nhà cung cấp.',
        calm: true},
      {id: 'key_rejected',
        when: 'Lần thử kết nối gần nhất bị nhà cung cấp từ chối khóa API. Ô khóa đang mở nên dòng này không có nút.',
        text: 'Khóa API của {name} bị từ chối. Dán lại khóa rồi thử kết nối.'},
      {id: 'test_failed',
        when: 'Lần thử kết nối gần nhất lỗi vì lý do khác (mạng, địa chỉ, model). {name} là nhà cung cấp.',
        text: 'Chưa kết nối được tới {name}. Đọc lý do trong khung báo, sửa ô liên quan rồi thử lại.',
        button: 'Thử kết nối'},
      {id: 'test_all_failed',
        when: 'Lần thử mọi model gần nhất có model không kết nối được. {model} là model đầu tiên lỗi.',
        text: '{model} không kết nối được. Xem lý do trong bảng thử, rồi sửa model đó hoặc đổi model của các vai đang dùng nó.',
        button: 'Thử lại mọi model'},
      {id: 'nothing',
        when: 'Còn lại.',
        text: 'Kết nối AI đang chạy tốt. Không có việc gì cần làm ở đây.',
        button: 'Thử mọi model đang dùng', calm: true}
    ],

    /* Công cụ */
    tools: [
      {id: 'backing_up',
        when: 'Đang sao lưu. Nút Sao lưu ngay khóa kèm lý do (câu body của cc_backing_up).',
        text: 'Đang tạo bản sao lưu. Xong thì bản mới hiện ở đầu danh sách bên dưới.',
        calm: true},
      {id: 'no_backup',
        when: 'Chưa có bản sao lưu nào.',
        text: 'Chưa có bản sao lưu nào. Sao lưu một bản để giữ sách khi máy hỏng hay khi lỡ tay xóa.',
        button: 'Sao lưu ngay'},
      {id: 'backup_old',
        when: 'Bản sao lưu gần nhất cũ hơn 7 ngày (ngưỡng tạm, chỉnh được sau). {d} là số ngày.',
        text: 'Bản sao lưu gần nhất đã {d} ngày. Sao lưu một bản mới cho chắc.',
        button: 'Sao lưu ngay'},
      {id: 'nothing',
        when: 'Còn lại. {when} là lúc của bản gần nhất, ví dụ "tối nay lúc 21:05", "hôm qua lúc 20:15".',
        text: 'Bản sao lưu gần nhất là {when}. Nên sao lưu trước việc lớn như khôi phục hay xóa hẳn sách.',
        button: 'Sao lưu ngay', calm: true}
    ],

    /* ---- Lượt 5b: Thiết lập ----
       Các trang có ô sửa (Cách viết, Vai AI, Bộ luật máy) xét trước hai điều:
       hai nơi cùng sửa, rồi còn thay đổi chưa lưu. */
    /* Sẵn sàng. {next} là chương sắp viết. */
    ready: [
      {id: 'no_ai',
        when: 'Chưa có nhà cung cấp AI nào (lệnh tạo lượt viết sẽ báo lỗi 409).',
        text: 'Chưa kết nối AI nên lượt viết chương {next} chưa chạy được. Bạn vẫn sửa chữ tay được.',
        button: 'Kết nối AI'},
      {id: 'run_error',
        when: 'Lượt viết của sách đang dừng vì lỗi. {n} là chương, {step} là bước dừng.',
        text: 'Lượt viết chương {n} dừng ở bước {step}. Chạy tiếp thì bước này làm lại từ đầu, các bước đã xong được giữ.',
        button: 'Chạy tiếp'},
      {id: 'outline_waiting',
        when: 'Lượt viết của sách đang chờ duyệt dàn ý.',
        text: 'Sách đủ điều kiện để viết chương {next}. Việc đang chờ bạn: duyệt dàn ý chương {next}.',
        button: 'Duyệt dàn ý chương {next}'},
      {id: 'running',
        when: 'Lượt viết của sách đang chạy. {n} là chương, {step} là bước.',
        text: 'AI đang làm bước {step} của chương {n}. Trang này xét lại khi bạn mở lại.',
        calm: true},
      {id: 'resave',
        when: 'Chương có chữ mới nhất đã sửa sau lần ghi biên niên gần nhất (app sẽ hỏi lại khi bắt đầu viết chương sau).',
        text: 'Chương {n} đã sửa sau lần ghi biên niên. Lưu lại biên niên trước khi viết chương {next}.',
        button: 'Mở chương {n}'},
      {id: 'soon',
        when: 'Có dòng "Nên làm sớm". {first} là câu tóm của dòng đầu tiên theo thứ tự trên trang, {button} là nút của dòng ấy.',
        text: 'Sách đủ điều kiện để viết chương {next}. Nên làm trước: {first}',
        button: '{button}'},
      {id: 'nothing',
        when: 'Còn lại.',
        text: 'Sách đủ điều kiện để viết chương {next}.',
        button: 'Viết chương {next}'}
    ],

    /* Cách viết. {scope} là "Thiết lập của sách" hay "Thiết lập chung". */
    style: [
      {id: 'conflict',
        when: 'Lần lưu vừa rồi bị từ chối vì Thiết lập này vừa được lưu ở nơi khác. Bảng chọn từng ô có nút riêng nên dòng này không có nút (8b.2).',
        text: 'Hai nơi cùng sửa {scope}. Chọn giữ bên nào ở bảng dưới rồi lưu.'},
      {id: 'dirty',
        when: 'Có ô đã sửa mà chưa lưu. {k} là số ô. Nút Lưu ở thanh dưới đáy trang nên dòng này không có nút.',
        text: 'Bạn có {k} thay đổi chưa lưu. Lưu ở thanh dưới đáy trang.'},
      {id: 'global',
        when: 'Đang xem Thiết lập chung. {b} là số sách có ít nhất một ô đặt riêng ở trang này.',
        text: 'Sách nào không đặt riêng thì dùng các giá trị ở đây. {b} sách đang đặt riêng vài ô.',
        calm: true},
      {id: 'nothing',
        when: 'Còn lại.',
        text: 'Cách viết đã đặt. Không có việc gì cần làm ở trang này.',
        calm: true}
    ],

    /* Vai AI */
    roles: [
      {id: 'conflict',
        when: 'Như luật conflict của Cách viết.',
        text: 'Hai nơi cùng sửa {scope}. Chọn giữ bên nào ở bảng dưới rồi lưu.'},
      {id: 'dirty',
        when: 'Như luật dirty của Cách viết.',
        text: 'Bạn có {k} thay đổi chưa lưu. Lưu ở thanh dưới đáy trang.'},
      {id: 'model_gone',
        when: 'Có vai chọn model không còn trong Cài đặt. {role} là vai đầu tiên theo thứ tự trên trang, {model} là model ấy.',
        text: 'Vai {role} chọn model {model}, nhưng model này không còn trong Cài đặt. Chọn model khác để bước đó không lỗi.',
        button: 'Mở vai {role}'},
      {id: 'test_failed',
        when: 'Lần thử mọi model gần nhất trên trang này có model không kết nối được. {model} là model đầu tiên lỗi.',
        text: '{model} không kết nối được. Xem lý do trong bảng thử, rồi sửa ở Cài đặt hoặc chọn model khác cho các vai dùng nó.',
        button: 'Mở Cài đặt'},
      {id: 'global',
        when: 'Đang xem Thiết lập chung.',
        text: 'Mỗi bước của lượt viết do một vai AI làm. Đặt ở đây thì mọi sách dùng, trừ sách đặt riêng.',
        button: 'Thử mọi model', calm: true},
      {id: 'own_roles',
        when: 'Sách này có vai đặt model riêng. {k} là số vai, {roles} là tên các vai ấy.',
        text: 'Sách này đặt riêng {k} vai: {roles}.',
        button: 'Thử mọi model', calm: true},
      {id: 'nothing',
        when: 'Còn lại.',
        text: 'Các vai của sách này theo Thiết lập chung.',
        button: 'Thử mọi model', calm: true}
    ],

    /* Bộ luật máy */
    rules: [
      {id: 'conflict',
        when: 'Như luật conflict của Cách viết.',
        text: 'Hai nơi cùng sửa {scope}. Chọn giữ bên nào ở bảng dưới rồi lưu.'},
      {id: 'dirty',
        when: 'Như luật dirty của Cách viết.',
        text: 'Bạn có {k} thay đổi chưa lưu. Lưu ở thanh dưới đáy trang.'},
      {id: 'global',
        when: 'Đang xem Thiết lập chung.',
        text: 'Bộ luật máy kiểm tra mọi chương sau mỗi lần lưu. Tắt một luật ở đây thì mọi sách không đặt riêng đều tắt luật đó.',
        calm: true},
      {id: 'nothing',
        when: 'Còn lại.',
        text: 'Bộ luật máy kiểm tra chương sau mỗi lần lưu, bằng mã, không gọi AI. Ô trên cùng là của riêng truyện này.',
        calm: true}
    ],

    /* Danh sách tránh (chỉ có ở Thiết lập của sách). {k} là số cặp. */
    avoid: [
      {id: 'full',
        when: 'Đã đủ 12 cặp.',
        text: 'Danh sách đã đủ 12 cặp. Muốn thêm cặp mới thì bỏ một cặp ít cần hơn.',
        calm: true},
      {id: 'empty',
        when: 'Chưa có cặp nào.',
        text: 'Chưa có cặp nào. Cách nhanh nhất: trong trình sửa chương, bôi chữ AI hay lặp rồi bấm "Thêm vào danh sách tránh".',
        calm: true},
      {id: 'nothing',
        when: 'Còn lại.',
        text: 'Sách có {k} cặp tránh. Vai Sửa văn đọc danh sách này mỗi lần sửa văn một chương.',
        calm: true}
    ]
  }
};


/* ==========================================================================
   Tiện ích nội bộ đọc bảng chữ UI_TEXT, chọn dòng "Việc tiếp theo",
   chuyển mã lỗi sang lời người đọc và quét chữ hiển thị (GD8b-NV01).
   Mọi hàm nội bộ đều bắt đầu bằng dấu gạch dưới.
   ========================================================================== */

const _UI_AI_ERROR_KINDS = Object.freeze([
  "gateway_cut",
  "first_token_timeout",
  "stream_gap_timeout",
  "network_error",
  "rate_limited",
  "server_error",
  "auth_error",
  "request_error",
  "stopped",
  "empty_response",
  "truncated_output",
  "invalid_json",
  "gate_failed",
]);

const _UI_ROLE_LABELS_VI = Object.freeze({
  outline: "Lập dàn ý",
  brief: "Chuẩn bị cảnh",
  draft: "Viết chương",
  refine: "Sửa văn",
  summarize: "Biên niên",
  update_state: "Cập nhật sổ truyện",
  card_suggest: "Thiết kế nhân vật",
  plan_unit: "Chia chặng",
  consolidate: "Gộp hồi",
  story_questions: "Hỏi ý tác giả",
  story_directions: "Đưa hướng truyện",
  setting_suggest: "Gợi ý bối cảnh",
});

/**
 * Thay biến {key} trong mẫu câu bằng văn bản thuần an toàn.
 * Giữ nguyên số 0; không để lộ {key} chưa điền trên giao diện.
 */
function _uiFormatText(template, params) {
  if (template === null || template === undefined) return "";
  const safeParams = params && typeof params === "object" ? params : {};
  const raw = String(template);
  let out = raw.replace(/\{([a-zA-Z0-9_]+)\}/g, (_match, key) => {
    if (
      Object.prototype.hasOwnProperty.call(safeParams, key) &&
      safeParams[key] !== undefined &&
      safeParams[key] !== null
    ) {
      return String(safeParams[key]);
    }
    return "";
  });
  out = out.replace(/quá\s+giây/g, "quá thời gian chờ");
  out = out.replace(/[ \t]{2,}/g, " ").replace(/\s+([.,;:!?])/g, "$1").trim();
  return out;
}

/* Phần số ở đầu tên arc, tên hồi. Phải khớp với _UNIT_PREFIX_RES ở app/world/plot_unit.py, luật ghi ở đó. */
const _UI_UNIT_PREFIX = Object.fromEntries(
  [["arc", "arc"], ["act", "hồi"]].map(([level, word]) => [
    level,
    new RegExp(
      `^${word}` +
        String.raw`(?:\s*[0-9]+(?![0-9]|[.,/–-][0-9]|\p{L})` +
        String.raw`|\s+(?:x{1,3}(?:ix|iv|v?i{0,3})|ix|iv|vi{0,3}|i{1,3}|một|hai|ba|bốn|năm|sáu|bảy|tám|chín|mười)` +
        String.raw`(?=\s*$|\s*[:·|)]|\s+[-–—]|[-–—]+(?:\s|$)|\.(?:\s|$)))` +
        String.raw`\s*(?:[:·|,)]|[-–—]+|\.(?!\.))?\s*`,
      "iu"
    ),
  ])
);

/** Tên arc, tên hồi đã bỏ phần số ở đầu: "Hồi 1: Bến cũ" thành "Bến cũ". Chỉ để hiện, không để lưu. */
function _uiUnitName(level, title) {
  return String(title || "").normalize("NFC").trim().replace(_UI_UNIT_PREFIX[level], "");
}

/** Tên hiện trên màn: "Hồi 2" hoặc "Hồi 2 · Bến cũ". number là thứ tự trong cả sách. */
function _uiUnitTitle(level, number, title) {
  const name = _uiUnitName(level, title);
  const label = `${level === "arc" ? "Arc" : "Hồi"} ${number}`;
  return name ? `${label} · ${name}` : label;
}

/**
 * Che khóa API, mật khẩu, token trong chuỗi lỗi kỹ thuật trước khi đưa vào khối gập.
 */
function _uiMaskTechnicalSecrets(rawText) {
  if (rawText === null || rawText === undefined) return "";
  let s = String(rawText);
  s = s.replace(/\b(sk-[A-Za-z0-9_\-]{6,})\b/g, "***");
  s = s.replace(/\b(AIza[A-Za-z0-9_\-]{10,})\b/g, "***");
  s = s.replace(/(Bearer\s+)[A-Za-z0-9._\-]{6,}/gi, "$1***");
  s = s.replace(
    /((?:api[_-]?key|password|token|secret|authorization)\s*[:=]\s*["']?)([^"'\s,;}{]{3,})/gi,
    "$1***"
  );
  return s;
}

/**
 * Đọc lời nút "i" theo khóa từ UI_TEXT.info.
 */
function _uiGetInfo(key) {
  if (!key || !UI_TEXT || !UI_TEXT.info) return null;
  const entry = UI_TEXT.info[key];
  if (!Array.isArray(entry) || entry.length < 2) return null;
  return { key, title: String(entry[0]), body: String(entry[1]) };
}

/**
 * Đọc một câu trong UI_TEXT.messages theo khóa và thay biến an toàn.
 */
function _uiGetMessage(key, params) {
  if (!key || !UI_TEXT || !UI_TEXT.messages) return null;
  const entry = UI_TEXT.messages[key];
  if (!entry || typeof entry !== "object") return null;
  let effectiveParams = params;
  if (
    key === "pf_year_tpl_invalid" &&
    (!params || !Object.prototype.hasOwnProperty.call(params, "n"))
  ) {
    effectiveParams = Object.assign({ n: "{n}" }, params || {});
  }
  const title = entry.title ? _uiFormatText(entry.title, effectiveParams) : "";
  const body = entry.body ? _uiFormatText(entry.body, effectiveParams) : "";
  const button = entry.button ? _uiFormatText(entry.button, effectiveParams) : null;
  return { key, title, body, button };
}

/**
 * Chọn đúng một luật trong UI_TEXT.next[screenKey] theo thứ tự ưu tiên.
 * Chỉ xét theo id trạng thái, tuyệt đối không thực thi chuỗi when như mã.
 * Tôn trọng calm và không tự bịa nút khi luật không khai báo button.
 */
function _uiSelectNext(screenKey, state, params) {
  if (!screenKey || !UI_TEXT || !UI_TEXT.next) return null;
  const rules = UI_TEXT.next[screenKey];
  if (!Array.isArray(rules) || rules.length === 0) return null;

  const baseParams = params && typeof params === "object" ? params : {};
  const isFn = typeof state === "function";
  const isArr = Array.isArray(state);
  const isSet = typeof Set !== "undefined" && state instanceof Set;
  const isObj = Boolean(state && typeof state === "object" && !isArr && !isSet);

  const matchRule = (ruleId) => {
    if (isFn) {
      const res = state(ruleId);
      if (!res) return { matched: false, extra: null };
      return {
        matched: true,
        extra: typeof res === "object" ? res : null,
      };
    }
    if (isArr) {
      return { matched: state.includes(ruleId), extra: null };
    }
    if (isSet) {
      return { matched: state.has(ruleId), extra: null };
    }
    if (isObj) {
      if (!Object.prototype.hasOwnProperty.call(state, ruleId)) {
        return { matched: false, extra: null };
      }
      const val = state[ruleId];
      if (!val) return { matched: false, extra: null };
      return {
        matched: true,
        extra: typeof val === "object" ? val : null,
      };
    }
    return { matched: false, extra: null };
  };

  let chosen = null;
  let chosenExtra = null;
  for (const rule of rules) {
    const res = matchRule(rule.id);
    if (res.matched) {
      chosen = rule;
      chosenExtra = res.extra;
      break;
    }
  }

  if (!chosen) {
    const last = rules[rules.length - 1];
    const explicitlyDisabled =
      isObj &&
      Object.prototype.hasOwnProperty.call(state, last.id) &&
      state[last.id] === false;
    if (last && last.id === "nothing" && !explicitlyDisabled) {
      chosen = last;
    }
  }

  if (!chosen) return null;

  const mergedParams = chosenExtra
    ? Object.assign({}, baseParams, chosenExtra)
    : baseParams;
  const text = _uiFormatText(chosen.text || "", mergedParams);
  const button =
    typeof chosen.button === "string" && chosen.button.length > 0
      ? _uiFormatText(chosen.button, mergedParams)
      : null;

  return {
    id: chosen.id,
    text,
    button,
    calm: Boolean(chosen.calm),
  };
}

/**
 * Giải mã lỗi từ API hoặc ngoại lệ JS sang câu người đọc theo UI_TEXT.messages.
 * Lỗi gốc chỉ đặt trong trường technical (đã che bí mật) để đưa vào Chi tiết kỹ thuật gập.
 */
function _uiResolveApiError(errOrPayload, context) {
  const ctx = context && typeof context === "object" ? context : {};
  const payload =
    errOrPayload && errOrPayload.data && typeof errOrPayload.data === "object"
      ? errOrPayload.data
      : errOrPayload && typeof errOrPayload === "object"
        ? errOrPayload
        : {};
  const status =
    typeof errOrPayload?.status === "number"
      ? errOrPayload.status
      : typeof payload.status === "number"
        ? payload.status
        : 0;
  const isNetworkError = Boolean(
    errOrPayload?.isNetworkError || ctx.isNetworkError
  );
  const isSessionExpired = Boolean(
    errOrPayload?.isSessionExpired || ctx.isSessionExpired
  );
  const rawDetailVal =
    payload.detail !== undefined
      ? payload.detail
      : errOrPayload?.detail !== undefined
        ? errOrPayload.detail
        : errOrPayload?.message;
  const rawDetailText =
    typeof rawDetailVal === "string"
      ? rawDetailVal
      : rawDetailVal !== undefined && rawDetailVal !== null
        ? JSON.stringify(rawDetailVal)
        : "";
  const technical = _uiMaskTechnicalSecrets(
    [
      ctx.method && ctx.path ? `${ctx.method} ${ctx.path}` : "",
      status ? `HTTP ${status}` : "",
      rawDetailText,
    ]
      .filter(Boolean)
      .join(" · ")
  );

  const mergedParams = Object.assign(
    {},
    payload.params && typeof payload.params === "object" ? payload.params : {},
    ctx.params && typeof ctx.params === "object" ? ctx.params : {}
  );
  if (payload.previous_chapter_number !== undefined && mergedParams.p === undefined) {
    mergedParams.p = payload.previous_chapter_number;
  }
  if (payload.chapter_number !== undefined && mergedParams.n === undefined) {
    mergedParams.n = payload.chapter_number;
  }

  let code =
    typeof payload.code === "string" && payload.code
      ? payload.code
      : typeof errOrPayload?.code === "string" && errOrPayload.code
        ? errOrPayload.code
        : typeof ctx.fallbackCode === "string" && ctx.fallbackCode
          ? ctx.fallbackCode
          : null;
  const errorKind =
    typeof payload.error_kind === "string" && payload.error_kind
      ? payload.error_kind
      : typeof errOrPayload?.error_kind === "string" && errOrPayload.error_kind
        ? errOrPayload.error_kind
        : null;

  if (isNetworkError) {
    const msg = _uiGetMessage("er_server_unreachable");
    return {
      code: "er_server_unreachable",
      title: msg.title,
      body: msg.body,
      button: msg.button,
      action: "retry",
      technical,
      isNetworkError: true,
      isSessionExpired: false,
    };
  }

  if (isSessionExpired || code === "er_session_expired") {
    const msg = _uiGetMessage("er_session_expired");
    return {
      code: "er_session_expired",
      title: msg.title,
      body: msg.body,
      button: msg.button,
      action: "login",
      technical,
      isNetworkError: false,
      isSessionExpired: true,
    };
  }

  if (code === "PREVIOUS_CHAPTER_NEEDS_RESAVE") {
    const msg = _uiGetMessage("run_prev_resave", mergedParams);
    return {
      code: "PREVIOUS_CHAPTER_NEEDS_RESAVE",
      messageKey: "run_prev_resave",
      title: msg.title,
      body: msg.body,
      button: msg.button,
      action: "resave_previous",
      technical,
      isNetworkError: false,
      isSessionExpired: false,
    };
  }

  const _fillTimeoutSeconds = (kind, rawText, baseParams) => {
    const out = Object.assign({}, baseParams || {});
    if (out.s === undefined || out.s === null || out.s === "") {
      if (kind === "first_token_timeout" || kind === "stream_gap_timeout") {
        const m = String(rawText || "").match(/(\d+(?:[.,]\d+)?)\s*(?:giây|s\b)/i);
        out.s = m ? m[1] : kind === "first_token_timeout" ? "120" : "60";
      }
    }
    return out;
  };

  if (
    code === "er_ai_action" ||
    (status === 502 &&
      errorKind &&
      code !== "cd_test_fail" &&
      code !== "ch_chron_update_failed")
  ) {
    const taskLabel =
      mergedParams.task || ctx.task || payload.task || "Thao tác AI";
    if (errorKind === "auth_error") {
      const authMsg = _uiGetMessage("ai_err_auth_error");
      return {
        code: "ai_err_auth_error",
        errorKind: "auth_error",
        title: authMsg.title,
        body: authMsg.body,
        button: authMsg.button,
        action: "open_settings",
        actionHref: "#/settings",
        technical,
        isNetworkError: false,
        isSessionExpired: false,
      };
    }
    const aiKey =
      errorKind && _UI_AI_ERROR_KINDS.includes(errorKind)
        ? `ai_err_${errorKind}`
        : null;
    const aiParams = _fillTimeoutSeconds(errorKind, rawDetailVal, mergedParams);
    const reasonEntry = aiKey ? _uiGetMessage(aiKey, aiParams) : null;
    const reason =
      (reasonEntry && reasonEntry.title) ||
      mergedParams.reason ||
      "nhà cung cấp AI gặp lỗi.";
    const actMsg = _uiGetMessage("er_ai_action", {
      task: taskLabel,
      reason,
    });
    return {
      code: "er_ai_action",
      errorKind: errorKind || null,
      title: actMsg.title,
      body: actMsg.body,
      button: actMsg.button,
      action: null,
      technical,
      isNetworkError: false,
      isSessionExpired: false,
    };
  }

  if (code === "cd_test_fail") {
    const aiKey =
      errorKind && _UI_AI_ERROR_KINDS.includes(errorKind)
        ? `ai_err_${errorKind}`
        : null;
    const aiParams = _fillTimeoutSeconds(errorKind, rawDetailVal, mergedParams);
    const reasonEntry = aiKey ? _uiGetMessage(aiKey, aiParams) : null;
    const reason =
      (reasonEntry && reasonEntry.title) ||
      mergedParams.reason ||
      "";
    const providerName = mergedParams.name || ctx.name || "nhà cung cấp AI";
    const testMsg = _uiGetMessage("cd_test_fail", { name: providerName });
    return {
      code: "cd_test_fail",
      errorKind: errorKind || null,
      title: testMsg.title,
      body: reason ? `${reason} ${testMsg.body}`.trim() : testMsg.body,
      button: testMsg.button,
      action: errorKind === "auth_error" ? "open_settings" : "retry",
      actionHref: errorKind === "auth_error" ? "#/settings" : null,
      technical,
      isNetworkError: false,
      isSessionExpired: false,
    };
  }

  if (code && code.startsWith("er_not_found")) {
    let thingKey =
      mergedParams.thing_key ||
      payload.thing_key ||
      (code.includes(":") ? code.split(":")[1] : null);
    if (thingKey && UI_TEXT.messages[thingKey]) {
      mergedParams.thing = UI_TEXT.messages[thingKey].title;
    } else if (!mergedParams.thing) {
      mergedParams.thing = "mục này";
    }
    const nfMsg = _uiGetMessage("er_not_found", mergedParams);
    return {
      code: "er_not_found",
      thingKey: thingKey || null,
      title: nfMsg.title,
      body: nfMsg.body,
      button: nfMsg.button,
      action: "reload",
      technical,
      isNetworkError: false,
      isSessionExpired: false,
    };
  }

  if (code && UI_TEXT.messages[code]) {
    const msg = _uiGetMessage(code, mergedParams);
    let action = null;
    if (
      code === "er_ai_not_set" ||
      code === "er_model_none" ||
      code === "er_model_bad_config" ||
      code === "ai_err_auth_error"
    ) {
      action = "open_settings";
    } else if (
      code === "er_model_missing" ||
      code === "er_ctx_window" ||
      code === "er_input_over_budget"
    ) {
      action = "open_presets";
    }
    return {
      code,
      errorKind: errorKind || null,
      title: msg.title,
      body: msg.body,
      button: msg.button,
      action,
      technical,
      isNetworkError: false,
      isSessionExpired: false,
    };
  }

  // Fallback theo 5.3.5:
  // 422 (detail là danh sách), 500, thiếu detail hoặc JSON hỏng -> er_unknown
  // 400 chưa có mã nhưng có detail dạng chuỗi -> er_internal_request
  if (
    status === 400 &&
    typeof rawDetailVal === "string" &&
    rawDetailVal.trim().length > 0
  ) {
    const irMsg = _uiGetMessage("er_internal_request");
    return {
      code: "er_internal_request",
      title: irMsg.title,
      body: irMsg.body,
      button: irMsg.button,
      action: null,
      technical,
      isNetworkError: false,
      isSessionExpired: false,
    };
  }

  const unkMsg = _uiGetMessage("er_unknown");
  return {
    code: "er_unknown",
    title: unkMsg.title,
    body: unkMsg.body,
    button: unkMsg.button,
    action: null,
    technical,
    isNetworkError: false,
    isSessionExpired: false,
  };
}

/**
 * Chuyển lỗi của một lượt viết (writing_run) sang lời người đọc từ UI_TEXT.
 * Không bao giờ đưa thẳng currentRun.error lên câu chính.
 */
function _uiResolveWritingRunError(run) {
  if (!run || typeof run !== "object") {
    const unk = _uiGetMessage("er_unknown");
    return {
      code: "er_unknown",
      isStopped: false,
      title: unk.title,
      body: unk.body,
      button: unk.button,
      action: null,
      technical: "",
    };
  }

  const rawError = typeof run.error === "string" ? run.error : "";
  const errorKind =
    typeof run.error_kind === "string" && run.error_kind ? run.error_kind : null;
  const errorCode =
    typeof run.error_code === "string" && run.error_code ? run.error_code : null;
  const failedStatus = run.failed_status || "";
  const stepLabel = _UI_ROLE_LABELS_VI[
    {
      outlining: "outline",
      briefing: "brief",
      drafting: "draft",
      refining: "refine",
      summarizing: "summarize",
      updating_state: "update_state",
    }[failedStatus] || ""
  ] || "";
  const technical = _uiMaskTechnicalSecrets(
    [
      stepLabel ? `Bước: ${stepLabel}` : "",
      errorKind ? `Loại: ${errorKind}` : "",
      rawError,
    ]
      .filter(Boolean)
      .join("\n")
  );

  const isStopped =
    errorKind === "stopped" ||
    errorCode === "ai_err_stopped" ||
    rawError === "Đã dừng theo yêu cầu.";
  if (isStopped) {
    const stoppedMsg = _uiGetMessage("ai_err_stopped");
    return {
      code: "ai_err_stopped",
      errorKind: "stopped",
      isStopped: true,
      title: stoppedMsg.title,
      body: stoppedMsg.body,
      button: stoppedMsg.button,
      action: null,
      technical,
    };
  }

  if (errorCode && UI_TEXT.messages[errorCode]) {
    const params = Object.assign(
      { n: run.chapter_number, step: stepLabel },
      run.error_params && typeof run.error_params === "object"
        ? run.error_params
        : {}
    );
    const codedMsg = _uiGetMessage(errorCode, params);
    const isAuthAct = errorCode === "er_ai_not_set" || errorCode === "ai_err_auth_error";
    return {
      code: errorCode,
      errorKind,
      isStopped: false,
      title: codedMsg.title,
      body: codedMsg.body,
      button: codedMsg.button,
      action: isAuthAct ? "open_settings" : null,
      actionHref: isAuthAct ? "#/settings" : null,
      technical,
    };
  }

  if (errorKind && _UI_AI_ERROR_KINDS.includes(errorKind)) {
    const aiKey = `ai_err_${errorKind}`;
    const aiParams = Object.assign(
      {},
      run.error_params && typeof run.error_params === "object"
        ? run.error_params
        : {}
    );
    if (
      (errorKind === "first_token_timeout" || errorKind === "stream_gap_timeout") &&
      (aiParams.s === undefined || aiParams.s === null || aiParams.s === "")
    ) {
      const m = String(rawError || "").match(/(\d+(?:[.,]\d+)?)\s*(?:giây|s\b)/i);
      aiParams.s = m ? m[1] : errorKind === "first_token_timeout" ? "120" : "60";
    }
    const aiMsg = _uiGetMessage(aiKey, aiParams);
    return {
      code: aiKey,
      errorKind,
      isStopped: false,
      title: aiMsg.title,
      body: aiMsg.body,
      button: aiMsg.button,
      action: errorKind === "auth_error" ? "open_settings" : null,
      actionHref: errorKind === "auth_error" ? "#/settings" : null,
      technical,
    };
  }

  const unk = _uiGetMessage("er_unknown");
  return {
    code: "er_unknown",
    errorKind: null,
    isStopped: false,
    title: unk.title,
    body: unk.body,
    button: unk.button,
    action: null,
    technical,
  };
}

/* ==========================================================================
   Lệnh quét chữ hiển thị và kiểm định thành phần dùng lại cuối giai đoạn (5.2)
   ========================================================================== */

const _UI_SCAN_PATTERNS = [
  {
    rule: "unfilled_placeholder",
    regex: /\{[a-zA-Z_][a-zA-Z0-9_]*\}/g,
    allowIf: (match, text) =>
      match === "{n}" && /mẫu chữ năm|có đúng một\s+["']?\{n\}["']?|Thiên Bảo/i.test(text),
  },
  {
    rule: "entity_code",
    regex: /\b[CEDF]-\d+\b/g,
  },
  {
    rule: "rule_code",
    regex: /\b(?:CONV|SAO|DICH|NHIP|NGKE|HONG|ADDR|REFINE|K1[0-4]|RF[1-6]|RP[1-7])[-_]?\d+\b/g,
  },
  {
    rule: "internal_field",
    regex: /\b(?:core_json|plot_unit_id|chapter_version_id|story_day_start|story_day_end|error_kind|max_output_tokens|context_window_tokens|needs_resave|failed_status|author_only|writing_run|writing_step|address_term|lore_entry|plot_thread|story_fact|story_event|state_row|character_pair|character_id|book_id|chapter_id|dialogue_speaker|save_checkpoint|quality_debt|last_seen_chapter_number|bond_role|world_knowhow|narrative_pov|pov_character_id)\b/g,
  },
  {
    rule: "english_role",
    regex: /\b(?:outline|brief|draft|refine|summarize|update_state|card_suggest|plan_unit|consolidate|story_questions|story_directions|setting_suggest|ai_draft|ai_refine|ai_patch)\b/g,
  },
  {
    rule: "design_note",
    regex: /(?:Ghi chú thiết kế|Trang mẫu\b|sẽ vẽ ở bước|bước T[123]\b|\bD\d{3}\b|\bQ\d{3}\b|ghi chú \d+\b|\b8b\.\d\b)/gi,
  },
  {
    rule: "sample_story",
    regex: /(?:Bến đò mùa lũ|bến Vạn|bãi Tân Lập|Chuyện phố Hiến|Thành đò|bác Khiêm|bà Lụa)/g,
  },
];

function _uiScanTextString(text, location, options) {
  const opts = options && typeof options === "object" ? options : {};
  const checkSampleStory = opts.checkSampleStory !== false;
  const issues = [];
  if (!text || typeof text !== "string") return issues;
  const trimmed = text.trim();
  if (!trimmed) return issues;

  for (const pat of _UI_SCAN_PATTERNS) {
    if (pat.rule === "sample_story" && !checkSampleStory) continue;
    pat.regex.lastIndex = 0;
    let m;
    while ((m = pat.regex.exec(trimmed)) !== null) {
      if (pat.allowIf && pat.allowIf(m[0], trimmed)) continue;
      issues.push({
        rule: pat.rule,
        match: m[0],
        location: location || "text",
        snippet: trimmed.length > 120 ? `${trimmed.slice(0, 120)}…` : trimmed,
      });
    }
  }
  return issues;
}

function _uiIsIgnoredScanElement(el) {
  if (!el || el.nodeType !== 1) return false;
  const tag = (el.tagName || "").toUpperCase();
  if (tag === "SCRIPT" || tag === "STYLE" || tag === "SVG" || tag === "NOSCRIPT") {
    return true;
  }
  if (el.hasAttribute && (el.hasAttribute("data-author-content") || el.hasAttribute("data-tech-detail"))) {
    return true;
  }
  if (el.classList && (el.classList.contains("ch-body") || el.classList.contains("ch-title"))) {
    return true;
  }
  if (tag === "PRE" && el.closest && el.closest("details.tech")) {
    return true;
  }
  return false;
}

/**
 * Quét toàn bộ chữ hiển thị trên một cây DOM hoặc chuỗi văn bản.
 * Kiểm cả nhãn, lời nổi, trạng thái, chữ mờ, tên truy cập và hộp mở động.
 * Bỏ qua nội dung tác giả và Chi tiết kỹ thuật chủ động mở.
 */
function _uiScanDisplayText(target, options) {
  const issues = [];
  if (typeof target === "string") {
    issues.push(..._uiScanTextString(target, "string", options));
    return { ok: issues.length === 0, issues };
  }
  if (!target || typeof target !== "object") {
    return { ok: true, issues };
  }

  const walk = (node, pathLabel) => {
    if (!node) return;
    if (node.nodeType === 3) {
      issues.push(..._uiScanTextString(node.nodeValue || "", pathLabel, options));
      return;
    }
    if (node.nodeType !== 1) {
      const kids = node.childNodes || node.children || [];
      for (const child of kids) walk(child, pathLabel);
      return;
    }
    if (_uiIsIgnoredScanElement(node)) return;

    const tag = (node.tagName || "").toLowerCase();
    const idPart = node.id ? `#${node.id}` : "";
    const clsPart =
      typeof node.className === "string" && node.className.trim()
        ? `.${node.className.trim().split(/\s+/).slice(0, 2).join(".")}`
        : "";
    const loc = `${pathLabel}>${tag}${idPart}${clsPart}`;

    const attrs = ["placeholder", "aria-label", "title", "alt"];
    for (const attr of attrs) {
      if (typeof node.getAttribute === "function") {
        const val = node.getAttribute(attr);
        if (val) {
          issues.push(..._uiScanTextString(val, `${loc}[${attr}]`, options));
        }
      }
    }

    const kids = node.childNodes || node.children || [];
    for (const child of kids) {
      walk(child, loc);
    }
  };

  walk(target, "root");
  return { ok: issues.length === 0, issues };
}

/**
 * Đếm ô thiếu nút "i", nút "i" thiếu lời trong UI_TEXT.info,
 * nút khóa thiếu câu lý do và nút lồng trong nút trên phần dựng mới.
 */
function _uiAuditKitDom(root) {
  const fields = root.querySelectorAll ? [...root.querySelectorAll(".field")] : [];
  let fieldsMissingInfo = 0;
  const missingInfoFields = [];
  for (const field of fields) {
    const label = field.querySelector(".f-label");
    if (!label) continue;
    const iBtn = label.querySelector(".i-btn[data-info]");
    if (!iBtn) {
      fieldsMissingInfo += 1;
      missingInfoFields.push((label.textContent || "").trim());
    }
  }

  const infoButtons = root.querySelectorAll
    ? [...root.querySelectorAll("[data-info]")]
    : [];
  let infoButtonsMissingKey = 0;
  const missingInfoKeys = [];
  for (const btn of infoButtons) {
    const key = btn.getAttribute("data-info");
    if (!key || !UI_TEXT.info[key]) {
      infoButtonsMissingKey += 1;
      missingInfoKeys.push(key || "(rỗng)");
    }
  }

  const lockedButtons = root.querySelectorAll
    ? [...root.querySelectorAll('button[aria-disabled="true"]')]
    : [];
  let lockedButtonsMissingReason = 0;
  const missingLockReasons = [];
  for (const btn of lockedButtons) {
    if (btn.classList && btn.classList.contains("slot")) {
      const title = (btn.getAttribute("title") || btn.getAttribute("aria-label") || "").trim();
      if (!title) {
        lockedButtonsMissingReason += 1;
        missingLockReasons.push("slot");
      }
      continue;
    }
    const descId = btn.getAttribute("aria-describedby");
    const descEl = descId && root.ownerDocument ? root.ownerDocument.getElementById(descId) : null;
    const menuWhy = btn.querySelector ? btn.querySelector(".m-why") : null;
    const siblingWhy =
      btn.parentElement && btn.parentElement.querySelector
        ? btn.parentElement.querySelector(".locked-why")
        : null;
    const reasonText =
      (descEl && descEl.textContent) ||
      (menuWhy && menuWhy.textContent) ||
      (siblingWhy && siblingWhy.textContent) ||
      "";
    if (!reasonText.trim()) {
      lockedButtonsMissingReason += 1;
      missingLockReasons.push((btn.textContent || "").trim());
    }
  }

  const nestedButtons = root.querySelectorAll
    ? [...root.querySelectorAll("button button, a button, button a")].length
    : 0;

  return {
    fieldsTotal: fields.length,
    fieldsMissingInfo,
    missingInfoFields,
    infoButtonsTotal: infoButtons.length,
    infoButtonsMissingKey,
    missingInfoKeys,
    lockedButtonsTotal: lockedButtons.length,
    lockedButtonsMissingReason,
    missingLockReasons,
    nestedButtons,
  };
}
