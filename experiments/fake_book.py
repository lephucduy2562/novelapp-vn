"""Sinh sách giả quy mô lớn (mặc định 200 chương, tất định) và đo các chỉ số quy mô."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
import sqlite3
import sys
import time
from typing import Any
import unicodedata

from app.context_pack import DEFAULT_CONTEXT_BUDGET_CHARS, build_context_pack, gather_candidates
from app.pipeline import (
    build_brief_prompt,
    build_consolidate_prompt,
    build_draft_prompt,
    build_plan_unit_prompt,
    build_summarize_prompt,
    build_update_state_prompt,
    check_outline,
    get_chapter_plan,
)
from app.pipeline.outline import _check_outline_ledger
from app.pipeline.role_prompt import build_role_prompt, load_prompt_file
from app.preset import get_effective_preset
from app.storage import create_book, open_database
from app.world import (
    close_plot_unit,
    create_address_term,
    create_calendar_mark,
    create_character,
    create_character_goal,
    create_character_pair,
    create_fixed_fact,
    create_foreshadow,
    create_lore_entry,
    create_plot_thread,
    create_plot_unit,
    create_story_fact,
    rebuild_memory_fts,
    refresh_story_event_status,
    set_character_knowledge,
    update_foreshadow,
    update_plot_thread,
    update_setting_profile,
)
from app.world.character_card import load_character_card_schema

_REPO_ROOT = Path(__file__).resolve().parent.parent
_DATA_DIR = (_REPO_ROOT / "data").resolve()
_CHAPTERS_PER_ACT = 15
_ACTS_PER_ARC = 5
_EVENTS_PER_CHAPTER = 8
_TARGET_CHAPTER_CHARS = 19500
_CANDIDATE_BENCHMARK_RUNS = 5
_RECALL_KEYWORDS: tuple[str, ...] = (
    "tín vật cũ",
    "bản hợp đồng",
    "căn phòng kho",
    "chìa khóa đồng",
    "cuốn sổ tay",
)
_LOCATIONS: tuple[str, ...] = (
    "Văn phòng tầng ba",
    "Quán cà phê góc phố",
    "Nhà tập thể cũ",
    "Bến xe phía nam",
    "Phòng lưu trữ hồ sơ",
    "Sân thượng khu A",
    "Xưởng in cũ",
    "Phòng trà ven sông",
    "Hành lang bệnh viện",
    "Tiệm sách ngõ nhỏ",
    "Căn nhà ngoại ô",
    "Cổng trường đại học",
)
_MAIN_SPECS: tuple[tuple[str, str, int, str], ...] = (
    ("Minh Quân", "male", 28, "young_adult"),
    ("Thu Hà", "female", 26, "young_adult"),
    ("Hoàng Nam", "male", 34, "middle_aged"),
    ("Lan Chi", "female", 24, "young_adult"),
    ("Quốc Bảo", "male", 46, "middle_aged"),
    ("Thanh Mai", "female", 43, "middle_aged"),
    ("Đức Anh", "male", 22, "young_adult"),
    ("Ngọc Diệp", "female", 31, "young_adult"),
)
_SUPPORT_SURNAMES: tuple[str, ...] = (
    "Nguyễn",
    "Trần",
    "Lê",
    "Phạm",
    "Hoàng",
    "Vũ",
    "Đặng",
    "Bùi",
)
_SUPPORT_MIDDLES_M: tuple[str, ...] = ("Văn", "Minh", "Hữu", "Đức", "Gia")
_SUPPORT_MIDDLES_F: tuple[str, ...] = ("Thị", "Ngọc", "Thanh", "Phương", "Khánh")
_SUPPORT_GIVENS_M: tuple[str, ...] = (
    "Hùng",
    "Tuấn",
    "Dũng",
    "Kiên",
    "Long",
    "Sơn",
    "Tùng",
    "Hải",
    "Phong",
    "Quang",
)
_SUPPORT_GIVENS_F: tuple[str, ...] = (
    "Hương",
    "Trang",
    "Linh",
    "Nhung",
    "Thảo",
    "Yến",
    "Hiền",
    "Châu",
    "Phương",
    "Ngân",
)
_PROSE_TEMPLATES: tuple[str, ...] = (
    "{a} đặt tách trà xuống mặt bàn gỗ và nhìn ra khoảng sân nắng nhạt.",
    "Tiếng xe ngoài ngõ vọng vào đều đều, khiến cuộc trò chuyện trong phòng chùng xuống một nhịp.",
    "{b} mở ngăn kéo bên phải, kiểm tra lại xấp giấy tờ được buộc gọn bằng dây gai.",
    "{a} bước tới bên cửa sổ, ánh mắt dừng lại ở dãy mái ngói cũ phía đối diện.",
    "Không khí ở {loc} yên ắng đến mức nghe rõ tiếng đồng hồ treo tường tích tắc.",
    "{b} ghi vội vài dòng vào mặt sau tờ biên lai rồi gấp làm tư cất vào túi áo.",
    "Cả hai im lặng vài giây trước khi {a} nhắc lại chuyện hẹn gặp từ đầu tuần.",
    "{a} kéo ghế ngồi xuống đối diện {b}, đặt chiếc cặp vải lên đầu gối.",
    "Ngoài hành lang có tiếng bước chân đi ngang qua nhưng không dừng lại trước cửa.",
    "{b} lật từng trang hồ sơ cũ, ngón tay dừng lại ở dòng chữ viết bằng mực xanh đã phai.",
    "Gió chiều thổi qua khe cửa làm rèm vải khẽ lay động trên nền gạch mát.",
    "{a} kiểm tra lại giờ trên điện thoại rồi thu dọn đồ đạc chuẩn bị rời khỏi {loc}.",
)
_DIALOGUE_TEMPLATES: tuple[str, ...] = (
    '"{a}, việc lần trước tôi dặn cậu giữ kín tới đâu rồi?"',
    '"Tôi đã đối chiếu lại toàn bộ số liệu ở {loc}, không sai một ngày nào."',
    '"Nếu bên kia hỏi tới {kw}, cứ nói là hồ sơ vẫn đang chờ ký duyệt."',
    '"Khoan đã, đừng vội kết luận khi chưa nghe nốt phần sau."',
    '"Chiều mai đúng ba giờ, tôi sẽ mang {kw} tới giao tận tay."',
)
_BOND_ROLES: tuple[str, ...] = (
    "đồng nghiệp cũ",
    "cấp trên và cấp dưới",
    "bạn học đại học",
    "hàng xóm lâu năm",
    "đối tác làm ăn",
    "người cùng nhóm điều tra",
)
_STATE_ATTRS_TRANSIENT: tuple[str, ...] = (
    "location",
    "body",
    "possession",
    "mood",
    "preoccupation",
    "appearance",
    "skill",
    "world_knowhow",
)
_EVENT_KINDS: tuple[str, ...] = (
    "action",
    "talk",
    "decision",
    "reveal",
    "change",
    "detail",
)


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ensure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _validate_new_db_path(database_path: Path | str) -> Path:
    """Từ chối đường dẫn rỗng, đã tồn tại hoặc nằm trong thư mục data/."""
    raw_str = str(database_path).strip()
    if not raw_str or raw_str == ":memory:":
        raise ValueError("Đường dẫn cơ sở dữ liệu không hợp lệ.")
    path = Path(raw_str)
    parts_lower = [part.lower() for part in path.parts]
    if not path.is_absolute() and parts_lower and parts_lower[0] == "data":
        raise ValueError("Cấm tạo cơ sở dữ liệu giả trong thư mục data/.")
    resolved = path.resolve()
    if resolved == _DATA_DIR or _DATA_DIR in resolved.parents:
        raise ValueError("Cấm tạo cơ sở dữ liệu giả trong thư mục data/.")
    if resolved.exists() or path.exists():
        raise ValueError(f"File cơ sở dữ liệu đã tồn tại: '{path}'.")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _validate_existing_db_path(database_path: Path | str) -> Path:
    raw_str = str(database_path).strip()
    if not raw_str or raw_str == ":memory:":
        raise ValueError("Đường dẫn cơ sở dữ liệu không hợp lệ.")
    path = Path(raw_str)
    resolved = path.resolve()
    if resolved == _DATA_DIR or _DATA_DIR in resolved.parents:
        raise ValueError("Cấm đọc cơ sở dữ liệu trong thư mục data/.")
    if not path.is_file():
        raise FileNotFoundError(f"Không tìm thấy cơ sở dữ liệu: '{path}'.")
    return path


def _fill_text(
    rng: random.Random,
    sentences: list[str],
    target_chars: int,
) -> str:
    """Ghép các câu tiếng Việt tất định tới sát độ dài target_chars (<= target_chars)."""
    parts: list[str] = []
    total = 0
    idx = rng.randrange(len(sentences))
    while total < target_chars:
        sent = sentences[idx % len(sentences)]
        idx += 1
        sep = " " if parts else ""
        if total + len(sep) + len(sent) > target_chars:
            break
        parts.append(sent)
        total += len(sep) + len(sent)
    if not parts:
        return _to_nfc(sentences[0][:target_chars])
    return _to_nfc("".join(p if i == 0 else " " + p for i, p in enumerate(parts)))


def _make_card_fields(
    rng: random.Random,
    name: str,
    gender: str,
    age: int,
    tier: str,
    schema: dict[str, Any],
) -> dict[str, str]:
    """Sinh hồ sơ năm mảng gần trần cho main và gọn cho support."""
    sentences_by_field = {
        "identity": [
            f"{name}, {age} tuổi, làm việc tại một đơn vị tư vấn hồ sơ kỹ thuật ở khu vực nội thành.",
            f"Nhịp sinh hoạt của {name} ổn định, sáng đến văn phòng sớm, chiều ghé qua khu tập thể cũ.",
            f"Bạn bè quen gọi {name} bằng tên riêng, ít khi dùng chức danh công việc ngoài giờ hành chính.",
            f"Công việc đòi hỏi {name} giữ lịch hẹn chính xác và lưu trữ chứng từ theo từng đợt dự án.",
            f"Trong danh bạ của đồng nghiệp, {name} phụ trách khâu rà soát văn bản và đối chiếu hiện trường.",
        ],
        "knowledge_voice": [
            f"{name} lớn lên ở vùng ven đô, tốt nghiệp đại học ngành quản lý tài liệu và làm nghề hơn sáu năm.",
            f"Kỹ năng nổi trội của {name} là đọc nhanh biên bản cũ, nhận ra chỗ lệch ngày tháng và chữ ký.",
            f"Khi trao đổi việc chung, {name} thường nói ngắn gọn, chia từng ý rõ ràng, trừ lúc nhắc chuyện gia đình.",
            f"{name} có thể tự sửa các lỗi máy móc văn phòng thông thường nhưng không rành tài chính ngân hàng.",
            f"Trong các cuộc họp đông người, {name} thường lắng nghe hết lượt rồi mới đặt câu hỏi chốt vấn đề.",
        ],
        "inner_nature": [
            f"Điều {name} bận tâm nhất là giữ lời hứa với người cũ mà không làm liên lụy tới đồng nghiệp hiện tại.",
            f"Khi đứng giữa an toàn cá nhân và việc phanh phui sự thật cũ, {name} thường chần chừ nhưng khó quay lưng.",
            f"Nỗi sợ lớn nhất của {name} là công sức nhiều năm bị phủi sạch chỉ vì một quyết định vội vàng.",
            f"{name} tự coi mình là người thực tế, luôn muốn kiểm chứng bằng giấy tờ hơn là nghe lời đồn.",
            f"Nết xấu khó bỏ của {name} là hay ôm việc vào mình và ít khi nhờ người khác giúp đỡ sớm.",
        ],
        "appearance": [
            f"{name} có vóc dáng cân đối, vai hơi gầy, thường mặc áo sơ mi sáng màu và quần vải tối.",
            f"Gương mặt {name} dễ nhận ra nhờ vết sẹo nhỏ gần đuôi lông mày trái và cặp kính gọng mảnh.",
            f"Tóc {name} luôn cắt gọn ngang gáy, áo khoác mỏng vắt trên tay mỗi khi trời trở gió.",
            f"Khi đi công tác hiện trường, {name} mang đôi giày đế bệt màu nâu và chiếc túi vải đeo chéo đã sờn quai.",
            f"Áo dài tay cài khuy cổ và chiếc đồng hồ dây da cũ tạo cho {name} vẻ ngoài chỉn chu, kín đáo.",
        ],
        "backstory": [
            f"Năm năm trước, {name} từng tham gia kiểm tra lại kho hồ sơ bị thất lạc sau trận mưa lớn ở khu xưởng cũ.",
            f"Biến cố giải thể phòng lưu trữ khiến {name} mất liên lạc với người hướng dẫn cũ suốt một thời gian dài.",
            f"Một lần bàn giao nhầm phong bì niêm phong năm xưa vẫn khiến {name} giữ thói quen chụp ảnh biên nhận.",
            f"Thời sinh viên, {name} từng làm thêm ở tiệm sách nhỏ gần bến xe nên quen nhiều người làm nghề in ấn.",
            f"Mối ân oán từ đợt thanh lý tài sản cũ giữa hai gia đình đến nay vẫn chưa được giải thích cặn kẽ.",
        ],
    }

    caps_by_field: dict[str, int] = {}
    for fld in schema["fields"]:
        fkey = str(fld["key"])
        if fkey == "appearance" and gender == "female" and "max_chars_female" in fld:
            caps_by_field[fkey] = int(fld["max_chars_female"][tier])
        else:
            caps_by_field[fkey] = int(fld["max_chars"][tier])

    ratio = 0.93 if tier == "main" else 0.25
    result: dict[str, str] = {}
    for fkey, sentences in sentences_by_field.items():
        target = max(120, int(caps_by_field[fkey] * ratio))
        result[fkey] = _fill_text(rng, sentences, target)
    return result


def _build_scene_text_and_quotes(
    rng: random.Random,
    ch_num: int,
    sc_idx: int,
    char_a: str,
    char_b: str,
    location: str,
    keywords: list[str],
    target_chars: int,
) -> tuple[str, list[str]]:
    """Dựng thân một cảnh (~9.750 ký tự) và 4 câu trích nguyên văn khớp 100%."""
    quotes: list[str] = []
    paragraphs: list[str] = []
    total = 0

    for ev_i in range(4):
        kw = keywords[ev_i % len(keywords)]
        q_sentence = _to_nfc(
            f"{char_a} mở chiếc cặp tại {location}, kiểm tra kỹ {kw} trước mặt {char_b} ở cảnh {sc_idx} chương {ch_num}."
        )
        quotes.append(q_sentence)

        para_sentences: list[str] = [q_sentence]
        # Bồi thêm câu văn xuôi và lời thoại để mỗi sự kiện có đoạn ~2.400 ký tự
        while len(" ".join(para_sentences)) < (target_chars // 4) - 60:
            if len(para_sentences) % 4 == 2:
                tpl = rng.choice(_DIALOGUE_TEMPLATES)
            else:
                tpl = rng.choice(_PROSE_TEMPLATES)
            sent = _to_nfc(tpl.format(a=char_a, b=char_b, loc=location, kw=kw))
            para_sentences.append(sent)
        para = " ".join(para_sentences)
        paragraphs.append(para)
        total += len(para)

    # Bổ sung nhẹ đoạn cuối nếu còn thiếu nhiều so với target_chars
    while total < target_chars - 250:
        extra_sents = [
            _to_nfc(rng.choice(_PROSE_TEMPLATES).format(a=char_a, b=char_b, loc=location, kw=keywords[0]))
            for _ in range(3)
        ]
        extra_para = " ".join(extra_sents)
        paragraphs.append(extra_para)
        total += len(extra_para) + 2

    return _to_nfc("\n\n".join(paragraphs)), quotes


def _summary_sha256(summary: str | None) -> str:
    return hashlib.sha256(_to_nfc(str(summary or "")).encode("utf-8")).hexdigest()


def _create_characters(
    conn: sqlite3.Connection,
    book_id: int,
    rng: random.Random,
    schema: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Tạo 8 nhân vật main và 40 nhân vật support qua create_character."""
    mains: list[dict[str, Any]] = []
    for idx, (name, gender, age, gen) in enumerate(_MAIN_SPECS):
        core = _make_card_fields(rng, name, gender, age, "main", schema)
        row = create_character(
            conn,
            book_id,
            {
                "name": name,
                "gender": gender,
                "age": age,
                "generation": gen,
                "tier": "main",
                "core_json": core,
                "dialogue_color_slot": idx + 1,
            },
        )
        mains.append(row)

    supports: list[dict[str, Any]] = []
    used_names = {c["name"] for c in mains}
    for idx in range(40):
        is_female = idx % 2 == 1
        gender = "female" if is_female else "male"
        surname = _SUPPORT_SURNAMES[idx % len(_SUPPORT_SURNAMES)]
        if is_female:
            mid = _SUPPORT_MIDDLES_F[(idx // 2) % len(_SUPPORT_MIDDLES_F)]
            given = _SUPPORT_GIVENS_F[(idx // 10) % len(_SUPPORT_GIVENS_F)]
        else:
            mid = _SUPPORT_MIDDLES_M[(idx // 2) % len(_SUPPORT_MIDDLES_M)]
            given = _SUPPORT_GIVENS_M[(idx // 10) % len(_SUPPORT_GIVENS_M)]
        name = f"{surname} {mid} {given}"
        if name in used_names:
            name = f"{name} {idx + 1}"
        used_names.add(name)
        age = 20 + (idx * 3) % 45
        gen = "young_adult" if age < 32 else ("middle_aged" if age < 55 else "elderly")
        core = _make_card_fields(rng, name, gender, age, "support", schema)
        row = create_character(
            conn,
            book_id,
            {
                "name": name,
                "gender": gender,
                "age": age,
                "generation": gen,
                "tier": "support",
                "core_json": core,
            },
        )
        supports.append(row)

    return mains, supports


def _seed_pairs_and_addresses(
    conn: sqlite3.Connection,
    book_id: int,
    mains: list[dict[str, Any]],
    supports: list[dict[str, Any]],
) -> None:
    """Tạo 28 thẻ đôi main+main, 12 thẻ đôi main+support và xưng hô 2 chiều."""
    pairs_to_make: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for i in range(len(mains)):
        for j in range(i + 1, len(mains)):
            pairs_to_make.append((mains[i], mains[j]))
    for idx in range(12):
        pairs_to_make.append((mains[idx % len(mains)], supports[idx]))

    for idx, (c1, c2) in enumerate(pairs_to_make):
        role = _BOND_ROLES[idx % len(_BOND_ROLES)]
        n1 = c1["name"]
        n2 = c2["name"]
        create_character_pair(
            conn,
            book_id,
            {
                "first_character_id": int(c1["id"]),
                "second_character_id": int(c2["id"]),
                "shared_history": (
                    f"{n1} và {n2} quen nhau từ đợt kiểm tra kho hồ sơ năm ngoái và giữ liên lạc qua nhiều vụ việc. "
                    f"Cả hai từng cùng xử lý một hồ sơ nhạy cảm nên hiểu rõ nguyên tắc làm việc của nhau."
                ),
                "first_to_second": {
                    "bond_role": role,
                    "note": (
                        f"{n1} tôn trọng năng lực chuyên môn của {n2}, nhưng vẫn giữ chừng mực khi nhắc tới tài liệu cũ. "
                        f"Trước mặt người ngoài, {n1} luôn phối hợp ăn ý với {n2}."
                    ),
                    "valid_from_day": 1,
                },
                "second_to_first": {
                    "bond_role": role,
                    "note": (
                        f"{n2} tin vào sự cẩn trọng của {n1} trong các tình huống gấp, song đôi lúc thấy {n1} quá kín tiếng. "
                        f"{n2} sẵn sàng hỗ trợ nếu {n1} mở lời trước."
                    ),
                    "valid_from_day": 1,
                },
            },
        )
        s_term, l_term = ("tôi", "anh") if c2["gender"] == "male" else ("tôi", "chị")
        rev_s, rev_l = ("tôi", "anh") if c1["gender"] == "male" else ("tôi", "chị")
        if idx < 6:
            create_address_term(
                conn,
                book_id,
                {
                    "speaker_character_id": int(c1["id"]),
                    "listener_character_id": int(c2["id"]),
                    "self_term": s_term,
                    "listener_term": l_term,
                    "valid_from_day": 1,
                    "valid_to_day": 120,
                    "from_chapter_number": 1,
                    "to_chapter_number": 60,
                    "change_reason": "Xưng hô ban đầu khi mới phối hợp.",
                    "source": "manual",
                },
            )
            create_address_term(
                conn,
                book_id,
                {
                    "speaker_character_id": int(c1["id"]),
                    "listener_character_id": int(c2["id"]),
                    "self_term": "mình",
                    "listener_term": n2.split()[-1],
                    "valid_from_day": 120,
                    "from_chapter_number": 60,
                    "change_reason": "Thân thiết hơn sau nhiều lần làm chung.",
                    "source": "manual",
                },
            )
        else:
            create_address_term(
                conn,
                book_id,
                {
                    "speaker_character_id": int(c1["id"]),
                    "listener_character_id": int(c2["id"]),
                    "self_term": s_term,
                    "listener_term": l_term,
                    "valid_from_day": 1,
                    "from_chapter_number": 1,
                    "source": "manual",
                },
            )
        create_address_term(
            conn,
            book_id,
            {
                "speaker_character_id": int(c2["id"]),
                "listener_character_id": int(c1["id"]),
                "self_term": rev_s,
                "listener_term": rev_l,
                "valid_from_day": 1,
                "from_chapter_number": 1,
                "source": "manual",
            },
        )


def _create_initial_world_entries(
    conn: sqlite3.Connection,
    book_id: int,
    mains: list[dict[str, Any]],
) -> None:
    """Tạo sự thật cố định, sổ thiết lập và mốc lịch truyện."""
    fixed_items = [
        ("Hồ sơ gốc của khu xưởng in đều được lưu bằng bản giấy có dấu giáp lai đỏ.", 0),
        ("Mọi cuộc trao đổi tài liệu mật đều diễn ra ngoài giờ hành chính.", 0),
        ("Không nhân vật nào có khả năng siêu nhiên; mọi manh mối đều dựa trên chứng từ thật.", 0),
        ("Từ khóa tra cứu nội bộ trong kho sử dụng mã ngày dương lịch.", 0),
        ("Người đứng sau hợp đồng chuyển nhượng cũ là thành viên hội đồng sáng lập.", 1),
        ("Bản sao thứ hai của cuốn sổ tay vẫn nằm trong két sắt tầng hầm.", 1),
    ]
    for content, author_only in fixed_items:
        create_fixed_fact(conn, book_id, content, author_only=author_only)

    lore_items = [
        ("Khu tập thể cũ", "Dãy nhà bốn tầng xây từ cuối thập niên chín mươi, cầu thang tối và tường ẩm.", 1, 0),
        ("Phòng lưu trữ hồ sơ", "Nằm ở tầng hầm tòa nhà hành chính, chỉ mở cửa bằng thẻ từ của trưởng phòng.", 1, 0),
        ("Xưởng in cũ", "Nằm cuối ngõ nhỏ ven sông, đã ngừng hoạt động nhưng còn giữ máy đóng sách.", 0, 0),
        ("Quán cà phê góc phố", "Điểm hẹn quen thuộc gần văn phòng tầng ba, bàn góc trong cùng khá yên tĩnh.", 0, 0),
        ("Quy trình đối chiếu chứng từ", "Mỗi biên bản bàn giao đều phải có hai chữ ký và số lưu theo ngày.", 1, 0),
        ("Danh sách cổ đông ẩn danh", "Chứa tên ba người góp vốn giấu mặt trong dự án tái thiết kho cũ.", 0, 1),
    ]
    for title, content, always_inc, author_only in lore_items:
        create_lore_entry(
            conn,
            book_id,
            {
                "title": title,
                "content": content,
                "always_include": always_inc,
                "author_only": author_only,
            },
        )

    marks = [
        (1, "Ngày đầu bàn giao hồ sơ"),
        (60, "Lễ kỷ niệm thành lập đơn vị"),
        (180, "Hạn kiểm toán cuối quý"),
        (320, "Ngày họp tổng kết năm"),
    ]
    for s_day, label in marks:
        create_calendar_mark(conn, book_id, {"story_day": s_day, "label": label})

    # Cập nhật now_text nền ban đầu cho nhân vật chính
    for ch in mains:
        conn.execute(
            "UPDATE character SET now_text = ? WHERE id = ?",
            (
                _to_nfc(
                    f"{ch['name']} đang tập trung vào mạch điều tra hồ sơ cũ, giữ cảnh giác với các đầu mối mới xuất hiện."
                ),
                int(ch["id"]),
            ),
        )
    conn.commit()


def _create_plot_units_tree(
    conn: sqlite3.Connection,
    book_id: int,
    chapters: int,
    mains: list[dict[str, Any]],
    supports: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Tạo đầy đủ các arc (tối đa 3 cho 200 chương) và hồi (14 cho 200 chương)."""
    num_acts = max(1, (chapters + _CHAPTERS_PER_ACT - 1) // _CHAPTERS_PER_ACT)
    num_arcs = max(1, (num_acts + _ACTS_PER_ARC - 1) // _ACTS_PER_ARC)

    arcs: list[dict[str, Any]] = []
    acts: list[dict[str, Any]] = []

    for arc_idx in range(1, num_arcs + 1):
        arc_planned = min(_ACTS_PER_ARC * _CHAPTERS_PER_ACT, chapters - (arc_idx - 1) * _ACTS_PER_ARC * _CHAPTERS_PER_ACT)
        arc = create_plot_unit(
            conn,
            book_id,
            {
                "level": "arc",
                "title": f"Phần {arc_idx}: Mạch hồ sơ giai đoạn {arc_idx}",
                "purpose": f"Lần theo các đầu mối của giai đoạn {arc_idx} để làm rõ sự thật phía sau kho lưu trữ.",
                "start_state": f"Nhóm nhân vật chính bắt đầu mở rộng phạm vi kiểm tra ở phần {arc_idx}.",
                "end_state": f"Các nút thắt chính của phần {arc_idx} được làm sáng tỏ và chuyển sang chặng kế.",
                "turn": f"Phát hiện manh mối quyết định tại cuối phần {arc_idx}.",
                "planned_chapters": max(_CHAPTERS_PER_ACT, arc_planned),
            },
        )
        arcs.append(arc)

        first_act = (arc_idx - 1) * _ACTS_PER_ARC + 1
        last_act = min(num_acts, arc_idx * _ACTS_PER_ARC)
        for act_idx in range(first_act, last_act + 1):
            focus_ids = [int(mains[i]["id"]) for i in range(4)] + [
                int(supports[(act_idx + k) % len(supports)]["id"]) for k in range(2)
            ]
            may_ids = [int(mains[i]["id"]) for i in range(4, 8)] + [
                int(supports[(act_idx + 5 + k) % len(supports)]["id"]) for k in range(3)
            ]
            absent_ids = [
                int(supports[(act_idx + 15 + k) % len(supports)]["id"]) for k in range(2)
            ]
            act = create_plot_unit(
                conn,
                book_id,
                {
                    "level": "act",
                    "parent_id": int(arc["id"]),
                    "title": f"Hồi {act_idx}: Vụ việc thứ {act_idx}",
                    "purpose": f"Triển khai và giải quyết chặng sự việc của hồi {act_idx}.",
                    "end_state": f"Khép lại nhánh điều tra số {act_idx} và mở ra manh mối mới.",
                    "turn": f"Cuộc đối chất ở nửa cuối hồi {act_idx}.",
                    "planned_chapters": _CHAPTERS_PER_ACT,
                    "stage_notes": (
                        f"Chặng 1: Tiếp nhận manh mối đầu hồi {act_idx}.\n"
                        f"Chặng 2: Kiểm chứng chứng từ và gặp nhân chứng.\n"
                        f"Chặng 3: Đối chất và khép lại hồ sơ hồi {act_idx}."
                    ),
                    "cast_json": {
                        "focus": focus_ids,
                        "may_appear": may_ids,
                        "absent": absent_ids,
                    },
                },
            )
            acts.append(act)

    # Đặt Arc 1 và Hồi 1 thành active ngay từ đầu (Hồi/Arc kế sẽ được kích hoạt tuần tự)
    conn.execute("UPDATE plot_unit SET status = 'active' WHERE id = ?", (int(arcs[0]["id"]),))
    conn.execute("UPDATE plot_unit SET status = 'active' WHERE id = ?", (int(acts[0]["id"]),))
    conn.commit()
    return arcs, acts


def _build_chapter_201_outline(
    mains: list[dict[str, Any]],
    supports: list[dict[str, Any]],
    open_threads: list[dict[str, Any]],
    open_debts: list[dict[str, Any]],
    secret_facts: list[dict[str, Any]],
) -> dict[str, Any]:
    """Dựng dàn ý đã duyệt chuẩn khuôn bản 7 cho chương kế (chương 201)."""
    pov_ref = f"C-{int(mains[0]['id'])}"
    s1_present = [
        pov_ref,
        f"C-{int(mains[1]['id'])}",
        f"C-{int(mains[2]['id'])}",
        f"C-{int(supports[0]['id'])}",
    ]
    s2_present = [
        pov_ref,
        f"C-{int(mains[1]['id'])}",
        f"C-{int(mains[3]['id'])}",
        f"C-{int(mains[4]['id'])}",
    ]

    t_ref = f"T-{int(open_threads[0]['id'])}" if open_threads else None
    d_ref = f"D-{int(open_debts[0]['id'])}" if open_debts else None
    f_ref = f"F-{int(secret_facts[0]['id'])}" if secret_facts else None

    beat1 = {
        "mode": "open",
        "setup": "Minh Quân mở tập hồ sơ vừa nhận tại văn phòng tầng ba và rà lại các mốc ngày.",
        "wants": [
            {
                "who": pov_ref,
                "want": "Xác nhận xem người ký giấy xuất kho có mặt ở thành phố hay không.",
            }
        ],
        "outcome": None,
        "aim": "Kéo Thu Hà vào cuộc đối chiếu trực tiếp ngay trong buổi sáng.",
        "actors": [pov_ref, f"C-{int(mains[1]['id'])}"],
        "because": "Sổ bàn giao cũ cho thấy chữ ký bị đổi nét từ giữa tháng trước.",
        "threads": [],
        "debt_actions": [{"debt_id": d_ref, "action": "hint"}] if d_ref else [],
        "reveals": [],
        "relies_on": [{"fact_id": f_ref, "by": pov_ref}] if f_ref else [],
        "kind": "plot",
    }
    beat2 = {
        "mode": "fixed",
        "setup": "Hoàng Nam và nhân chứng phụ đưa bản đối chiếu từ kho lưu trữ tới bàn họp.",
        "wants": [
            {
                "who": f"C-{int(mains[2]['id'])}",
                "want": "Tránh để bên ngoài biết về đợt kiểm tra chéo.",
            }
        ],
        "outcome": "Cả nhóm thống nhất giữ nguyên bản sao có đóng dấu và hẹn gặp lại vào buổi chiều.",
        "aim": "Mở hướng kiểm tra tiếp sang địa điểm thứ hai.",
        "actors": [pov_ref, f"C-{int(mains[2]['id'])}", f"C-{int(supports[0]['id'])}"],
        "because": "Bản gốc có dấu tẩy nhẹ ở phần phụ lục cuối.",
        "threads": [t_ref] if t_ref else [],
        "debt_actions": [],
        "reveals": [],
        "relies_on": [],
        "kind": "plot",
    }
    beat3 = {
        "mode": "open",
        "setup": "Lan Chi mang phong bì niêm phong từ quán cà phê góc phố tới gặp Minh Quân.",
        "wants": [
            {
                "who": f"C-{int(mains[3]['id'])}",
                "want": "Giao nốt phần giấy tờ còn giữ trước khi đi công tác.",
            }
        ],
        "outcome": None,
        "aim": "Tạo áp lực thời gian buộc Minh Quân quyết định có mở phong bì ngay hay không.",
        "actors": [pov_ref, f"C-{int(mains[3]['id'])}"],
        "because": "Chuyến xe rời thành phố khởi hành vào cuối buổi chiều.",
        "threads": [],
        "debt_actions": [],
        "reveals": [],
        "relies_on": [],
        "kind": "character",
    }
    beat4 = {
        "mode": "fixed",
        "setup": "Quốc Bảo xuất hiện muộn và đặt câu hỏi về người đã mượn chìa khóa kho cũ.",
        "wants": [
            {
                "who": f"C-{int(mains[4]['id'])}",
                "want": "Kiểm tra phản ứng của Minh Quân khi nhắc tới chìa khóa.",
            }
        ],
        "outcome": "Minh Quân giữ nguyên thái độ bình tĩnh và hẹn trả lời sau cuộc kiểm tra tối.",
        "aim": "Để lại nghi vấn mở sang chương kế tiếp.",
        "actors": [pov_ref, f"C-{int(mains[1]['id'])}", f"C-{int(mains[4]['id'])}"],
        "because": "Chưa đủ chứng cứ công khai nên không thể nói thẳng mặt.",
        "threads": [t_ref] if t_ref else [],
        "debt_actions": [],
        "reveals": [],
        "relies_on": [],
        "kind": "plot",
    }

    return {
        "chapter_goal": "Đối chiếu các đầu mối mới thu được và giữ nhịp điều tra của hồi hiện tại.",
        "time_plan": {"gap_days": 1, "certainty": "exact", "note": "Sáng hôm sau."},
        "scenes": [
            {
                "scene_index": 1,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "morning",
                "location": _LOCATIONS[0],
                "pov": pov_ref,
                "present": s1_present,
                "purpose": "Kiểm tra hồ sơ vừa chuyển tới văn phòng.",
                "beats": [beat1, beat2],
            },
            {
                "scene_index": 2,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "afternoon",
                "location": _LOCATIONS[1],
                "pov": pov_ref,
                "present": s2_present,
                "purpose": "Nhận phong bì và dò thái độ của Quốc Bảo.",
                "beats": [beat3, beat4],
            },
        ],
        "ends_on": {
            "kind": "việc dở",
            "text": "Minh Quân nhìn chiếc chìa khóa đặt cạnh phong bì chưa bóc tem.",
        },
        "recall_queries": [
            "tín vật cũ",
            "bản hợp đồng",
            "căn phòng kho",
        ],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def build_fake_book(
    database_path: Path | str,
    chapters: int = 200,
    seed: int = 7,
) -> int:
    """Tạo DB mới, sinh một sách giả tất định không AI và trả về book_id."""
    if isinstance(chapters, bool) or not isinstance(chapters, int) or chapters < 1:
        raise ValueError("Số chương phải là số nguyên >= 1.")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("Hạt giống seed phải là số nguyên.")

    db_path = _validate_new_db_path(database_path)
    rng = random.Random(seed)
    schema = load_character_card_schema()
    now_iso = _utc_now_iso()

    conn = open_database(db_path)
    try:
        book = create_book(
            conn,
            f"Sách giả quy mô {chapters} chương",
            description="Bộ dữ liệu giả lập tất định phục vụ đo quy mô bộ nhớ và ngân sách vai AI.",
        )
        book_id = int(book["id"])

        mains, supports = _create_characters(conn, book_id, rng, schema)
        main_pov_id = int(mains[0]["id"])

        update_setting_profile(
            conn,
            book_id,
            {
                "cultural_sphere": "vn_indigenous",
                "temporal_era": "contemporary_modern",
                "world_rule_mode": "mundane_realistic",
                "narrative_pov": "third_limited",
                "pov_character_id": main_pov_id,
                "calendar_kind": "solar",
                "calendar_start_date": "2025-03-01",
            },
        )
        _seed_pairs_and_addresses(conn, book_id, mains, supports)
        _create_initial_world_entries(conn, book_id, mains)
        arcs, acts = _create_plot_units_tree(conn, book_id, chapters, mains, supports)

        # Các danh sách theo dõi trạng thái mở/đóng theo nhịp từng hồi
        open_threads: list[dict[str, Any]] = []
        open_debts: list[dict[str, Any]] = []
        open_goals: list[dict[str, Any]] = []
        secret_facts: list[dict[str, Any]] = []
        open_state_ids: list[dict[str, Any]] = []  # chỉ lưu hàng ngắn hạn có thể đóng
        extra_chars: list[dict[str, Any]] = []

        # Chương 1: mở tuyến, nợ, mục tiêu, sự thật nền và 48 state_row nền cho 8 nhân vật main
        for t_idx in range(2):
            pt = create_plot_thread(
                conn,
                book_id,
                {
                    "title": f"Tuyến chính {t_idx + 1}: Truy tìm nguồn gốc hồ sơ thất lạc",
                    "content": "Theo dõi đường đi của xấp tài liệu thất lạc qua nhiều năm.",
                    "status": "active",
                    "question": "Ai là người đã đánh tráo bộ hồ sơ gốc ở khu lưu trữ?",
                    "level": "main",
                    "stakes": "high",
                },
            )
            conn.execute(
                "UPDATE plot_thread SET opened_chapter_number = 1 WHERE id = ?",
                (int(pt["id"]),),
            )
            open_threads.append({**pt, "opened_chapter_number": 1})

        for s_idx in range(3):
            pt = create_plot_thread(
                conn,
                book_id,
                {
                    "title": f"Tuyến phụ mở đầu {s_idx + 1}",
                    "content": "Kiểm tra nhân chứng và các mối liên hệ ở văn phòng.",
                    "status": "active",
                    "question": "Nhân chứng còn giữ bản sao chứng từ hay không?",
                    "level": "sub",
                    "stakes": "medium",
                },
            )
            conn.execute(
                "UPDATE plot_thread SET opened_chapter_number = 1 WHERE id = ?",
                (int(pt["id"]),),
            )
            open_threads.append({**pt, "opened_chapter_number": 1})

        for d_idx in range(2):
            weight = "major"
            long_run = 1 if d_idx == 0 else 0
            fs = create_foreshadow(
                conn,
                book_id,
                {
                    "content": f"Chi tiết chiếc chìa khóa đồng đánh số {d_idx + 1} chưa rõ ổ khóa tương ứng.",
                    "label": f"Chìa khóa đồng số {d_idx + 1}",
                    "kind": "question",
                    "weight": weight,
                    "long_running": long_run,
                    "status": "open",
                    "planted_chapter_number": 1,
                    "holder_character_id": int(mains[d_idx]["id"]),
                    "payoff_plan": "Mở lại két lưu trữ ở cuối phần.",
                    "key_terms": ["chìa khóa đồng", "hồ sơ cũ"],
                    "earliest_chapter_number": 8,
                    "due_by_chapter_number": 45 if not long_run else 150,
                },
            )
            open_debts.append(fs)

        for g_idx in range(6):
            goal = create_character_goal(
                conn,
                int(mains[g_idx]["id"]),
                {
                    "content": f"Xác minh lại đầu mối liên quan tới phần việc của {mains[g_idx]['name']}.",
                    "status": "active",
                    "opened_chapter_number": 1,
                    "source": "manual",
                },
            )
            open_goals.append(goal)

        for f_idx in range(3):
            sf = create_story_fact(
                conn,
                book_id,
                {
                    "label": f"Bí mật nền số {f_idx + 1}",
                    "content": f"Người ký giấy bàn giao đợt đầu thực chất dùng tên mượn của một đồng nghiệp đã nghỉ việc.",
                    "is_secret": 1,
                    "author_only": 0,
                    "common_knowledge": 0,
                },
            )
            set_character_knowledge(
                conn,
                int(sf["id"]),
                int(mains[f_idx + 1]["id"]),
                {"status": "knows", "how": "witnessed", "since_day": 1},
            )
            set_character_knowledge(
                conn,
                int(sf["id"]),
                int(mains[0]["id"]),
                {
                    "status": "believes_false",
                    "belief_text": "Cho rằng chữ ký trên giấy bàn giao là của trưởng phòng đương nhiệm.",
                    "how": "inferred",
                    "since_day": 1,
                },
            )
            secret_facts.append(sf)

        base_attrs = ("location", "role", "habit", "mood", "possession", "body")
        base_state_rows: list[tuple[Any, ...]] = []
        for ch_row in mains:
            cid = int(ch_row["id"])
            for attr in base_attrs:
                base_state_rows.append(
                    (
                        book_id,
                        cid,
                        attr,
                        f"{ch_row['name']}: trạng thái {attr} ban đầu ổn định.",
                        1,
                        None,
                        1,
                        None,
                        None,
                        0,
                        1,
                        "manual",
                        now_iso,
                    )
                )
        conn.executemany(
            "INSERT INTO state_row ("
            "book_id, subject_character_id, attr_key, value, valid_from_day, valid_to_day, "
            "from_chapter_number, to_chapter_number, from_story_event_id, pinned, "
            "last_used_chapter_number, source, created_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            base_state_rows,
        )
        cur_base_s = conn.execute(
            "SELECT id, attr_key, from_chapter_number FROM state_row "
            "WHERE book_id = ? ORDER BY id ASC",
            (book_id,),
        ).fetchall()
        for s_r in cur_base_s:
            if str(s_r[1]) not in ("role", "habit"):
                open_state_ids.append(
                    {"id": int(s_r[0]), "from_chap": int(s_r[2])}
                )
        conn.commit()

        # Bộ đệm theo dõi sự kiện để gán last_used_chapter_number và tóm tắt hồi
        low_events_pool: list[tuple[int, int]] = []  # (story_event_id, chapter_number)
        act_chapters_meta: dict[int, list[dict[str, Any]]] = {}
        act_imp3_events: dict[int, list[int]] = {}
        act_cons_ids_by_arc: dict[int, list[int]] = {}
        all_chapters_meta: list[dict[str, Any]] = []
        prev_day = 0
        open_state_at_100 = 0

        for ch_num in range(1, chapters + 1):
            act_idx = (ch_num - 1) // _CHAPTERS_PER_ACT
            act_row = acts[act_idx]
            act_id = int(act_row["id"])
            arc_id = int(act_row["parent_id"])
            pos_in_act = ((ch_num - 1) % _CHAPTERS_PER_ACT) + 1  # 1..15

            # Mở thêm 1 nhân vật extra mỗi 5 chương
            if ch_num % 5 == 0:
                ex_idx = ch_num // 5
                ex_char = create_character(
                    conn,
                    book_id,
                    {
                        "name": f"Nhân chứng phụ {ex_idx}",
                        "gender": "male" if ex_idx % 2 == 1 else "female",
                        "age": 30 + (ex_idx % 20),
                        "generation": "young_adult",
                        "tier": "extra",
                        "core_json": {
                            "snapshot": (
                                f"Người giữ quầy ở khu phố {ex_idx}; dáng người thấp, áo khoác xám; "
                                "nói nhanh và chỉ biết chuyện mua bán quanh ngõ."
                            )
                        },
                    },
                )
                extra_chars.append(ex_char)

            # Đảm bảo arc/act đang viết ở trạng thái active
            conn.execute(
                "UPDATE plot_unit SET status = 'active' WHERE id IN (?, ?) AND status = 'planned'",
                (arc_id, act_id),
            )

            # Xác định ngày truyện của 2 cảnh (hoặc 3 cảnh mỗi 12 chương)
            day_step = 3 if (pos_in_act == 1 and ch_num > 1) else 1
            d1 = prev_day + day_step
            d2 = d1 + (ch_num % 2)
            prev_day = d2

            has_parallel = ch_num % 12 == 0 and ch_num < chapters
            num_scenes = 3 if has_parallel else 2

            # Chọn các nhân vật tham gia chương này
            main_a = mains[0]
            main_b = mains[1 + (ch_num % 3)]
            main_c = mains[4 + (ch_num % 4)]
            sup_a = supports[ch_num % len(supports)]
            sup_b = supports[(ch_num * 3 + 5) % len(supports)]
            present_cids_chap = [
                int(main_a["id"]),
                int(main_b["id"]),
                int(main_c["id"]),
                int(sup_a["id"]),
                int(sup_b["id"]),
            ]
            if extra_chars and ch_num % 5 == 0:
                present_cids_chap.append(int(extra_chars[-1]["id"]))

            scene_texts: list[str] = []
            scene_quotes: list[list[str]] = []
            scene_days: list[int] = []
            scene_locs: list[str] = []
            scene_povs: list[int] = []
            scene_present_lists: list[list[dict[str, Any]]] = []
            target_per_scene = _TARGET_CHAPTER_CHARS // num_scenes

            for sc_i in range(1, num_scenes + 1):
                is_para_sc = has_parallel and sc_i == num_scenes
                sc_pov = int(mains[1]["id"]) if is_para_sc else main_pov_id
                sc_day = d2 if sc_i >= 2 else d1
                sc_loc = (
                    _LOCATIONS[(ch_num // 2) % 4]
                    if sc_i == 1
                    else _LOCATIONS[(ch_num + sc_i) % len(_LOCATIONS)]
                )
                sc_p_cids = (
                    [int(mains[1]["id"]), int(mains[5]["id"]), int(sup_b["id"])]
                    if is_para_sc
                    else [
                        int(main_a["id"]),
                        int(main_b["id"]),
                        int(main_c["id"]) if sc_i == 2 else int(sup_a["id"]),
                    ]
                )
                ca_name = mains[1]["name"] if is_para_sc else main_a["name"]
                cb_name = mains[5]["name"] if is_para_sc else main_b["name"]
                sc_text, sc_quotes = _build_scene_text_and_quotes(
                    rng,
                    ch_num,
                    sc_i,
                    ca_name,
                    cb_name,
                    sc_loc,
                    list(_RECALL_KEYWORDS),
                    target_per_scene,
                )
                scene_texts.append(sc_text)
                scene_quotes.append(sc_quotes)
                scene_days.append(sc_day)
                scene_locs.append(sc_loc)
                scene_povs.append(sc_pov)
                scene_present_lists.append(
                    [{"character_id": cid, "mode": "active"} for cid in sc_p_cids]
                )

            chap_body = "\n\n***\n\n".join(scene_texts)
            chap_summary = _to_nfc(
                f"Chương {ch_num}: {main_a['name']} cùng {main_b['name']} và {main_c['name']} "
                f"kiểm tra chứng từ tại {scene_locs[0]} và {scene_locs[1]}. "
                f"Nhóm đối chiếu được thêm chi tiết mới về hợp đồng bàn giao và xác nhận hướng xử lý tiếp theo."
            )
            chap_one_line = _to_nfc(
                f"Ch.{ch_num}: Đối chiếu chứng từ tại {scene_locs[0]} và gặp {main_c['name']}."
            )

            cur_ch = conn.execute(
                "INSERT INTO chapter ("
                "book_id, number, title, summary, one_line, story_day_start, story_day_end, "
                "plot_unit_id, deleted"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)",
                (book_id, ch_num, f"Chương {ch_num}", chap_summary, chap_one_line, d1, d2, act_id),
            )
            chap_id = int(cur_ch.lastrowid)

            cur_ver = conn.execute(
                "INSERT INTO chapter_version (chapter_id, content, sha256, source, created_at) "
                "VALUES (?, ?, ?, 'manual', ?)",
                (chap_id, chap_body, _summary_sha256(chap_body), now_iso),
            )
            ver_id = int(cur_ver.lastrowid)

            conn.execute(
                "UPDATE chapter SET current_chapter_version_id = ?, summarized_chapter_version_id = ? "
                "WHERE id = ?",
                (ver_id, ver_id, chap_id),
            )
            conn.execute(
                "INSERT INTO chapter_context (chapter_id, location, present_character_ids, tone, story_layer) "
                "VALUES (?, ?, ?, 'private', 'main')",
                (chap_id, scene_locs[0], json.dumps(present_cids_chap)),
            )

            # Lưu các cảnh
            for sc_i in range(1, num_scenes + 1):
                sc_tod = "morning" if sc_i == 1 else ("afternoon" if sc_i == 2 else "evening")
                conn.execute(
                    "INSERT INTO scene ("
                    "chapter_id, chapter_version_id, scene_index, story_day, day_certainty, "
                    "is_flashback, time_of_day, location, pov_character_id, present_json, "
                    "summary, hanging, created_at"
                    ") VALUES (?, ?, ?, ?, 'exact', 0, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        chap_id,
                        ver_id,
                        sc_i,
                        scene_days[sc_i - 1],
                        sc_tod,
                        scene_locs[sc_i - 1],
                        scene_povs[sc_i - 1],
                        json.dumps(scene_present_lists[sc_i - 1]),
                        f"Tóm tắt cảnh {sc_i} chương {ch_num} tại {scene_locs[sc_i - 1]}.",
                        "Còn chi tiết chưa kịp đối chiếu." if sc_i == num_scenes else "",
                        now_iso,
                    ),
                )

            # Dấu vết hành xử (character_scene_trace) cho 3 nhân vật tương tác chính
            for tr_cid in (int(main_a["id"]), int(main_b["id"]), int(sup_a["id"])):
                c_name = next(c["name"] for c in (mains + supports) if int(c["id"]) == tr_cid)
                conn.execute(
                    "INSERT INTO character_scene_trace ("
                    "book_id, character_id, chapter_id, chapter_version_id, content, created_at"
                    ") VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        book_id,
                        tr_cid,
                        chap_id,
                        ver_id,
                        f"{c_name} đọc kỹ biên bản, ghi chú ngắn bên lề và tránh nói thẳng nghi ngờ trước người lạ.",
                        now_iso,
                    ),
                )

            # Sinh đúng 8 sự kiện cho chương này
            chap_event_ids: list[int] = []
            for ev_i in range(_EVENTS_PER_CHAPTER):
                sc_i = 1 if ev_i < 4 else (2 if (num_scenes == 2 or ev_i < 6) else 3)
                q_list = scene_quotes[sc_i - 1]
                quote_str = q_list[ev_i % len(q_list)]
                kw = _RECALL_KEYWORDS[(ch_num + ev_i) % len(_RECALL_KEYWORDS)]

                p_list = [it["character_id"] for it in scene_present_lists[sc_i - 1][:2]]
                hidden_list: list[int] = []
                if ev_i == 6 and ch_num % 7 == 0:
                    hidden_list = [int(sup_b["id"])]

                # Phân bố độ quan trọng: phần lớn mức 1 (6/8), ~1.5 mức 2, ~0.5 mức 3
                if ev_i == 7 and ch_num % 2 == 0:
                    importance = 3
                elif ev_i in (4, 5) or (ev_i == 7 and ch_num % 2 == 1):
                    importance = 2
                else:
                    importance = 1

                pinned = 1 if (ev_i == 7 and ch_num % 10 == 0) else 0
                ev_content = _to_nfc(
                    f"Diễn biến {ev_i + 1} chương {ch_num} tại {scene_locs[sc_i - 1]} về {kw}."
                )
                ev_cur = conn.execute(
                    "INSERT INTO story_event ("
                    "book_id, chapter_id, story_day, day_certainty, time_of_day, content, "
                    "character_ids, hidden_witness_ids, importance, deleted, scene_index, "
                    "kind, quote, chapter_version_id, importance_source, pinned, status"
                    ") VALUES (?, ?, ?, 'exact', ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, 'derived', ?, 'active')",
                    (
                        book_id,
                        chap_id,
                        scene_days[sc_i - 1],
                        "morning" if sc_i == 1 else "afternoon",
                        ev_content,
                        json.dumps(p_list),
                        json.dumps(hidden_list),
                        importance,
                        sc_i,
                        _EVENT_KINDS[(ch_num + ev_i) % len(_EVENT_KINDS)],
                        quote_str,
                        ver_id,
                        pinned,
                    ),
                )
                ev_id = int(ev_cur.lastrowid)
                chap_event_ids.append(ev_id)
                if importance == 3:
                    act_imp3_events.setdefault(act_id, []).append(ev_id)
                elif importance == 1 and pinned == 0:
                    low_events_pool.append((ev_id, ch_num))

            # Thỉnh thoảng cập nhật last_used_chapter_number cho một sự kiện mức 1 gần đây
            if ch_num >= 10 and ch_num % 3 == 0 and low_events_pool:
                target_ev_id, target_ch = low_events_pool[0]
                if 5 <= (ch_num - target_ch) <= 14:
                    conn.execute(
                        "UPDATE story_event SET last_used_chapter_number = ? WHERE id = ?",
                        (ch_num, target_ev_id),
                    )
                    low_events_pool.pop(0)
                else:
                    while low_events_pool and (ch_num - low_events_pool[0][1]) > 14:
                        low_events_pool.pop(0)

            # Gắn event_link cho các sự kiện mức 2/3 của chương vào mục đang mở
            if open_threads:
                pt_link = open_threads[(ch_num + 1) % len(open_threads)]
                conn.execute(
                    "INSERT INTO event_link (story_event_id, target_table, target_id, chapter_version_id, action) "
                    "VALUES (?, 'plot_thread', ?, ?, 'progress')",
                    (chap_event_ids[4], int(pt_link["id"]), ver_id),
                )
            if open_goals:
                g_link = open_goals[ch_num % len(open_goals)]
                conn.execute(
                    "INSERT INTO event_link (story_event_id, target_table, target_id, chapter_version_id, action) "
                    "VALUES (?, 'character_goal', ?, ?, 'progress')",
                    (chap_event_ids[5], int(g_link["id"]), ver_id),
                )
            if ch_num % 2 == 0 and open_debts:
                d_link = open_debts[(ch_num // 2) % len(open_debts)]
                conn.execute(
                    "INSERT INTO event_link (story_event_id, target_table, target_id, chapter_version_id, action) "
                    "VALUES (?, 'foreshadow', ?, ?, 'hint')",
                    (chap_event_ids[7], int(d_link["id"]), ver_id),
                )

            # Mở 3 state_row mới mỗi chương; từ chương 16 đóng dần 1 hoặc 2 hàng cũ
            for s_k in range(3):
                s_char = mains[(ch_num + s_k) % len(mains)]
                s_attr = _STATE_ATTRS_TRANSIENT[(ch_num + s_k) % len(_STATE_ATTRS_TRANSIENT)]
                s_quote = scene_quotes[0][s_k % len(scene_quotes[0])] if s_attr == "world_knowhow" else ""
                s_cur = conn.execute(
                    "INSERT INTO state_row ("
                    "book_id, subject_character_id, attr_key, value, quote, "
                    "valid_from_day, valid_to_day, from_chapter_number, to_chapter_number, "
                    "from_story_event_id, pinned, last_used_chapter_number, source, created_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, NULL, ?, NULL, ?, 0, ?, 'ai', ?)",
                    (
                        book_id,
                        int(s_char["id"]),
                        s_attr,
                        f"{s_char['name']}: cập nhật {s_attr} tại chương {ch_num}.",
                        s_quote,
                        d1,
                        ch_num,
                        chap_event_ids[s_k],
                        ch_num,
                        now_iso,
                    ),
                )
                open_state_ids.append({"id": int(s_cur.lastrowid), "from_chap": ch_num})

            if ch_num >= 16:
                close_count = 1 if (ch_num % 3 == 1) else 2
                for _ in range(close_count):
                    if open_state_ids and open_state_ids[0]["from_chap"] <= ch_num - 15:
                        old_s = open_state_ids.pop(0)
                        conn.execute(
                            "UPDATE state_row SET to_chapter_number = ?, valid_to_day = ? WHERE id = ?",
                            (ch_num, d2, old_s["id"]),
                        )

            if ch_num == 100:
                row_s100 = conn.execute(
                    "SELECT COUNT(*) FROM state_row "
                    "WHERE book_id = ? AND to_chapter_number IS NULL AND valid_to_day IS NULL",
                    (book_id,),
                ).fetchone()
                open_state_at_100 = int(row_s100[0])

            # Nhịp mở/đóng tuyến truyện trong hồi
            if pos_in_act in (2, 7, 12):
                pt_new = create_plot_thread(
                    conn,
                    book_id,
                    {
                        "title": f"Tuyến phụ H{act_idx + 1}-C{ch_num}",
                        "content": f"Điều tra nhánh phụ phát sinh ở chương {ch_num}.",
                        "status": "active",
                        "question": f"Đầu mối ở chương {ch_num} dẫn tới ai?",
                        "level": "sub",
                        "stakes": "medium",
                    },
                )
                conn.execute(
                    "UPDATE plot_thread SET opened_chapter_number = ? WHERE id = ?",
                    (ch_num, int(pt_new["id"])),
                )
                open_threads.append({**pt_new, "opened_chapter_number": ch_num})
                conn.execute(
                    "INSERT INTO event_link (story_event_id, target_table, target_id, chapter_version_id, action) "
                    "VALUES (?, 'plot_thread', ?, ?, 'open')",
                    (chap_event_ids[3], int(pt_new["id"]), ver_id),
                )

            if ch_num > _CHAPTERS_PER_ACT and pos_in_act in (5, 11, 15):
                sub_candidates = [t for t in open_threads if t.get("level") == "sub"]
                should_close = pos_in_act in (5, 11) or len(sub_candidates) >= 6
                if should_close and sub_candidates:
                    closing_t = sub_candidates[0]
                    open_threads.remove(closing_t)
                    update_plot_thread(
                        conn,
                        int(closing_t["id"]),
                        {"status": "done", "closed_chapter_number": ch_num},
                    )

            # Đổi tuyến main khi kết thúc arc
            if ch_num % (_CHAPTERS_PER_ACT * _ACTS_PER_ARC) == 0 and ch_num < chapters:
                main_candidates = [t for t in open_threads if t.get("level") == "main"]
                if main_candidates:
                    old_main_t = main_candidates[0]
                    open_threads.remove(old_main_t)
                    update_plot_thread(
                        conn,
                        int(old_main_t["id"]),
                        {"status": "done", "closed_chapter_number": ch_num},
                    )
                new_main_t = create_plot_thread(
                    conn,
                    book_id,
                    {
                        "title": f"Tuyến chính mới từ chương {ch_num + 1}",
                        "content": "Mở rộng điều tra sang cấp lãnh đạo cũ của dự án.",
                        "status": "active",
                        "question": "Ai đứng sau chỉ đạo việc tiêu hủy chứng từ?",
                        "level": "main",
                        "stakes": "high",
                    },
                )
                conn.execute(
                    "UPDATE plot_thread SET opened_chapter_number = ? WHERE id = ?",
                    (ch_num, int(new_main_t["id"])),
                )
                open_threads.append({**new_main_t, "opened_chapter_number": ch_num})

            # Nhịp mở/chạm/đóng nợ truyện trong hồi
            if pos_in_act in (1, 4, 8, 12):
                is_major = pos_in_act == 1
                is_consequence = pos_in_act == 8
                fs_kind = "consequence" if is_consequence else ("question" if is_major else "setup")
                due_offset = 16 if is_consequence else 35
                fs_new = create_foreshadow(
                    conn,
                    book_id,
                    {
                        "content": f"Chi tiết nghi vấn được cài tại chương {ch_num} ở {scene_locs[0]}.",
                        "label": f"Manh mối Ch.{ch_num}",
                        "kind": fs_kind,
                        "weight": "major" if is_major else "minor",
                        "long_running": 0,
                        "status": "open",
                        "planted_chapter_number": ch_num,
                        "holder_character_id": int(main_b["id"]),
                        "payoff_plan": f"Làm rõ trong vòng hai hồi sau chương {ch_num}.",
                        "key_terms": [_RECALL_KEYWORDS[ch_num % len(_RECALL_KEYWORDS)]],
                        "earliest_chapter_number": ch_num + 4,
                        "due_by_chapter_number": ch_num + due_offset,
                    },
                )
                open_debts.append(fs_new)
                conn.execute(
                    "INSERT INTO foreshadow_event ("
                    "foreshadow_id, chapter_id, chapter_version_id, action, quote, "
                    "plant_mode, payoff_mode, source, created_at"
                    ") VALUES (?, ?, ?, 'plant', ?, 'passing_detail', NULL, 'ai', ?)",
                    (int(fs_new["id"]), chap_id, ver_id, scene_quotes[0][0], now_iso),
                )
                conn.execute(
                    "INSERT INTO event_link (story_event_id, target_table, target_id, chapter_version_id, action) "
                    "VALUES (?, 'foreshadow', ?, ?, 'plant')",
                    (chap_event_ids[0], int(fs_new["id"]), ver_id),
                )

            if pos_in_act in (6, 10, 14) and open_debts:
                touch_d = open_debts[(ch_num + pos_in_act) % len(open_debts)]
                conn.execute(
                    "INSERT INTO foreshadow_event ("
                    "foreshadow_id, chapter_id, chapter_version_id, action, quote, "
                    "plant_mode, payoff_mode, source, created_at"
                    ") VALUES (?, ?, ?, 'hint', ?, NULL, NULL, 'ai', ?)",
                    (int(touch_d["id"]), chap_id, ver_id, scene_quotes[1][0], now_iso),
                )

            if ch_num > _CHAPTERS_PER_ACT and pos_in_act in (5, 9, 13, 15) and len(open_debts) > 5:
                eligible = [
                    d
                    for d in open_debts
                    if int(d.get("planted_chapter_number") or 1) <= ch_num - 10
                    and int(d.get("long_running") or 0) == 0
                ]
                if eligible:
                    res_d = eligible[0]
                    open_debts.remove(res_d)
                    new_st = "dropped" if (pos_in_act == 15 and act_idx % 2 == 1 and res_d.get("weight") == "minor") else "resolved"
                    update_foreshadow(
                        conn,
                        int(res_d["id"]),
                        {"status": new_st, "resolved_chapter_number": ch_num},
                    )
                    if new_st == "resolved":
                        conn.execute(
                            "INSERT INTO foreshadow_event ("
                            "foreshadow_id, chapter_id, chapter_version_id, action, quote, "
                            "plant_mode, payoff_mode, source, created_at"
                            ") VALUES (?, ?, ?, 'payoff', ?, NULL, 'evidence', 'ai', ?)",
                            (int(res_d["id"]), chap_id, ver_id, scene_quotes[1][1], now_iso),
                        )

            # Nhịp mở/đóng mục tiêu (mở 6/hồi, đóng 5/hồi từ hồi 2)
            if pos_in_act in (2, 4, 6, 9, 11, 13):
                g_char = mains[pos_in_act % len(mains)] if pos_in_act in (2, 6, 11) else sup_a
                g_new = create_character_goal(
                    conn,
                    int(g_char["id"]),
                    {
                        "content": f"Hoàn tất kiểm tra đầu mối phát sinh tại chương {ch_num}.",
                        "status": "active",
                        "opened_chapter_number": ch_num,
                        "source": "ai",
                    },
                )
                open_goals.append(g_new)
                conn.execute(
                    "INSERT INTO event_link (story_event_id, target_table, target_id, chapter_version_id, action) "
                    "VALUES (?, 'character_goal', ?, ?, 'open')",
                    (chap_event_ids[2], int(g_new["id"]), ver_id),
                )

            if ch_num > _CHAPTERS_PER_ACT and pos_in_act in (3, 5, 8, 12, 14) and len(open_goals) > 6:
                old_g = open_goals.pop(0)
                g_status = ("achieved", "failed", "abandoned")[ch_num % 3]
                conn.execute(
                    "UPDATE character_goal SET status = ?, closed_chapter_number = ? WHERE id = ?",
                    (g_status, ch_num, int(old_g["id"])),
                )

            # Nhịp mở/lộ sự thật theo dõi (mở 2/hồi, lộ 1–2/hồi từ hồi 2)
            if pos_in_act in (3, 10):
                sf_new = create_story_fact(
                    conn,
                    book_id,
                    {
                        "label": f"Sự thật H{act_idx + 1}-C{ch_num}",
                        "content": f"Bản ghi gốc ở chương {ch_num} cho thấy chứng từ được chuyển sớm hơn một ngày.",
                        "is_secret": 1,
                        "author_only": 0,
                        "common_knowledge": 0,
                    },
                )
                set_character_knowledge(
                    conn,
                    int(sf_new["id"]),
                    int(main_b["id"]),
                    {
                        "status": "knows",
                        "how": "witnessed",
                        "since_day": d1,
                        "source_story_event_id": chap_event_ids[1],
                    },
                )
                set_character_knowledge(
                    conn,
                    int(sf_new["id"]),
                    int(main_a["id"]),
                    {"status": "suspects", "how": "inferred", "since_day": d1},
                )
                secret_facts.append(sf_new)
                conn.execute(
                    "INSERT INTO event_link (story_event_id, target_table, target_id, chapter_version_id, action) "
                    "VALUES (?, 'story_fact', ?, ?, 'plant')",
                    (chap_event_ids[1], int(sf_new["id"]), ver_id),
                )

            if ch_num > _CHAPTERS_PER_ACT and (
                pos_in_act == 14 or (pos_in_act == 7 and act_idx % 3 == 1)
            ) and len(secret_facts) > 3:
                old_sf = secret_facts.pop(0)
                conn.execute(
                    "UPDATE story_fact SET common_knowledge = 1, reader_knows_from_chapter_number = ? "
                    "WHERE id = ?",
                    (ch_num, int(old_sf["id"])),
                )

            chap_meta = {
                "chapter_id": chap_id,
                "number": ch_num,
                "summarized_chapter_version_id": ver_id,
                "summary_sha256": _summary_sha256(chap_summary),
            }
            act_chapters_meta.setdefault(act_id, []).append(chap_meta)
            all_chapters_meta.append(chap_meta)

            # Kết thúc hồi (đủ 15 chương): đóng hồi và ghi consolidation cho hồi
            if pos_in_act == _CHAPTERS_PER_ACT:
                imp3_refs = ", ".join(f"[E-{eid}]" for eid in act_imp3_events.get(act_id, []))
                act_summary_txt = _to_nfc(
                    f"Tóm tắt Hồi {act_idx + 1}: Nhóm nhân vật chính hoàn tất chuỗi đối chiếu tại các địa điểm liên quan "
                    f"và thu hẹp nghi vấn về nhóm quản lý cũ. Các sự kiện then chốt gồm: {imp3_refs or 'không có'}."
                )
                conn.execute(
                    "UPDATE plot_unit SET summary = ? WHERE id = ?",
                    (act_summary_txt, act_id),
                )
                close_plot_unit(conn, act_id)

                input_obj = {
                    "chapters": [
                        {
                            "chapter_id": item["chapter_id"],
                            "summarized_chapter_version_id": item["summarized_chapter_version_id"],
                            "summary_sha256": item["summary_sha256"],
                        }
                        for item in act_chapters_meta.get(act_id, [])
                    ]
                }
                cons_cur = conn.execute(
                    "INSERT INTO consolidation ("
                    "book_id, plot_unit_id, level, before_json, after_json, input_json, undone, created_at"
                    ") VALUES (?, ?, 'act', ?, ?, ?, 0, ?)",
                    (
                        book_id,
                        act_id,
                        json.dumps({"plot_unit": {str(act_id): {"summary": ""}}}, ensure_ascii=False),
                        json.dumps({"plot_unit": {str(act_id): {"summary": act_summary_txt}}}, ensure_ascii=False),
                        json.dumps(input_obj, ensure_ascii=False),
                        now_iso,
                    ),
                )
                act_cons_ids_by_arc.setdefault(arc_id, []).append(int(cons_cur.lastrowid))

                # Cập nhật summary_so_far của arc
                arc_so_far = _to_nfc(
                    f"Arc tới nay (qua Hồi {act_idx + 1}): Các manh mối từ chương 1 tới chương {ch_num} "
                    f"đã ghép lại thành bức tranh tương đối rõ về đường đi của chứng từ cũ."
                )
                conn.execute(
                    "UPDATE plot_unit SET summary_so_far = ? WHERE id = ?",
                    (arc_so_far, arc_id),
                )

                # Nếu là hồi cuối của arc (mỗi 5 hồi): đóng arc và ghi consolidation level='arc'
                if (act_idx + 1) % _ACTS_PER_ARC == 0:
                    arc_summary_txt = _to_nfc(
                        f"Tóm tắt phần {(act_idx + 1) // _ACTS_PER_ARC}: Khép lại năm hồi đầu mối của giai đoạn này "
                        f"tới chương {ch_num}, mở đường cho các cuộc đối chất kế tiếp."
                    )
                    book_so_far_txt = _to_nfc(
                        f"Toàn truyện tới chương {ch_num}: Nhóm Minh Quân đã đi qua {(act_idx + 1) // _ACTS_PER_ARC} "
                        f"giai đoạn điều tra và nắm trong tay phần lớn hồ sơ đối chiếu."
                    )
                    conn.execute(
                        "UPDATE plot_unit SET summary = ? WHERE id = ?",
                        (arc_summary_txt, arc_id),
                    )
                    conn.execute(
                        "UPDATE book SET summary_so_far = ? WHERE id = ?",
                        (book_so_far_txt, book_id),
                    )
                    close_plot_unit(conn, arc_id)
                    conn.execute(
                        "INSERT INTO consolidation ("
                        "book_id, plot_unit_id, level, before_json, after_json, input_json, undone, created_at"
                        ") VALUES (?, ?, 'arc', ?, ?, ?, 0, ?)",
                        (
                            book_id,
                            arc_id,
                            json.dumps({"plot_unit": {str(arc_id): {"summary": ""}}}, ensure_ascii=False),
                            json.dumps({"plot_unit": {str(arc_id): {"summary": arc_summary_txt}}}, ensure_ascii=False),
                            json.dumps({"act_consolidation_ids": act_cons_ids_by_arc.get(arc_id, [])}, ensure_ascii=False),
                            now_iso,
                        ),
                    )

                conn.commit()

        # Chương kế (chapters + 1) kèm dàn ý đã duyệt và chapter_context
        next_ch_num = chapters + 1
        next_act_id = int(acts[-1]["id"])
        next_arc_id = int(acts[-1]["parent_id"])
        conn.execute(
            "UPDATE plot_unit SET status = 'active' WHERE id IN (?, ?) AND status = 'planned'",
            (next_arc_id, next_act_id),
        )
        cur_next = conn.execute(
            "INSERT INTO chapter (book_id, number, title, plot_unit_id, deleted) "
            "VALUES (?, ?, ?, ?, 0)",
            (book_id, next_ch_num, f"Chương {next_ch_num}", next_act_id),
        )
        next_ch_id = int(cur_next.lastrowid)
        conn.execute(
            "INSERT INTO chapter_context (chapter_id, location, present_character_ids, tone, story_layer) "
            "VALUES (?, ?, ?, 'private', 'main')",
            (
                next_ch_id,
                _LOCATIONS[0],
                json.dumps(
                    [
                        int(mains[0]["id"]),
                        int(mains[1]["id"]),
                        int(mains[2]["id"]),
                        int(mains[3]["id"]),
                        int(mains[4]["id"]),
                        int(supports[0]["id"]),
                    ]
                ),
            ),
        )

        outline_next = _build_chapter_201_outline(
            mains=mains,
            supports=supports,
            open_threads=open_threads,
            open_debts=open_debts,
            secret_facts=secret_facts,
        )
        known_ids = (
            {f"C-{int(r[0])}" for r in conn.execute("SELECT id FROM character WHERE book_id = ? AND deleted = 0", (book_id,)).fetchall()}
            | {f"T-{int(t['id'])}" for t in open_threads}
            | {f"D-{int(d['id'])}" for d in open_debts}
            | {f"F-{int(r[0])}" for r in conn.execute("SELECT id FROM story_fact WHERE book_id = ? AND deleted = 0", (book_id,)).fetchall()}
        )
        outline_errs = check_outline(outline_next, known_ids)
        ledger_errs = _check_outline_ledger(conn, next_ch_id, outline_next)
        if outline_errs or ledger_errs:
            raise RuntimeError(
                f"Dàn ý chương {next_ch_num} không hợp lệ: {outline_errs + ledger_errs}"
            )

        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, brief_json, brief_text, approved_at, created_at) "
            "VALUES (?, ?, NULL, NULL, ?, ?)",
            (
                next_ch_id,
                json.dumps(outline_next, ensure_ascii=False),
                now_iso,
                now_iso,
            ),
        )
        conn.commit()

        # Nạp FTS5 và tính trạng thái nhớ theo luật 7.12
        rebuild_memory_fts(conn, book_id)
        refresh_story_event_status(conn, book_id)
        conn.commit()
        return book_id
    finally:
        conn.close()


def _count_event_status_at_milestone(
    conn: sqlite3.Connection,
    book_id: int,
    milestone: int,
    retire_after: int,
) -> dict[str, int]:
    """Tính số sự kiện theo active/digested/retired tại mốc chương milestone."""
    # Các mục đang mở tại thời điểm vừa kết thúc chương milestone
    open_goal_ids = {
        int(r[0])
        for r in conn.execute(
            "SELECT cg.id FROM character_goal cg "
            "JOIN character c ON c.id = cg.character_id "
            "WHERE c.book_id = ? "
            "AND (cg.opened_chapter_number IS NULL OR cg.opened_chapter_number <= ?) "
            "AND ((cg.closed_chapter_number IS NOT NULL AND cg.closed_chapter_number > ?) "
            "     OR (cg.closed_chapter_number IS NULL AND cg.status = 'active'))",
            (book_id, milestone, milestone),
        ).fetchall()
    }
    open_thread_ids = {
        int(r[0])
        for r in conn.execute(
            "SELECT id FROM plot_thread "
            "WHERE book_id = ? AND deleted = 0 "
            "AND (opened_chapter_number IS NULL OR opened_chapter_number <= ?) "
            "AND ((closed_chapter_number IS NOT NULL AND closed_chapter_number > ?) "
            "     OR (closed_chapter_number IS NULL AND status IN ('planned', 'active')))",
            (book_id, milestone, milestone),
        ).fetchall()
    }
    open_debt_ids = {
        int(r[0])
        for r in conn.execute(
            "SELECT id FROM foreshadow "
            "WHERE book_id = ? AND deleted = 0 "
            "AND (planted_chapter_number IS NULL OR planted_chapter_number <= ?) "
            "AND ((resolved_chapter_number IS NOT NULL AND resolved_chapter_number > ?) "
            "     OR (resolved_chapter_number IS NULL AND status IN ('open', 'partially')))",
            (book_id, milestone, milestone),
        ).fetchall()
    }
    open_fact_ids = {
        int(r[0])
        for r in conn.execute(
            "SELECT id FROM story_fact "
            "WHERE book_id = ? AND deleted = 0 AND is_secret = 1 "
            "AND (reader_knows_from_chapter_number IS NULL OR reader_knows_from_chapter_number > ?)",
            (book_id, milestone),
        ).fetchall()
    }

    open_linked_ids: set[int] = set()
    for ev_id, tbl, tid in conn.execute(
        "SELECT el.story_event_id, el.target_table, el.target_id "
        "FROM event_link el "
        "JOIN story_event se ON se.id = el.story_event_id "
        "JOIN chapter c ON c.id = se.chapter_id "
        "WHERE se.book_id = ? AND se.deleted = 0 AND c.deleted = 0 AND c.number <= ?",
        (book_id, milestone),
    ).fetchall():
        t_id = int(tid)
        if (
            (tbl == "character_goal" and t_id in open_goal_ids)
            or (tbl == "plot_thread" and t_id in open_thread_ids)
            or (tbl == "foreshadow" and t_id in open_debt_ids)
            or (tbl == "story_fact" and t_id in open_fact_ids)
        ):
            open_linked_ids.add(int(ev_id))

    digested_act_ids = {
        int(r[0])
        for r in conn.execute(
            "SELECT pu.id FROM plot_unit pu "
            "WHERE pu.book_id = ? AND pu.level = 'act' AND pu.status = 'closed' "
            "AND EXISTS (SELECT 1 FROM consolidation cons WHERE cons.plot_unit_id = pu.id AND cons.undone = 0) "
            "AND (SELECT MAX(c.number) FROM chapter c WHERE c.plot_unit_id = pu.id AND c.deleted = 0) <= ?",
            (book_id, milestone),
        ).fetchall()
    }

    counts = {"active": 0, "digested": 0, "retired": 0, "total": 0}
    rows = conn.execute(
        "SELECT se.id, se.pinned, se.importance, se.last_used_chapter_number, c.number, c.plot_unit_id "
        "FROM story_event se "
        "JOIN chapter c ON c.id = se.chapter_id "
        "WHERE se.book_id = ? AND se.deleted = 0 AND c.deleted = 0 AND c.number <= ?",
        (book_id, milestone),
    ).fetchall()
    for ev_id, pinned, importance, last_used, ch_num, act_id in rows:
        ev_id_i = int(ev_id)
        counts["total"] += 1
        if int(pinned or 0) == 1 or ev_id_i in open_linked_ids:
            counts["active"] += 1
            continue
        effective_last_used = (
            int(last_used) if (last_used is not None and int(last_used) <= milestone) else None
        )
        eff_milestone = effective_last_used if effective_last_used is not None else int(ch_num)
        if int(importance) == 1 and (milestone - eff_milestone) >= retire_after:
            counts["retired"] += 1
        elif act_id is not None and int(act_id) in digested_act_ids:
            counts["digested"] += 1
        else:
            counts["active"] += 1
    return counts


def _split_markdown_blocks(prompt_text: str) -> list[dict[str, Any]]:
    """Tách văn bản prompt theo tiêu đề ## để thống kê ký tự từng khối chính."""
    blocks: list[dict[str, Any]] = []
    current_title = "role_prompt_head"
    current_lines: list[str] = []
    for line in prompt_text.splitlines():
        if line.startswith("## "):
            if current_lines:
                content = "\n".join(current_lines).strip()
                if content:
                    blocks.append({"name": current_title, "chars": len(content)})
            current_title = line[3:].strip()
            current_lines = [line]
        else:
            current_lines.append(line)
    if current_lines:
        content = "\n".join(current_lines).strip()
        if content:
            blocks.append({"name": current_title, "chars": len(content)})
    return blocks


def _split_draft_blocks(prompt_text: str) -> list[dict[str, Any]]:
    """Tách văn bản prompt của vai draft theo đúng 10 khối đầu vào."""
    blocks: list[dict[str, Any]] = []
    current_title = "role_prompt"
    current_lines: list[str] = []

    def _flush() -> None:
        if current_lines:
            content = "\n".join(current_lines).strip()
            if content:
                blocks.append({"name": current_title, "chars": len(content)})

    for line in prompt_text.splitlines():
        new_title: str | None = None
        if line.startswith("## "):
            new_title = line[3:].strip()
        elif line == "CÁCH VIẾT":
            new_title = "Lõi văn phong"
        elif line == "CHƯƠNG TRƯỚC":
            new_title = "CHƯƠNG TRƯỚC"
        elif line == "BẢN GIAO":
            new_title = "Bản giao"
        elif line.startswith("DÀN Ý CHƯƠNG "):
            new_title = "Dàn ý"
        elif line.startswith("Viết chương ") and "chỉ trả về nội dung chương" in line.lower():
            new_title = "Câu nhiệm vụ"

        if new_title is not None:
            _flush()
            current_title = new_title
            current_lines = [line]
        else:
            current_lines.append(line)
    _flush()
    return blocks


def measure_fake_book(
    database_path: Path | str,
    book_id: int,
) -> dict[str, Any]:
    """Đo các chỉ số quy mô của một sách giả đã sinh trong DB."""
    db_path = _validate_existing_db_path(database_path)
    db_size_bytes = db_path.stat().st_size

    conn = open_database(db_path)
    try:
        preset = get_effective_preset(conn, book_id)
        retire_after = int(preset["event_retire_after_chapters"])

        written_row = conn.execute(
            "SELECT COUNT(*), MAX(number) FROM chapter "
            "WHERE book_id = ? AND deleted = 0 AND current_chapter_version_id IS NOT NULL",
            (book_id,),
        ).fetchone()
        written_count = int(written_row[0])
        max_written_num = int(written_row[1]) if written_row[1] is not None else 0

        last_written = conn.execute(
            "SELECT id, number FROM chapter "
            "WHERE book_id = ? AND deleted = 0 AND current_chapter_version_id IS NOT NULL "
            "ORDER BY number DESC LIMIT 1",
            (book_id,),
        ).fetchone()
        planned_chap = conn.execute(
            "SELECT c.id, c.number, c.plot_unit_id FROM chapter c "
            "JOIN chapter_plan cp ON cp.chapter_id = c.id "
            "WHERE c.book_id = ? AND c.deleted = 0 AND cp.approved_at IS NOT NULL "
            "ORDER BY c.number DESC LIMIT 1",
            (book_id,),
        ).fetchone()
        if last_written is None or planned_chap is None:
            raise ValueError("Sách chưa đủ chương đã viết hoặc chương kế có dàn ý đã duyệt.")

        ch_written_id = int(last_written[0])
        ch_written_num = int(last_written[1])
        ch_plan_id = int(planned_chap[0])
        ch_plan_num = int(planned_chap[1])
        current_act_id = int(planned_chap[2])

        plan = get_chapter_plan(conn, ch_plan_id)
        assert plan is not None and isinstance(plan["outline_json"], dict)
        outline_next = plan["outline_json"]

        act_count = int(
            conn.execute(
                "SELECT COUNT(*) FROM plot_unit WHERE book_id = ? AND level = 'act'",
                (book_id,),
            ).fetchone()[0]
        )
        arc_count = int(
            conn.execute(
                "SELECT COUNT(*) FROM plot_unit WHERE book_id = ? AND level = 'arc'",
                (book_id,),
            ).fetchone()[0]
        )
        char_counts_rows = conn.execute(
            "SELECT tier, COUNT(*) FROM character WHERE book_id = ? AND deleted = 0 GROUP BY tier",
            (book_id,),
        ).fetchall()
        char_counts = {"main": 0, "support": 0, "extra": 0, "total": 0}
        for tier_val, cnt in char_counts_rows:
            t_key = str(tier_val)
            if t_key in char_counts:
                char_counts[t_key] = int(cnt)
            char_counts["total"] += int(cnt)

        story_event_total = int(
            conn.execute(
                "SELECT COUNT(*) FROM story_event WHERE book_id = ? AND deleted = 0",
                (book_id,),
            ).fetchone()[0]
        )
        open_state_rows = int(
            conn.execute(
                "SELECT COUNT(*) FROM state_row "
                "WHERE book_id = ? AND to_chapter_number IS NULL AND valid_to_day IS NULL",
                (book_id,),
            ).fetchone()[0]
        )
        open_state_at_100 = int(
            conn.execute(
                "SELECT COUNT(*) FROM state_row "
                "WHERE book_id = ? AND from_chapter_number <= 100 "
                "AND (to_chapter_number IS NULL OR to_chapter_number > 100)",
                (book_id,),
            ).fetchone()[0]
        )

        # Mốc sự kiện theo status
        milestones = [m for m in (50, 100, 150, 200) if m <= max_written_num]
        if max_written_num not in milestones and max_written_num > 0:
            milestones.append(max_written_num)
        event_status_milestones: dict[int, dict[str, int]] = {}
        for m in milestones:
            if m == max_written_num:
                actual_rows = conn.execute(
                    "SELECT status, COUNT(*) FROM story_event "
                    "WHERE book_id = ? AND deleted = 0 GROUP BY status",
                    (book_id,),
                ).fetchall()
                m_counts = {"active": 0, "digested": 0, "retired": 0, "total": 0}
                for st_val, cnt in actual_rows:
                    m_counts[str(st_val)] = int(cnt)
                    m_counts["total"] += int(cnt)
                event_status_milestones[m] = m_counts
            else:
                event_status_milestones[m] = _count_event_status_at_milestone(
                    conn, book_id, m, retire_after
                )

        # Đo thời gian gather_candidates (chạy nhiều lần, lấy max)
        cand_timings: list[float] = []
        last_cand_result: dict[str, Any] = {}
        for _ in range(_CANDIDATE_BENCHMARK_RUNS):
            t0 = time.perf_counter()
            last_cand_result = gather_candidates(conn, ch_plan_id, outline_next, preset)
            cand_timings.append(time.perf_counter() - t0)

        cand_budget = int(preset["candidate_caps"]["total_chars"])
        lines_by_path = {
            k: len(v) for k, v in (last_cand_result.get("lines_by_path") or {}).items()
        }
        candidates_benchmark = {
            "runs": _CANDIDATE_BENCHMARK_RUNS,
            "max_seconds": round(max(cand_timings), 4),
            "min_seconds": round(min(cand_timings), 4),
            "chars": len(str(last_cand_result.get("text") or "")),
            "budget_chars": cand_budget,
            "over_budget": bool(last_cand_result.get("over_budget")),
            "lines_by_path": lines_by_path,
        }

        budgets = preset.get("context_budget_chars") or DEFAULT_CONTEXT_BUDGET_CHARS
        roles: dict[str, Any] = {}

        # 1. outline (chương 201)
        outline_md, _ = load_prompt_file("outline.md")
        outline_header = build_role_prompt("outline", [outline_md], preset)
        outline_budget = int(budgets.get("outline", DEFAULT_CONTEXT_BUDGET_CHARS["outline"]))
        pack_budget = max(1, outline_budget - len(outline_header) - 2)
        outline_pack = build_context_pack(
            conn, ch_plan_id, "outline", budget_chars=pack_budget
        )
        outline_prompt = build_role_prompt("outline", [outline_md, outline_pack["text"]], preset)
        outline_blocks = [{"name": "role_prompt", "chars": len(outline_header)}] + [
            {"name": str(sec["section"]), "chars": int(sec["chars"])}
            for sec in (outline_pack.get("sections") or [])
        ]
        roles["outline"] = {
            "target_chapter_number": ch_plan_num,
            "total_chars": len(outline_prompt),
            "budget_chars": outline_budget,
            "over_budget": bool(outline_pack.get("over_budget")) or len(outline_prompt) > outline_budget,
            "blocks": outline_blocks,
        }

        # 2. brief (chương 201)
        brief_prompt = build_brief_prompt(conn, ch_plan_id, preset)
        brief_budget = int(budgets.get("brief", DEFAULT_CONTEXT_BUDGET_CHARS["brief"]))
        roles["brief"] = {
            "target_chapter_number": ch_plan_num,
            "total_chars": len(brief_prompt),
            "budget_chars": brief_budget,
            "over_budget": len(brief_prompt) > brief_budget,
            "candidates_chars": candidates_benchmark["chars"],
            "candidates_over_budget": candidates_benchmark["over_budget"],
            "blocks": _split_markdown_blocks(brief_prompt),
        }

        # 3. draft (chương 201, chế độ lối lùi)
        draft_prompt = build_draft_prompt(conn, ch_plan_id, outline_next, preset)
        draft_budget = int(budgets.get("draft", DEFAULT_CONTEXT_BUDGET_CHARS["draft"]))
        roles["draft"] = {
            "target_chapter_number": ch_plan_num,
            "mode": "fallback",
            "total_chars": len(draft_prompt),
            "budget_chars": draft_budget,
            "design_budget_chars": 110000,
            "over_budget": len(draft_prompt) > draft_budget,
            "blocks": _split_draft_blocks(draft_prompt),
        }

        # 4. summarize (dùng thân chương 200)
        summarize_prompt = build_summarize_prompt(conn, ch_written_id, preset)
        summarize_budget = int(budgets.get("summarize", DEFAULT_CONTEXT_BUDGET_CHARS["summarize"]))
        roles["summarize"] = {
            "target_chapter_number": ch_written_num,
            "total_chars": len(summarize_prompt),
            "budget_chars": summarize_budget,
            "over_budget": len(summarize_prompt) > summarize_budget,
            "blocks": _split_markdown_blocks(summarize_prompt),
        }

        # 5. update_state (dùng thân chương 200)
        update_state_prompt = build_update_state_prompt(conn, ch_written_id, preset)
        update_state_budget = int(
            budgets.get("update_state", DEFAULT_CONTEXT_BUDGET_CHARS["update_state"])
        )
        roles["update_state"] = {
            "target_chapter_number": ch_written_num,
            "total_chars": len(update_state_prompt),
            "budget_chars": update_state_budget,
            "over_budget": len(update_state_prompt) > update_state_budget,
            "blocks": _split_markdown_blocks(update_state_prompt),
        }

        # 6. plan_unit (cấp hồi, hồi hiện tại)
        plan_unit_budget = int(
            budgets.get("plan_unit", DEFAULT_CONTEXT_BUDGET_CHARS["plan_unit"])
        )
        try:
            plan_unit_prompt = build_plan_unit_prompt(conn, current_act_id, preset)
            roles["plan_unit"] = {
                "target_plot_unit_id": current_act_id,
                "total_chars": len(plan_unit_prompt),
                "budget_chars": plan_unit_budget,
                "over_budget": len(plan_unit_prompt) > plan_unit_budget,
                "blocks": _split_markdown_blocks(plan_unit_prompt),
            }
        except ValueError as err:
            roles["plan_unit"] = {
                "target_plot_unit_id": current_act_id,
                "total_chars": 0,
                "budget_chars": plan_unit_budget,
                "over_budget": True,
                "blocks": [],
                "error": str(err),
            }

        # 7. consolidate (hồi vừa đóng gần nhất)
        closed_act_row = conn.execute(
            "SELECT id FROM plot_unit "
            "WHERE book_id = ? AND level = 'act' AND status = 'closed' "
            "ORDER BY id DESC LIMIT 1",
            (book_id,),
        ).fetchone()
        consolidate_budget = int(
            budgets.get("consolidate", DEFAULT_CONTEXT_BUDGET_CHARS["consolidate"])
        )
        if closed_act_row is not None:
            closed_act_id = int(closed_act_row[0])
            try:
                consolidate_prompt = build_consolidate_prompt(conn, closed_act_id, preset)
                roles["consolidate"] = {
                    "target_plot_unit_id": closed_act_id,
                    "total_chars": len(consolidate_prompt),
                    "budget_chars": consolidate_budget,
                    "over_budget": len(consolidate_prompt) > consolidate_budget,
                    "blocks": _split_markdown_blocks(consolidate_prompt),
                }
            except ValueError as err:
                roles["consolidate"] = {
                    "target_plot_unit_id": closed_act_id,
                    "total_chars": 0,
                    "budget_chars": consolidate_budget,
                    "over_budget": True,
                    "blocks": [],
                    "error": str(err),
                }
        else:
            roles["consolidate"] = {
                "target_plot_unit_id": None,
                "total_chars": 0,
                "budget_chars": consolidate_budget,
                "over_budget": False,
                "blocks": [],
                "error": "Chưa có hồi nào đóng để đo consolidate.",
            }

        return {
            "book_id": book_id,
            "database_path": str(db_path),
            "database_size_bytes": db_size_bytes,
            "database_size_mb": round(db_size_bytes / (1024 * 1024), 2),
            "chapter_count": written_count,
            "planned_chapter_number": ch_plan_num,
            "act_count": act_count,
            "arc_count": arc_count,
            "character_counts": char_counts,
            "story_event_total": story_event_total,
            "open_state_rows_at_100": open_state_at_100,
            "open_state_rows": open_state_rows,
            "event_status_milestones": event_status_milestones,
            "candidates_benchmark": candidates_benchmark,
            "roles": roles,
        }
    finally:
        conn.close()


def _format_report_table(metrics: dict[str, Any]) -> str:
    """Định dạng kết quả đo quy mô thành bảng văn bản dễ đọc."""
    lines: list[str] = [
        f"=== BẢNG SỐ ĐO QUY MÔ (book_id={metrics['book_id']}) ===",
        f"DB: {metrics['database_path']} ({metrics['database_size_mb']} MB / {metrics['database_size_bytes']:,} bytes)",
        (
            f"Quy mô: {metrics['chapter_count']} chương đã viết (+ chương {metrics['planned_chapter_number']} đã duyệt dàn ý), "
            f"{metrics['act_count']} hồi, {metrics['arc_count']} arc, "
            f"{metrics['story_event_total']} sự kiện, "
            f"nhân vật: {metrics['character_counts']['main']} chính / "
            f"{metrics['character_counts']['support']} phụ / "
            f"{metrics['character_counts']['extra']} thoáng qua"
        ),
        (
            f"Hàng trạng thái đang mở: mốc 100 = {metrics['open_state_rows_at_100']}, "
            f"cuối sách = {metrics['open_state_rows']}"
        ),
        "",
        "1) Trạng thái sự kiện theo mốc chương:",
        "| Mốc | active | digested | retired | Tổng |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for m_num, m_val in sorted(metrics["event_status_milestones"].items()):
        lines.append(
            f"| {m_num} | {m_val['active']} | {m_val['digested']} | {m_val['retired']} | {m_val['total']} |"
        )

    cb = metrics["candidates_benchmark"]
    lines.extend(
        [
            "",
            (
                f"2) Gom ứng viên (gather_candidates) cho chương {metrics['planned_chapter_number']}: "
                f"max={cb['max_seconds']:.4f}s, min={cb['min_seconds']:.4f}s ({cb['runs']} lần), "
                f"cỡ chữ={cb['chars']:,}/{cb['budget_chars']:,}, over_budget={cb['over_budget']}"
            ),
            f"   Số dòng theo đường: {cb['lines_by_path']}",
            "",
            "3) Cỡ chữ từng vai AI:",
            "| Vai | Chương/Hồi | Ký tự | Trần (mã) | Vượt trần | Khối chính lớn nhất |",
            "| --- | --- | ---: | ---: | --- | --- |",
        ]
    )
    for role_name, info in metrics["roles"].items():
        target = (
            f"Ch.{info['target_chapter_number']}"
            if "target_chapter_number" in info
            else f"Unit #{info.get('target_plot_unit_id')}"
        )
        blocks_sorted = sorted(info.get("blocks") or [], key=lambda b: -int(b["chars"]))
        top_blocks = ", ".join(
            f"{b['name']} ({b['chars']:,})" for b in blocks_sorted[:3]
        )
        lines.append(
            f"| {role_name} | {target} | {info['total_chars']:,} | {info['budget_chars']:,} | "
            f"{info['over_budget']} | {top_blocks} |"
        )
    return "\n".join(lines)


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m experiments.fake_book",
        description="Sinh sách giả tất định và đo quy mô bộ nhớ/ngân sách vai AI.",
    )
    parser.add_argument(
        "--database",
        required=True,
        help="Đường dẫn file SQLite mới (chưa tồn tại, không nằm trong data/).",
    )
    parser.add_argument(
        "--chapters",
        type=int,
        default=200,
        help="Số chương cần sinh (mặc định 200).",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=7,
        help="Hạt giống ngẫu nhiên tất định (mặc định 7).",
    )
    return parser


def _main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdio()
    parser = _build_arg_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return int(code) if isinstance(code, int) else 1

    try:
        t0 = time.perf_counter()
        book_id = build_fake_book(args.database, chapters=args.chapters, seed=args.seed)
        gen_s = time.perf_counter() - t0
        metrics = measure_fake_book(args.database, book_id)
    except Exception as err:
        print(f"Lỗi: {err}", file=sys.stderr)
        return 1

    print(f"Đã sinh sách giả trong {gen_s:.2f}s.")
    print(_format_report_table(metrics))
    return 0


if __name__ == "__main__":
    sys.exit(_main())
