"""Tiện ích dòng thời gian truyện: nhãn ngày tương đối, hàm lịch và phát hiện ngày lùi."""

import calendar
from datetime import date, timedelta
import json
import re
import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error
from app.storage import get_book
from app.world.chapter_context import get_chapter_context
from app.world.setting_profile import get_setting_profile, is_parallel_scene

_WEEKDAY_NAMES: tuple[str, ...] = (
    "thứ Hai",
    "thứ Ba",
    "thứ Tư",
    "thứ Năm",
    "thứ Sáu",
    "thứ Bảy",
    "Chủ nhật",
)

_TODAY_TOD_LABELS: dict[str, str] = {
    "morning": "sáng nay",
    "noon": "trưa nay",
    "afternoon": "chiều nay",
    "evening": "tối nay",
    "night": "đêm nay",
}

_YESTERDAY_TOD_LABELS: dict[str, str] = {
    "morning": "sáng hôm qua",
    "noon": "trưa hôm qua",
    "afternoon": "chiều hôm qua",
    "evening": "tối qua",
    "night": "đêm qua",
}

_TIME_OF_DAY_LABELS: dict[str, str] = {
    "morning": "buổi sáng",
    "noon": "buổi trưa",
    "afternoon": "buổi chiều",
    "evening": "buổi tối",
    "night": "ban đêm",
}


def _non_neg_int_or_zero(value: Any) -> int:
    if not isinstance(value, bool) and isinstance(value, int) and value >= 0:
        return value
    return 0


def _parse_start_date(profile: dict[str, Any] | None) -> date | None:
    if not isinstance(profile, dict) or profile.get("calendar_kind") != "solar":
        return None
    raw_start = profile.get("calendar_start_date")
    if not isinstance(raw_start, str) or not raw_start:
        return None
    try:
        return date.fromisoformat(raw_start)
    except ValueError:
        return None


def _format_year_parts(
    target_date: date,
    start_date: date,
    profile: dict[str, Any],
) -> tuple[str | None, str]:
    custom_start = profile.get("custom_year_start")
    custom_tpl = profile.get("custom_year_template")
    if (
        custom_start is not None
        and not isinstance(custom_start, bool)
        and isinstance(custom_start, int)
        and isinstance(custom_tpl, str)
        and "{n}" in custom_tpl
    ):
        year_num = custom_start + (target_date.year - start_date.year)
        custom_text = custom_tpl.replace("{n}", str(year_num))
        return custom_text, custom_text
    return None, f"năm {target_date.year}"


def story_day_to_date(
    story_day: int | None,
    profile: dict[str, Any] | None,
) -> date | None:
    """Đổi số ngày truyện sang ngày dương lịch; trả None nếu sách không dùng lịch hoặc ngoài năm 1–9999."""
    if story_day is None or isinstance(story_day, bool) or not isinstance(story_day, int):
        return None
    start_date = _parse_start_date(profile)
    if start_date is None:
        return None
    try:
        return start_date + timedelta(days=story_day - 1)
    except OverflowError:
        return None


def format_story_date(
    story_day: int | None,
    profile: dict[str, Any] | None,
) -> str:
    """Trả phần chữ ngày lịch (rỗng nếu sách không dùng lịch hoặc ngoài khoảng năm)."""
    target_date = story_day_to_date(story_day, profile)
    if target_date is None:
        return ""
    start_date = _parse_start_date(profile)
    assert start_date is not None and isinstance(profile, dict)
    weekday = _WEEKDAY_NAMES[target_date.weekday()]
    custom_text, _ = _format_year_parts(target_date, start_date, profile)
    if custom_text is not None:
        return f"{weekday}, {target_date.day}/{target_date.month}, {custom_text}"
    return f"{weekday}, {target_date.day}/{target_date.month}/{target_date.year}"


def format_story_day(
    story_day: int,
    profile: dict[str, Any] | None,
) -> str:
    """Đổi số ngày truyện thành chữ tuyệt đối cho AI."""
    if isinstance(profile, dict) and profile.get("calendar_kind") == "solar":
        date_text = format_story_date(story_day, profile)
        if date_text:
            return f"{date_text} (ngày truyện {story_day})"
        return f"ngày truyện {story_day}"
    if story_day >= 1:
        return f"ngày {story_day}"
    return f"{1 - story_day} ngày trước ngày mở đầu"


def calendar_day_label(
    event_day: int,
    current_day: int,
    profile: dict[str, Any] | None,
    time_of_day: str | None = None,
) -> str:
    """Đổi khoảng cách ngày sang nhãn tương đối theo lịch (hoặc relative_day_label nếu không dùng lịch)."""
    if isinstance(event_day, bool) or not isinstance(event_day, int):
        raise ValueError(f"Ngày truyện không hợp lệ: '{event_day}'.")
    if isinstance(current_day, bool) or not isinstance(current_day, int):
        raise ValueError(f"Ngày truyện không hợp lệ: '{current_day}'.")
    if event_day > current_day:
        raise ValueError("Ngày sự kiện không được sau ngày đang xét.")

    event_date = story_day_to_date(event_day, profile)
    current_date = story_day_to_date(current_day, profile)
    if event_date is None or current_date is None:
        return relative_day_label(event_day, current_day)

    assert isinstance(profile, dict)
    start_date = _parse_start_date(profile)
    assert start_date is not None

    d = (current_date - event_date).days
    weekday = _WEEKDAY_NAMES[event_date.weekday()]
    dm = f"{event_date.day}/{event_date.month}"

    if d == 0:
        prefix = (
            _TODAY_TOD_LABELS.get(time_of_day, "hôm nay")
            if isinstance(time_of_day, str)
            else "hôm nay"
        )
        return f"{prefix} ({weekday}, {dm})"
    if d == 1:
        prefix = (
            _YESTERDAY_TOD_LABELS.get(time_of_day, "hôm qua")
            if isinstance(time_of_day, str)
            else "hôm qua"
        )
        return f"{prefix} ({weekday}, {dm})"

    if d == 2:
        label = f"hôm kia ({weekday}, {dm})"
    else:
        monday_e = event_date - timedelta(days=event_date.weekday())
        monday_c = current_date - timedelta(days=current_date.weekday())
        week_diff = (monday_c - monday_e).days // 7
        month_diff = (current_date.year * 12 + current_date.month) - (
            event_date.year * 12 + event_date.month
        )
        year_diff = current_date.year - event_date.year

        if week_diff == 0:
            label = f"{weekday} tuần này ({dm})"
        elif week_diff == 1:
            label = f"{weekday} tuần trước ({dm})"
        elif 2 <= week_diff <= 4:
            label = f"khoảng {week_diff} tuần trước ({dm})"
        elif month_diff == 1:
            label = f"tháng trước ({dm})"
        elif year_diff == 0:
            label = f"hồi tháng {event_date.month} ({dm})"
        else:
            custom_text, year_text = _format_year_parts(event_date, start_date, profile)
            if year_diff == 1:
                if custom_text is not None:
                    label = f"năm ngoái (tháng {event_date.month}, {year_text})"
                else:
                    label = f"năm ngoái (tháng {event_date.month}/{event_date.year})"
            elif year_diff == 2:
                label = f"năm kia ({year_text})"
            else:
                label = f"{year_text} (khoảng {year_diff} năm trước)"

    if isinstance(time_of_day, str) and time_of_day in _TIME_OF_DAY_LABELS:
        label = f"{label}, {_TIME_OF_DAY_LABELS[time_of_day]}"
    return label


def next_chapter_start_day(
    prev_day: int,
    time_plan: dict[str, Any] | None,
    profile: dict[str, Any] | None,
) -> int:
    """Tính ngày bắt đầu chương sau từ ngày cuối chương trước và time_plan (gap_years, gap_months, gap_days)."""
    tp = time_plan if isinstance(time_plan, dict) else {}
    y = _non_neg_int_or_zero(tp.get("gap_years"))
    m = _non_neg_int_or_zero(tp.get("gap_months"))
    g = _non_neg_int_or_zero(tp.get("gap_days"))
    fallback = prev_day + 365 * y + 30 * m + g

    prev_date = story_day_to_date(prev_day, profile)
    if prev_date is None:
        return fallback

    target_year = prev_date.year + y
    if target_year < 1 or target_year > 9999:
        return fallback
    max_day_y = calendar.monthrange(target_year, prev_date.month)[1]
    d1 = date(target_year, prev_date.month, min(prev_date.day, max_day_y))

    total_months = d1.year * 12 + (d1.month - 1) + m
    new_year = total_months // 12
    new_month = (total_months % 12) + 1
    if new_year < 1 or new_year > 9999:
        return fallback
    max_day_m = calendar.monthrange(new_year, new_month)[1]
    d2 = date(new_year, new_month, min(d1.day, max_day_m))

    try:
        target_date = d2 + timedelta(days=g)
    except OverflowError:
        return fallback

    return prev_day + (target_date - prev_date).days


def relative_day_label(event_day: int, current_day: int) -> str:
    """Đổi khoảng cách ngày truyện thành chữ tiếng Việt tương đối.

    Gói ngữ cảnh chỉ in nhãn này khi ngày sự kiện chắc chắn (`exact`).
    """
    if isinstance(event_day, bool) or not isinstance(event_day, int):
        raise ValueError(f"Ngày truyện không hợp lệ: '{event_day}'.")
    if isinstance(current_day, bool) or not isinstance(current_day, int):
        raise ValueError(f"Ngày truyện không hợp lệ: '{current_day}'.")
    if event_day > current_day:
        raise ValueError("Ngày sự kiện không được sau ngày đang xét.")

    d = current_day - event_day
    if d == 0:
        return "hôm nay"
    if d == 1:
        return "hôm qua"
    if d == 2:
        return "hôm kia"
    if d == 3:
        return "ba hôm trước"
    if d == 4:
        return "bốn hôm trước"
    if d == 5:
        return "năm hôm trước"
    if d == 6:
        return "sáu hôm trước"
    if 7 <= d <= 10:
        return "khoảng một tuần trước"
    if 11 <= d <= 17:
        return "khoảng 2 tuần trước"
    if 18 <= d <= 24:
        return "khoảng 3 tuần trước"
    if 25 <= d <= 44:
        return "khoảng một tháng trước"
    if 45 <= d <= 334:
        n = (2 * d + 30) // 60
        return f"khoảng {n} tháng trước"

    # d >= 335
    n = (2 * d + 365) // 730
    if n == 1:
        return "khoảng một năm trước"
    return f"khoảng {n} năm trước"


def get_current_story_day(
    connection: sqlite3.Connection,
    book_id: int,
) -> int | None:
    """Trả về ngày truyện lớn nhất hiện tại của sách (chương chưa xóa và cảnh còn hiệu lực)."""
    book = get_book(connection, book_id)
    if book is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    chap_row = connection.execute(
        "SELECT MAX(story_day_end) FROM chapter "
        "WHERE book_id = ? AND deleted = 0 AND story_day_end IS NOT NULL",
        (book_id,),
    ).fetchone()
    max_chap_day = int(chap_row[0]) if chap_row and chap_row[0] is not None else None

    scene_row = connection.execute(
        "SELECT MAX(s.story_day) "
        "FROM scene s "
        "JOIN chapter c ON c.id = s.chapter_id "
        "WHERE c.book_id = ? AND c.deleted = 0 "
        "AND c.summarized_chapter_version_id IS NOT NULL "
        "AND s.chapter_version_id = c.summarized_chapter_version_id "
        "AND s.story_day IS NOT NULL",
        (book_id,),
    ).fetchone()
    max_scene_day = int(scene_row[0]) if scene_row and scene_row[0] is not None else None

    days = [d for d in (max_chap_day, max_scene_day) if d is not None]
    if not days:
        return None
    return max(days)


def get_latest_chapter_id(
    connection: sqlite3.Connection,
    book_id: int,
) -> int | None:
    """Trả về id của chương có number lớn nhất trong các chương chưa xóa của sách."""
    book = get_book(connection, book_id)
    if book is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    row = connection.execute(
        "SELECT id FROM chapter "
        "WHERE book_id = ? AND deleted = 0 "
        "ORDER BY number DESC, id DESC LIMIT 1",
        (book_id,),
    ).fetchone()
    return int(row[0]) if row is not None else None


def find_backward_story_days(
    connection: sqlite3.Connection,
    book_id: int,
) -> list[dict[str, Any]]:
    """Tìm các chương có ngày bắt đầu lùi lại so với chương liền trước."""
    book = get_book(connection, book_id)
    if book is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    cur = connection.execute(
        "SELECT id, number, story_day_start FROM chapter "
        "WHERE book_id = ? AND deleted = 0 "
        "ORDER BY number ASC, id ASC",
        (book_id,),
    )
    chapters = cur.fetchall()

    results: list[dict[str, Any]] = []
    prev_chapter: dict[str, Any] | None = None

    for chap_row in chapters:
        chap_id = int(chap_row["id"])
        chap_num = int(chap_row["number"])
        day_start = chap_row["story_day_start"]

        # Bỏ qua chương không có ngày bắt đầu
        if day_start is None:
            continue

        # Bỏ qua chương mơ / hồi tưởng
        context = get_chapter_context(connection, chap_id)
        if context.get("story_layer") == "dream_or_flashback":
            continue

        current_info = {
            "id": chap_id,
            "number": chap_num,
            "story_day_start": int(day_start),
        }

        if prev_chapter is not None:
            if current_info["story_day_start"] < prev_chapter["story_day_start"]:
                results.append(
                    {
                        "chapter_id": current_info["id"],
                        "chapter_number": current_info["number"],
                        "story_day_start": current_info["story_day_start"],
                        "previous_chapter_number": prev_chapter["number"],
                        "previous_story_day_start": prev_chapter["story_day_start"],
                    }
                )

        prev_chapter = current_info

    return results


def last_parallel_chapter_number(
    connection: sqlite3.Connection,
    book_id: int,
    before_number: int,
) -> int | None:
    """Trả số chương lớn nhất < before_number có cảnh song song (tính trên phiên bản đã ghi biên niên)."""
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )
    if isinstance(before_number, bool) or not isinstance(before_number, int):
        raise ValueError(f"Số thứ tự chương không hợp lệ: '{before_number}'.")

    main_pov = get_setting_profile(connection, book_id).get("pov_character_id")
    if main_pov is None:
        return None

    rows = connection.execute(
        "SELECT c.number, s.pov_character_id, s.present_json "
        "FROM chapter c "
        "JOIN scene s ON s.chapter_id = c.id "
        "AND s.chapter_version_id = c.summarized_chapter_version_id "
        "WHERE c.book_id = ? "
        "AND c.deleted = 0 "
        "AND c.summarized_chapter_version_id IS NOT NULL "
        "AND c.number < ? "
        "ORDER BY c.number DESC, s.scene_index ASC, s.id ASC",
        (book_id, before_number),
    ).fetchall()

    for row in rows:
        raw_present_json = row["present_json"] if isinstance(row, sqlite3.Row) else row[2]
        pov_cid = row["pov_character_id"] if isinstance(row, sqlite3.Row) else row[1]
        chap_num = int(row["number"] if isinstance(row, sqlite3.Row) else row[0])
        try:
            raw_present = json.loads(raw_present_json or "[]")
        except json.JSONDecodeError:
            raw_present = []
        present_ids: list[int] = []
        if isinstance(raw_present, list):
            for item in raw_present:
                if isinstance(item, dict):
                    cid = item.get("character_id")
                    if cid is not None and not isinstance(cid, bool) and isinstance(cid, int):
                        present_ids.append(cid)
                elif not isinstance(item, bool) and isinstance(item, int):
                    present_ids.append(item)
        if is_parallel_scene(main_pov, pov_cid, present_ids):
            return chap_num

    return None


_DATE_TOKEN_RE = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?:/(\d{4}))?(?![\d/])")
_EXISTING_WEEKDAY_PREFIX_RE = re.compile(
    r"(?<!\w)(?P<wd>(?:thứ[ \t]+(?:hai|ba|tư|năm|sáu|bảy|[2-7])|chủ[ \t]+nhật))"
    r"(?P<sep>(?:[ \t]*,[ \t]*|[ \t]+)?(?:\([ \t]*)?(?:ngày[ \t]+)?)$",
    re.IGNORECASE,
)
_NGAY_PREFIX_RE = re.compile(r"(?<!\w)(?P<ngay>ngày)[ \t]+$", re.IGNORECASE)
_TRIGGER_WORD_PREFIX_RE = re.compile(
    r"(?<!\w)(?:hôm|sáng|trưa|chiều|tối|đêm|khuya|nay|qua|từ|đến|tới)[ \t]+$",
    re.IGNORECASE,
)
_WEEKDAY_TAIL_TO_IDX: dict[str, int] = {
    "hai": 0,
    "2": 0,
    "ba": 1,
    "3": 1,
    "tư": 2,
    "4": 2,
    "năm": 3,
    "5": 3,
    "sáu": 4,
    "6": 4,
    "bảy": 5,
    "7": 5,
}


def _parse_weekday_index(raw_wd: str) -> int | None:
    norm = re.sub(r"\s+", " ", unicodedata.normalize("NFC", raw_wd)).strip().lower()
    if norm == "chủ nhật":
        return 6
    if norm.startswith("thứ "):
        return _WEEKDAY_TAIL_TO_IDX.get(norm[4:])
    return None


def _nearest_date_for_day_month(day: int, month: int, ref_date: date) -> date | None:
    if month < 1 or month > 12 or day < 1 or day > 31:
        return None
    best: tuple[int, int, date] | None = None
    for delta in (0, -1, 1):
        year = ref_date.year + delta
        if year < 1 or year > 9999:
            continue
        try:
            cand = date(year, month, day)
        except ValueError:
            continue
        score = (abs((cand - ref_date).days), abs(delta), cand)
        if best is None or score < best:
            best = score
    if best is None and day == 29 and month == 2:
        for delta in range(-4, 5):
            year = ref_date.year + delta
            if year < 1 or year > 9999:
                continue
            try:
                cand = date(year, month, day)
            except ValueError:
                continue
            score = (abs((cand - ref_date).days), abs(delta), cand)
            if best is None or score < best:
                best = score
    return best[2] if best is not None else None


def add_weekdays_to_dates(
    text: str,
    reference_day: int | None,
    profile: dict[str, Any] | None,
) -> str:
    """Chèn hoặc sửa tên thứ cho các ngày viết bằng số trong chữ của sách dương lịch."""
    if text is None:
        return ""
    if not isinstance(text, str) or not text:
        return text
    if not isinstance(profile, dict) or profile.get("calendar_kind") != "solar":
        return text

    custom_tpl = profile.get("custom_year_template")
    has_custom_year = isinstance(custom_tpl, str) and bool(custom_tpl.strip())
    ref_date = story_day_to_date(reference_day, profile) if reference_day is not None else None
    if has_custom_year and ref_date is None:
        return text

    work = unicodedata.normalize("NFC", text)
    edits: list[tuple[int, int, str]] = []
    last_date_end: int | None = None

    for m in _DATE_TOKEN_RE.finditer(work):
        day = int(m.group(1))
        month = int(m.group(2))
        year_str = m.group(3)

        if year_str is not None:
            if has_custom_year:
                continue
            try:
                target_date = date(int(year_str), month, day)
            except ValueError:
                continue
        else:
            if ref_date is None:
                continue
            target_date = _nearest_date_for_day_month(day, month, ref_date)
            if target_date is None:
                continue

        expected_wd_idx = target_date.weekday()
        expected_wd = _WEEKDAY_NAMES[expected_wd_idx]
        prefix = work[: m.start()]

        wm = _EXISTING_WEEKDAY_PREFIX_RE.search(prefix)
        if wm is not None and wm.group("sep"):
            found_idx = _parse_weekday_index(wm.group("wd"))
            if found_idx != expected_wd_idx:
                wd_text = wm.group("wd")
                replacement = (
                    expected_wd[0].upper() + expected_wd[1:]
                    if wd_text and wd_text[0].isupper()
                    else expected_wd
                )
                edits.append((wm.start("wd"), wm.end("wd"), replacement))
            last_date_end = m.end()
            continue

        nm = _NGAY_PREFIX_RE.search(prefix)
        if nm is not None:
            ngay_text = nm.group("ngay")
            if ngay_text and ngay_text[0].isupper():
                wd_cap = expected_wd[0].upper() + expected_wd[1:]
                edits.append((nm.start("ngay"), nm.end("ngay"), f"{wd_cap} ngày"))
            else:
                edits.append((nm.start("ngay"), nm.start("ngay"), f"{expected_wd} "))
            last_date_end = m.end()
            continue

        if year_str is not None:
            edits.append((m.start(), m.start(), f"{expected_wd} "))
            last_date_end = m.end()
            continue

        after_open = prefix.endswith(("(", "[")) or bool(re.search(r"[\(\[][ \t]+$", prefix))
        in_date_list = last_date_end is not None and bool(
            re.fullmatch(r"[ \t]*,[ \t]*", work[last_date_end : m.start()])
        )
        after_trigger = bool(_TRIGGER_WORD_PREFIX_RE.search(prefix))
        if after_open or in_date_list or after_trigger:
            edits.append((m.start(), m.start(), f"{expected_wd} "))
            last_date_end = m.end()

    if not edits:
        return work

    result = work
    for start, end, repl in reversed(edits):
        result = result[:start] + repl + result[end:]
    return unicodedata.normalize("NFC", result)
