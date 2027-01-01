"""Bộ kiểm thử cho lịch truyện (GD7-NV01): nhãn lịch, năm tự đặt, ngày <= 0, nhảy tháng/năm và nâng cấp 025."""

from datetime import date
import json
from pathlib import Path
import sqlite3
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.context_pack import build_context_pack, gather_candidates
from app.context_pack.candidates import _resolve_scene_days
from app.main import create_app
from app.pipeline import check_outline, run_summarize
from app.pipeline.brief_fallback import build_fallback_brief
from app.pipeline.summarize import build_summarize_prompt
from app.pipeline.update_state import build_update_state_prompt
from app.preset import DEFAULT_PRESET
from app.storage import (
    create_book,
    create_chapter,
    list_findings,
    open_database,
    save_chapter_content,
    update_chapter_story_days,
)
from app.storage.database import apply_migrations
from app.world import (
    VALID_CALENDAR_KINDS,
    calendar_day_label,
    create_calendar_mark,
    create_character,
    create_event_link,
    create_relation,
    create_state_row,
    create_story_event,
    delete_story_event,
    format_story_date,
    format_story_day,
    get_setting_profile,
    list_story_events,
    next_chapter_start_day,
    purge_story_event,
    relative_day_label,
    search_memory,
    story_day_to_date,
    update_setting_profile,
)
from tests.beats_helpers import make_beat

_REPO_ROOT = Path(__file__).resolve().parent.parent

_TEST_AI_CONFIG: dict[str, Any] = {
    "connection": {
        "first_token_timeout_s": 10,
        "stream_gap_timeout_s": 5,
        "retry_count": 0,
    },
    "defaults": {
        "chat_model": "model-chinh",
        "fallback_model": "",
        "embedding_model": "",
    },
    "provider": [
        {
            "name": "mock",
            "kind": "openai_compatible",
            "base_url": "https://mock.local/v1",
            "api_key": "sk-mock-only",
            "models": ["model-chinh"],
        }
    ],
    "model": [
        {
            "name": "model-chinh",
            "provider": "mock",
            "id": "mock-model-id",
            "max_output_tokens": 4096,
        }
    ],
}

_SAMPLE_TEXT = (
    "Ngọc bước qua hiên gỗ cũ trong tiếng mưa rào buổi tối. "
    "Cô đặt chiếc hộp sơn mài lên bàn và mở tờ giấy gấp tư. "
    "Minh đứng bên cửa sổ khép hờ rồi nói khẽ rằng chuyến tàu đêm nay đã hoãn. "
    "Ngọc gật đầu cất lá thư vào tay áo trước khi bóng người xuất hiện ngoài ngõ."
)


def _solar_profile(
    start_date: str = "2026-11-16",
    *,
    custom_year_start: int | None = None,
    custom_year_template: str | None = None,
) -> dict[str, Any]:
    return {
        "calendar_kind": "solar",
        "calendar_start_date": start_date,
        "custom_year_start": custom_year_start,
        "custom_year_template": custom_year_template,
    }


def _story_day_for(target: date, start: date) -> int:
    return (target - start).days + 1


# ---------------------------------------------------------------------------
# P7.2a: Bảng nhãn P3 bước 5 (calendar_day_label)
# ---------------------------------------------------------------------------

_P7_2A_START = date(2026, 11, 16)  # thứ Hai
_P7_2A_PROF = _solar_profile("2026-11-16")
_P7_2A_PROF_CUSTOM = _solar_profile(
    "2026-11-16",
    custom_year_start=3,
    custom_year_template="năm Thiên Bảo thứ {n}",
)

_P7_2A_CASES: list[tuple[str, date, date, dict[str, Any], str | None, str]] = [
    # Dòng 1: d = 0 (có và không có buổi)
    ("row1_d0_none", date(2026, 11, 16), date(2026, 11, 16), _P7_2A_PROF, None, "hôm nay (thứ Hai, 16/11)"),
    ("row1_d0_morning", date(2026, 11, 16), date(2026, 11, 16), _P7_2A_PROF, "morning", "sáng nay (thứ Hai, 16/11)"),
    ("row1_d0_noon", date(2026, 11, 16), date(2026, 11, 16), _P7_2A_PROF, "noon", "trưa nay (thứ Hai, 16/11)"),
    ("row1_d0_afternoon", date(2026, 11, 16), date(2026, 11, 16), _P7_2A_PROF, "afternoon", "chiều nay (thứ Hai, 16/11)"),
    ("row1_d0_evening", date(2026, 11, 16), date(2026, 11, 16), _P7_2A_PROF, "evening", "tối nay (thứ Hai, 16/11)"),
    ("row1_d0_night", date(2026, 11, 16), date(2026, 11, 16), _P7_2A_PROF, "night", "đêm nay (thứ Hai, 16/11)"),
    # Dòng 2: d = 1 (có và không có buổi)
    ("row2_d1_none", date(2026, 11, 16), date(2026, 11, 17), _P7_2A_PROF, None, "hôm qua (thứ Hai, 16/11)"),
    ("row2_d1_morning", date(2026, 11, 16), date(2026, 11, 17), _P7_2A_PROF, "morning", "sáng hôm qua (thứ Hai, 16/11)"),
    ("row2_d1_noon", date(2026, 11, 16), date(2026, 11, 17), _P7_2A_PROF, "noon", "trưa hôm qua (thứ Hai, 16/11)"),
    ("row2_d1_afternoon", date(2026, 11, 16), date(2026, 11, 17), _P7_2A_PROF, "afternoon", "chiều hôm qua (thứ Hai, 16/11)"),
    ("row2_d1_evening", date(2026, 11, 16), date(2026, 11, 17), _P7_2A_PROF, "evening", "tối qua (thứ Hai, 16/11)"),
    ("row2_d1_night", date(2026, 11, 16), date(2026, 11, 17), _P7_2A_PROF, "night", "đêm qua (thứ Hai, 16/11)"),
    # Dòng 3: d = 2 + buổi ở cuối
    ("row3_d2_none", date(2026, 11, 16), date(2026, 11, 18), _P7_2A_PROF, None, "hôm kia (thứ Hai, 16/11)"),
    ("row3_d2_morning", date(2026, 11, 16), date(2026, 11, 18), _P7_2A_PROF, "morning", "hôm kia (thứ Hai, 16/11), buổi sáng"),
    # Dòng 4: d = 3 cùng tuần (thứ Hai 16/11 -> thứ Năm 19/11)
    ("row4_same_week_none", date(2026, 11, 16), date(2026, 11, 19), _P7_2A_PROF, None, "thứ Hai tuần này (16/11)"),
    ("row4_same_week_morning", date(2026, 11, 16), date(2026, 11, 19), _P7_2A_PROF, "morning", "thứ Hai tuần này (16/11), buổi sáng"),
    # Dòng 5: ranh giới Chủ nhật -> thứ Hai kế và d = 3 khác tuần
    ("row5_boundary_sun_to_mon", date(2026, 11, 15), date(2026, 11, 16), _P7_2A_PROF, None, "hôm qua (Chủ nhật, 15/11)"),
    ("row5_boundary_sun_to_wed_d3", date(2026, 11, 15), date(2026, 11, 18), _P7_2A_PROF, None, "Chủ nhật tuần trước (15/11)"),
    ("row5_prev_week_morning", date(2026, 11, 10), date(2026, 11, 17), _P7_2A_PROF, "morning", "thứ Ba tuần trước (10/11), buổi sáng"),
    # Dòng 6: cách 2–4 tuần lịch + ranh giới tháng 31/10 -> 10/11
    ("row6_2_weeks_month_boundary", date(2026, 10, 31), date(2026, 11, 10), _P7_2A_PROF, None, "khoảng 2 tuần trước (31/10)"),
    ("row6_4_weeks_morning", date(2026, 10, 19), date(2026, 11, 16), _P7_2A_PROF, "morning", "khoảng 4 tuần trước (19/10), buổi sáng"),
    # Dòng 7: tháng lịch liền trước (cách > 4 tuần)
    ("row7_prev_month_none", date(2026, 10, 1), date(2026, 11, 30), _P7_2A_PROF, None, "tháng trước (1/10)"),
    ("row7_prev_month_morning", date(2026, 10, 1), date(2026, 11, 30), _P7_2A_PROF, "morning", "tháng trước (1/10), buổi sáng"),
    ("row7_prev_month_across_year", date(2025, 12, 1), date(2026, 1, 31), _P7_2A_PROF, None, "tháng trước (1/12)"),
    # Dòng 8: tháng khác, cùng năm lịch
    ("row8_earlier_month_same_year_none", date(2026, 3, 5), date(2026, 11, 16), _P7_2A_PROF, None, "hồi tháng 3 (5/3)"),
    ("row8_earlier_month_same_year_morning", date(2026, 3, 5), date(2026, 11, 16), _P7_2A_PROF, "morning", "hồi tháng 3 (5/3), buổi sáng"),
    # Dòng 9: năm lịch liền trước (thường và năm tự đặt)
    ("row9_prev_year_none", date(2025, 11, 10), date(2026, 11, 16), _P7_2A_PROF, None, "năm ngoái (tháng 11/2025)"),
    ("row9_prev_year_morning", date(2025, 11, 10), date(2026, 11, 16), _P7_2A_PROF, "morning", "năm ngoái (tháng 11/2025), buổi sáng"),
    ("row9_prev_year_custom", date(2025, 11, 10), date(2026, 11, 16), _P7_2A_PROF_CUSTOM, None, "năm ngoái (tháng 11, năm Thiên Bảo thứ 2)"),
    # Dòng 10: hai năm lịch trước (thường và năm tự đặt)
    ("row10_two_years_none", date(2024, 3, 5), date(2026, 11, 16), _P7_2A_PROF, None, "năm kia (năm 2024)"),
    ("row10_two_years_morning", date(2024, 3, 5), date(2026, 11, 16), _P7_2A_PROF, "morning", "năm kia (năm 2024), buổi sáng"),
    ("row10_two_years_custom", date(2024, 3, 5), date(2026, 11, 16), _P7_2A_PROF_CUSTOM, None, "năm kia (năm Thiên Bảo thứ 1)"),
    # Dòng 11: xa hơn (thường và năm tự đặt, gồm cả n <= 0)
    ("row11_far_years_none", date(2019, 3, 5), date(2026, 11, 16), _P7_2A_PROF, None, "năm 2019 (khoảng 7 năm trước)"),
    ("row11_far_years_morning", date(2019, 3, 5), date(2026, 11, 16), _P7_2A_PROF, "morning", "năm 2019 (khoảng 7 năm trước), buổi sáng"),
    ("row11_far_years_custom_neg", date(2019, 3, 5), date(2026, 11, 16), _P7_2A_PROF_CUSTOM, None, "năm Thiên Bảo thứ -4 (khoảng 7 năm trước)"),
]


@pytest.mark.parametrize(
    ("event_date", "current_date", "profile", "time_of_day", "expected"),
    [(e, c, p, t, exp) for _, e, c, p, t, exp in _P7_2A_CASES],
    ids=[cid for cid, *_ in _P7_2A_CASES],
)
def test_p7_2a_calendar_day_label_table_rows_and_boundaries(
    event_date: date,
    current_date: date,
    profile: dict[str, Any],
    time_of_day: str | None,
    expected: str,
):
    """Mọi dòng 1–11 của bảng P3.5, ghép buổi, ranh giới tuần/tháng/năm và năm tự đặt."""
    ev_day = _story_day_for(event_date, _P7_2A_START)
    cur_day = _story_day_for(current_date, _P7_2A_START)
    assert calendar_day_label(ev_day, cur_day, profile, time_of_day) == expected


def test_p7_2a_calendar_day_label_rejects_future_event():
    """Ngày sự kiện sau ngày đang xét bị chặn bằng ValueError đúng chữ."""
    d_mon = _story_day_for(date(2026, 11, 16), _P7_2A_START)
    d_tue = _story_day_for(date(2026, 11, 17), _P7_2A_START)
    with pytest.raises(ValueError, match=r"^Ngày sự kiện không được sau ngày đang xét\.$"):
        calendar_day_label(d_tue, d_mon, _P7_2A_PROF)


# ---------------------------------------------------------------------------
# P7.2b: format_story_date, format_story_day, năm nhuận, năm tự đặt, ngoài khoảng
# ---------------------------------------------------------------------------

_P7_2B_PROF = _solar_profile("2026-11-16")
_P7_2B_PROF_LEAP = _solar_profile("2024-02-28")
_P7_2B_PROF_CUSTOM = _solar_profile(
    "2026-11-16",
    custom_year_start=3,
    custom_year_template="năm Thiên Bảo thứ {n}",
)
_P7_2B_PROF_END = _solar_profile("9999-12-30")
_P7_2B_PROF_BEGIN = _solar_profile("0001-01-02")

_P7_2B_CASES: list[tuple[str, int, dict[str, Any], date | None, str, str]] = [
    (
        "day_1",
        1,
        _P7_2B_PROF,
        date(2026, 11, 16),
        "thứ Hai, 16/11/2026",
        "thứ Hai, 16/11/2026 (ngày truyện 1)",
    ),
    (
        "day_365001",
        365001,
        _P7_2B_PROF,
        date(3026, 3, 19),
        "Chủ nhật, 19/3/3026",
        "Chủ nhật, 19/3/3026 (ngày truyện 365001)",
    ),
    (
        "day_0",
        0,
        _P7_2B_PROF,
        date(2026, 11, 15),
        "Chủ nhật, 15/11/2026",
        "Chủ nhật, 15/11/2026 (ngày truyện 0)",
    ),
    (
        "day_minus_30",
        -30,
        _P7_2B_PROF,
        date(2026, 10, 16),
        "thứ Sáu, 16/10/2026",
        "thứ Sáu, 16/10/2026 (ngày truyện -30)",
    ),
    (
        "leap_day_2024",
        2,
        _P7_2B_PROF_LEAP,
        date(2024, 2, 29),
        "thứ Năm, 29/2/2024",
        "thứ Năm, 29/2/2024 (ngày truyện 2)",
    ),
    (
        "custom_year_day_1",
        1,
        _P7_2B_PROF_CUSTOM,
        date(2026, 11, 16),
        "thứ Hai, 16/11, năm Thiên Bảo thứ 3",
        "thứ Hai, 16/11, năm Thiên Bảo thứ 3 (ngày truyện 1)",
    ),
    (
        "custom_year_day_47_next_year",
        47,
        _P7_2B_PROF_CUSTOM,
        date(2027, 1, 1),
        "thứ Sáu, 1/1, năm Thiên Bảo thứ 4",
        "thứ Sáu, 1/1, năm Thiên Bảo thứ 4 (ngày truyện 47)",
    ),
    (
        "out_of_range_after_9999",
        5,
        _P7_2B_PROF_END,
        None,
        "",
        "ngày truyện 5",
    ),
    (
        "out_of_range_before_0001",
        -5,
        _P7_2B_PROF_BEGIN,
        None,
        "",
        "ngày truyện -5",
    ),
]


@pytest.mark.parametrize(
    ("story_day", "profile", "expected_date", "expected_date_text", "expected_day_text"),
    [(sd, p, d, dt, dayt) for _, sd, p, d, dt, dayt in _P7_2B_CASES],
    ids=[cid for cid, *_ in _P7_2B_CASES],
)
def test_p7_2b_format_story_date_and_day_solar_leap_custom_and_out_of_range(
    story_day: int,
    profile: dict[str, Any],
    expected_date: date | None,
    expected_date_text: str,
    expected_day_text: str,
):
    """Kiểm tra story_day_to_date, format_story_date, format_story_day với dương lịch, năm nhuận, năm tự đặt và ngoài năm 1–9999."""
    assert story_day_to_date(story_day, profile) == expected_date
    assert format_story_date(story_day, profile) == expected_date_text
    assert format_story_day(story_day, profile) == expected_day_text


# ---------------------------------------------------------------------------
# P7.2c: Sách không lịch (none) giữ nguyên chuỗi cũ
# ---------------------------------------------------------------------------


def test_p7_2c_none_calendar_keeps_old_strings():
    """Sách none giữ nguyên format_story_day và relative_day_label với ngày <= 0."""
    prof_none = {"calendar_kind": "none"}
    assert format_story_day(-30, prof_none) == "31 ngày trước ngày mở đầu"
    assert format_story_day(0, prof_none) == "1 ngày trước ngày mở đầu"
    assert format_story_day(5, prof_none) == "ngày 5"
    assert format_story_date(5, prof_none) == ""
    assert relative_day_label(-30, 1) == "khoảng một tháng trước"
    assert calendar_day_label(-30, 1, prof_none, time_of_day="evening") == "khoảng một tháng trước"


# ---------------------------------------------------------------------------
# P7.2d: next_chapter_start_day + đồng nhất candidates và summarize
# ---------------------------------------------------------------------------


def test_p7_2d_next_chapter_start_day_and_candidates_summarize_parity(tmp_path: Path):
    """Kiểm tra cộng tháng/năm cho none và solar, giá trị sai coi là 0, và parity candidates/summarize."""
    prof_none = {"calendar_kind": "none"}
    assert (
        next_chapter_start_day(10, {"gap_years": 1, "gap_months": 1, "gap_days": 2}, prof_none)
        == 10 + 365 + 30 + 2
    )
    assert next_chapter_start_day(10, {"gap_months": True}, prof_none) == 10
    assert next_chapter_start_day(10, {"gap_months": "2"}, prof_none) == 10
    assert next_chapter_start_day(10, {"gap_months": -1}, prof_none) == 10

    # 31/1/2025 + 1 tháng -> 28/2/2025 (cộng 28 ngày)
    prof_2025 = _solar_profile("2025-01-31")
    d_2025 = next_chapter_start_day(1, {"gap_months": 1}, prof_2025)
    assert story_day_to_date(d_2025, prof_2025) == date(2025, 2, 28)

    # 31/1/2024 + 1 tháng -> 29/2/2024 (năm nhuận)
    prof_2024 = _solar_profile("2024-01-31")
    d_2024_m1 = next_chapter_start_day(1, {"gap_months": 1}, prof_2024)
    assert story_day_to_date(d_2024_m1, prof_2024) == date(2024, 2, 29)

    # 29/2/2024 + 1 năm -> 28/2/2025
    d_2025_from_leap = next_chapter_start_day(d_2024_m1, {"gap_years": 1}, prof_2024)
    assert story_day_to_date(d_2025_from_leap, prof_2024) == date(2025, 2, 28)

    # Kiểm tra parity giữa candidates._resolve_scene_days và run_summarize với gap_months = 2
    conn = open_database(tmp_path / "parity.db")
    try:
        book_id = create_book(conn, "Sách parity lịch")["id"]
        update_setting_profile(
            conn,
            book_id,
            {"calendar_kind": "solar", "calendar_start_date": "2024-01-31"},
        )
        ngoc = create_character(conn, book_id, {"name": "Ngọc", "tier": "main"})
        minh = create_character(conn, book_id, {"name": "Minh", "tier": "main"})
        ch1 = create_chapter(conn, book_id, "Chương 1")
        save_chapter_content(conn, ch1["id"], _SAMPLE_TEXT)
        update_chapter_story_days(conn, ch1["id"], 1, 1)
        ch2 = create_chapter(conn, book_id, "Chương 2")
        save_chapter_content(conn, ch2["id"], _SAMPLE_TEXT)

        c_ngoc = f"C-{ngoc['id']}"
        c_minh = f"C-{minh['id']}"
        outline = {
            "chapter_goal": "Sau hai tháng gặp lại.",
            "time_plan": {
                "gap_days": 0,
                "gap_months": 2,
                "certainty": "exact",
                "note": "Hai tháng sau",
            },
            "scenes": [
                {
                    "scene_index": 1,
                    "day_offset": 0,
                    "flashback_day": None,
                    "time_of_day": "evening",
                    "location": "Gian nhà giữa",
                    "pov": c_ngoc,
                    "present": [c_ngoc, c_minh],
                    "purpose": "Gặp lại",
                    "beats": [
                        make_beat("Ngọc gặp Minh", because="Hẹn trước", actors=[c_ngoc, c_minh]),
                        make_beat("Hai người đọc thư", because="Cần kiểm tin", actors=[c_ngoc]),
                    ],
                }
            ],
            "ends_on": {"kind": "lơ lửng", "text": "Ngoài ngõ có tiếng chân."},
            "recall_queries": [],
            "proposals": {
                "new_characters": [],
                "new_threads": [],
                "new_debts": [],
                "new_facts": [],
                "closes_act": False,
            },
        }
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-11-18T10:00:00+07:00', '2026-11-18T10:00:00+07:00')",
            (ch2["id"], json.dumps(outline, ensure_ascii=False)),
        )
        conn.commit()

        cand_days = _resolve_scene_days(conn, book_id, ch2["number"], outline)
        assert len(cand_days) == 1
        cand_start_day = cand_days[0][1]
        # 31/1/2024 + 2 tháng = 31/3/2024 (năm nhuận 29 ngày tháng 2 -> +60 ngày = ngày 61)
        assert cand_start_day == 61

        summary_reply = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Gian nhà giữa",
                    "time_of_day": "evening",
                    "time_expr": {
                        "text": "hai tháng sau",
                        "anchor": "previous_chapter",
                        "offset_days": 60,
                        "certainty": "exact",
                    },
                    "present": [
                        {"character": c_ngoc, "mode": "active"},
                        {"character": c_minh, "mode": "silent"},
                    ],
                    "summary": "Ngọc vào nhà đọc thư mật cùng Minh giữa trời mưa.",
                }
            ],
            "events": [
                {
                    "scene_index": 1,
                    "content": "Ngọc bước vào hiên gỗ trong cơn mưa tối.",
                    "participants": [c_ngoc],
                    "kind": "action",
                    "quote": "Ngọc bước qua hiên gỗ cũ trong tiếng mưa rào buổi tối.",
                },
                {
                    "scene_index": 1,
                    "content": "Ngọc mở chiếc hộp sơn mài và đọc tờ giấy gấp tư.",
                    "participants": [c_ngoc, c_minh],
                    "kind": "reveal",
                    "quote": "Cô đặt chiếc hộp sơn mài lên bàn và mở tờ giấy gấp tư.",
                },
            ],
            "chapter_summary": ("Ngọc xem lại bức thư mật dưới ánh đèn dầu và bàn với Minh. " * 9).strip()[:480],
            "one_line": "Ngọc đọc thư mật ở nhà giữa cùng Minh rồi cất vội.",
            "new_names": [],
            "ends_at": {
                "location": "Gian nhà giữa",
                "hanging": "Bóng người đứng đợi ngoài ngõ dưới mưa.",
            },
        }

        def _handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": json.dumps(summary_reply, ensure_ascii=False),
                            },
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 50},
                },
            )

        run_summarize(
            conn,
            ch2["id"],
            config=_TEST_AI_CONFIG,
            transport=httpx.MockTransport(_handler),
        )
        scene_row = conn.execute(
            "SELECT story_day FROM scene WHERE chapter_id = ? AND scene_index = 1",
            (ch2["id"],),
        ).fetchone()
        assert scene_row is not None
        assert scene_row["story_day"] == cand_start_day
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P7.2e: check_outline kiểm tra gap_months, gap_years và flashback_day <= 0
# ---------------------------------------------------------------------------


def _make_outline_for_check() -> dict[str, Any]:
    def _beat(setup: str) -> dict[str, Any]:
        return make_beat(setup, actors=["C-1"], because="lý do", threads=["T-1"])

    return {
        "chapter_goal": "Lan tìm manh mối.",
        "time_plan": {"gap_days": 0, "certainty": "exact", "note": "Nối tiếp"},
        "scenes": [
            {
                "scene_index": 1,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "morning",
                "location": "Nhà",
                "pov": "C-1",
                "present": ["C-1"],
                "purpose": "Mở đầu",
                "beats": [_beat("Nhịp 1"), _beat("Nhịp 2")],
            },
            {
                "scene_index": 2,
                "day_offset": 0,
                "flashback_day": None,
                "time_of_day": "afternoon",
                "location": "Chợ",
                "pov": "C-1",
                "present": ["C-1"],
                "purpose": "Hỏi tin",
                "beats": [_beat("Nhịp 3"), _beat("Nhịp 4")],
            },
        ],
        "ends_on": {"kind": "mở", "text": "Thấy người lạ."},
        "recall_queries": [],
        "proposals": {
            "new_characters": [],
            "new_threads": [],
            "new_debts": [],
            "new_facts": [],
            "closes_act": False,
        },
    }


def test_p7_2e_check_outline_gap_months_years_and_negative_flashback():
    """check_outline nhận gap_months/gap_years >= 0 hoặc vắng, nhận flashback_day âm, chặn kiểu sai."""
    known = {"C-1", "T-1"}

    # Vắng gap_months/gap_years -> không lỗi
    base = _make_outline_for_check()
    assert check_outline(base, known) == []

    # gap_months hợp lệ + flashback_day âm -> không lỗi
    ok_neg = _make_outline_for_check()
    ok_neg["time_plan"]["gap_months"] = 2
    ok_neg["time_plan"]["gap_years"] = 1
    ok_neg["scenes"][0]["flashback_day"] = -3
    assert check_outline(ok_neg, known) == []

    # gap_months sai
    for bad_val in (-1, "2", True, 1.5):
        bad_outline = _make_outline_for_check()
        bad_outline["time_plan"]["gap_months"] = bad_val
        assert check_outline(bad_outline, known) == [
            {
                "code": "K5",
                "message": "Dàn ý sai khuôn: 'time_plan.gap_months' phải là số nguyên từ 0.",
            }
        ]

    # gap_years sai
    for bad_val in (-1, True):
        bad_outline = _make_outline_for_check()
        bad_outline["time_plan"]["gap_years"] = bad_val
        assert check_outline(bad_outline, known) == [
            {
                "code": "K5",
                "message": "Dàn ý sai khuôn: 'time_plan.gap_years' phải là số nguyên từ 0.",
            }
        ]

    # flashback_day = 1.5 -> K5
    bad_fb = _make_outline_for_check()
    bad_fb["scenes"][0]["flashback_day"] = 1.5
    assert check_outline(bad_fb, known) == [
        {
            "code": "K5",
            "message": "Dàn ý sai khuôn: 'scenes[1].flashback_day' phải là số nguyên hoặc null.",
        }
    ]


# ---------------------------------------------------------------------------
# P7.2f: update_setting_profile và API PUT kiểm lịch
# ---------------------------------------------------------------------------


def test_p7_2f_setting_profile_calendar_validation_and_api(tmp_path: Path):
    """Kiểm tra update_setting_profile và PUT /api/books/{id}/setting_profile với dữ liệu đúng/sai."""
    assert VALID_CALENDAR_KINDS == frozenset({"none", "solar"})

    client = TestClient(
        create_app(tmp_path / "api_cal.db", config_path=tmp_path / "config.toml")
    )
    assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204
    book_id = client.post("/api/books", json={"title": "Sách lịch API"}).json()["id"]

    conn = open_database(tmp_path / "unit_cal.db")
    try:
        b_id = create_book(conn, "Sách lịch unit")["id"]

        # Kiểu lạ
        with pytest.raises(ValueError, match=r"^Kiểu lịch không hợp lệ: 'lunar'\.$"):
            update_setting_profile(conn, b_id, {"calendar_kind": "lunar"})

        # solar thiếu ngày / ngày sai / định dạng sai / năm 0
        for bad_date in (None, "2026-02-30", "16/11/2026", "0000-01-01"):
            with pytest.raises(
                ValueError, match=rf"^Ngày mở đầu không hợp lệ: '{bad_date}'\.$"
            ):
                update_setting_profile(
                    conn,
                    b_id,
                    {"calendar_kind": "solar", "calendar_start_date": bad_date},
                )

        # Mẫu chữ năm sai
        for bad_tpl in ("năm Thiên Bảo", "năm {n} và {n}", "x" * 61):
            with pytest.raises(
                ValueError,
                match=r"^Mẫu chữ năm phải có đúng một \{n\}, tối đa 60 ký tự\.$",
            ):
                update_setting_profile(
                    conn,
                    b_id,
                    {
                        "calendar_kind": "solar",
                        "calendar_start_date": "2026-11-16",
                        "custom_year_start": 3,
                        "custom_year_template": bad_tpl,
                    },
                )

        # Chỉ có một trong hai khóa năm
        with pytest.raises(
            ValueError, match=r"^Năm tự đặt cần cả số năm và mẫu chữ năm\.$"
        ):
            update_setting_profile(
                conn,
                b_id,
                {
                    "calendar_kind": "solar",
                    "calendar_start_date": "2026-11-16",
                    "custom_year_start": 3,
                },
            )
        with pytest.raises(
            ValueError, match=r"^Năm tự đặt cần cả số năm và mẫu chữ năm\.$"
        ):
            update_setting_profile(
                conn,
                b_id,
                {
                    "calendar_kind": "solar",
                    "calendar_start_date": "2026-11-16",
                    "custom_year_template": "năm {n}",
                },
            )

        # none gửi kèm ngày và năm tự đặt -> lưu NULL
        saved_none = update_setting_profile(
            conn,
            b_id,
            {
                "calendar_kind": "none",
                "calendar_start_date": "2026-11-16",
                "custom_year_start": 3,
                "custom_year_template": "năm {n}",
            },
        )
        assert saved_none["calendar_kind"] == "none"
        assert saved_none["calendar_start_date"] is None
        assert saved_none["custom_year_start"] is None
        assert saved_none["custom_year_template"] is None
    finally:
        conn.close()

    # API PUT trả 400 khi sai và 200 khi hợp lệ
    bad_api_payloads = [
        {"calendar_kind": "lunar"},
        {"calendar_kind": "solar"},
        {"calendar_kind": "solar", "calendar_start_date": "2026-02-30"},
        {
            "calendar_kind": "solar",
            "calendar_start_date": "2026-11-16",
            "custom_year_start": 3,
        },
        {
            "calendar_kind": "solar",
            "calendar_start_date": "2026-11-16",
            "custom_year_start": 3,
            "custom_year_template": "không có chỗ n",
        },
    ]
    for payload in bad_api_payloads:
        res_bad = client.put(f"/api/books/{book_id}/setting_profile", json=payload)
        assert res_bad.status_code == 400

    res_ok = client.put(
        f"/api/books/{book_id}/setting_profile",
        json={
            "calendar_kind": "solar",
            "calendar_start_date": "2026-11-16",
            "custom_year_start": 3,
            "custom_year_template": "  năm Thiên Bảo thứ {n}  ",
        },
    )
    assert res_ok.status_code == 200
    body = res_ok.json()
    assert body["calendar_kind"] == "solar"
    assert body["calendar_start_date"] == "2026-11-16"
    assert body["custom_year_start"] == 3
    assert body["custom_year_template"] == "năm Thiên Bảo thứ {n}"


# ---------------------------------------------------------------------------
# P7.2g: Nâng cấp 025 từ DB bản 024 và DB tạo mới từ đầu
# ---------------------------------------------------------------------------


def _assert_post_025_invariants(conn: sqlite3.Connection, book_id: int, chap_id: int, ver_id: int) -> None:
    assert conn.execute("PRAGMA user_version").fetchone()[0]  == 56
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    # Không còn bảng tạm _new hay _old trong sqlite_master
    master_rows = conn.execute("SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL").fetchall()
    master_names = [row[0] for row in master_rows]
    master_sqls = [row[1] for row in master_rows]
    assert all(not name.endswith(("_new", "_old")) for name in master_names)
    for bad_ref in (
        "story_event_new",
        "story_event_old",
        "scene_new",
        "scene_old",
        "calendar_mark_new",
        "calendar_mark_old",
    ):
        assert all(bad_ref not in sql for sql in master_sqls)

    # Khóa ngoại trỏ đúng vào story_event
    for tbl in ("relation", "character_goal", "state_row", "event_link"):
        fk_rows = conn.execute(f"PRAGMA foreign_key_list({tbl})").fetchall()
        se_fks = [r for r in fk_rows if r[3] in ("from_story_event_id", "story_event_id")]
        assert len(se_fks) == 1
        assert se_fks[0][2] == "story_event"

    # Tạo event_link mới và kiểm tra CASCADE khi xóa sự kiện
    ev_new = create_story_event(
        conn,
        book_id,
        {"content": "Sự kiện tìm kiếm FTS sau nâng cấp", "story_day": -5, "day_certainty": "exact"},
    )
    hits = search_memory(conn, book_id, "FTS")
    assert any(h["target_table"] == "story_event" and h["target_id"] == ev_new["id"] for h in hits)

    link = create_event_link(
        conn,
        ev_new["id"],
        {
            "target_table": "plot_thread",
            "target_id": 1,
            "chapter_version_id": ver_id,
        },
    )
    delete_story_event(conn, ev_new["id"])
    purge_story_event(conn, ev_new["id"])
    link_after = conn.execute("SELECT id FROM event_link WHERE id = ?", (link["id"],)).fetchone()
    assert link_after is None

    # 3 trigger FTS có mặt
    triggers = {
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='story_event'"
        ).fetchall()
    }
    assert triggers == {
        "memory_fts_story_event_insert",
        "memory_fts_story_event_update",
        "memory_fts_story_event_delete",
    }

    # story_day 0 và -5 lưu được ở cả 3 bảng
    ev0 = create_story_event(conn, book_id, {"content": "Ngày không", "story_day": 0})
    assert ev0["story_day"] == 0
    cm0 = create_calendar_mark(conn, book_id, {"story_day": 0, "label": "Mốc 0"})
    cm_neg = create_calendar_mark(conn, book_id, {"story_day": -5, "label": "Mốc âm"})
    assert cm0["story_day"] == 0 and cm_neg["story_day"] == -5

    conn.execute(
        "INSERT INTO scene (chapter_id, chapter_version_id, scene_index, story_day, day_certainty, created_at) "
        "VALUES (?, ?, 1, -5, 'exact', '2026-11-18T00:00:00Z')",
        (chap_id, ver_id),
    )
    conn.execute(
        "INSERT INTO scene (chapter_id, chapter_version_id, scene_index, story_day, day_certainty, created_at) "
        "VALUES (?, ?, 2, 0, 'exact', '2026-11-18T00:00:00Z')",
        (chap_id, ver_id),
    )

    # Các CHECK khác vẫn chặn
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO story_event (book_id, story_day, day_certainty, content) VALUES (?, NULL, 'exact', 'Sai')",
            (book_id,),
        )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO story_event (book_id, story_day, day_certainty, time_of_day, content) "
            "VALUES (?, 1, 'exact', 'midnight', 'Sai buổi')",
            (book_id,),
        )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO story_event (book_id, story_day, day_certainty, content, importance) "
            "VALUES (?, 1, 'exact', 'Sai mức', 4)",
            (book_id,),
        )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO scene (chapter_id, chapter_version_id, scene_index, story_day, day_certainty, created_at) "
            "VALUES (?, ?, 3, NULL, 'exact', '2026-11-18T00:00:00Z')",
            (chap_id, ver_id),
        )


def test_p7_2g_migration_025_from_024_and_fresh_db(tmp_path: Path):
    """Nâng cấp DB từ bản 024 lên 025 giữ nguyên dữ liệu/id, khóa ngoại, CASCADE, FTS và CHECK."""
    storage_dir = _REPO_ROOT / "app" / "storage"
    schema_sql = (storage_dir / "schema.sql").read_text(encoding="utf-8")
    real_mig_dir = storage_dir / "migrations"
    v24_migs_dir = tmp_path / "migs_v24"
    v24_migs_dir.mkdir()
    for mig in sorted(real_mig_dir.glob("*.sql")):
        ver = int(mig.name.split("_", 1)[0])
        if ver <= 24:
            (v24_migs_dir / mig.name).write_text(mig.read_text(encoding="utf-8"), encoding="utf-8")

    db_path = tmp_path / "v24.db"
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    raw.executescript(schema_sql)
    raw.execute("PRAGMA foreign_keys = ON;")
    assert apply_migrations(raw, v24_migs_dir) == 24

    cur_book = raw.execute(
        "INSERT INTO book (title, description, created_at, updated_at, deleted) "
        "VALUES ('Sách v24', '', '2026-11-23T00:00:00Z', '2026-11-23T00:00:00Z', 0)"
    )
    book = {"id": int(cur_book.lastrowid)}
    cur_c1 = raw.execute(
        "INSERT INTO character ("
        "book_id, name, aliases, role, regional_voice, notes, deleted, tier, core_json"
        ") VALUES (?, 'Lan', '[]', '', 'standard', '', 0, 'support', '{}')",
        (book["id"],),
    )
    c1 = {"id": int(cur_c1.lastrowid)}
    cur_c2 = raw.execute(
        "INSERT INTO character ("
        "book_id, name, aliases, role, regional_voice, notes, deleted, tier, core_json"
        ") VALUES (?, 'Minh', '[]', '', 'standard', '', 0, 'support', '{}')",
        (book["id"],),
    )
    c2 = {"id": int(cur_c2.lastrowid)}
    cur_chap = raw.execute(
        "INSERT INTO chapter (book_id, number, title, deleted) VALUES (?, 1, 'Chương 1', 0)",
        (book["id"],),
    )
    chap = {"id": int(cur_chap.lastrowid)}
    raw.commit()
    ver = save_chapter_content(raw, chap["id"], "Nội dung thử.")
    cur_ev1 = raw.execute(
        "INSERT INTO story_event (book_id, story_day, day_certainty, content, character_ids) "
        "VALUES (?, 2, 'exact', 'Sự kiện cũ 1', '[]')",
        (book["id"],),
    )
    ev1 = {"id": int(cur_ev1.lastrowid)}
    cur_ev2 = raw.execute(
        "INSERT INTO story_event (book_id, story_day, day_certainty, content, character_ids) "
        "VALUES (?, 3, 'exact', 'Sự kiện cũ 2', '[]')",
        (book["id"],),
    )
    ev2 = {"id": int(cur_ev2.lastrowid)}
    cur_cm1 = raw.execute(
        "INSERT INTO calendar_mark (book_id, story_day, label) VALUES (?, 2, 'Hội làng')",
        (book["id"],),
    )
    cm1 = {"id": int(cur_cm1.lastrowid)}
    raw.execute(
        "INSERT INTO scene (chapter_id, chapter_version_id, scene_index, story_day, day_certainty, created_at) "
        "VALUES (?, ?, 1, 2, 'exact', '2026-11-18T00:00:00Z')",
        (chap["id"], ver["id"]),
    )
    raw.commit()
    scene_ids_before = [
        r[0] for r in raw.execute("SELECT id FROM scene ORDER BY id").fetchall()
    ]
    raw.execute(
        "INSERT INTO event_link (story_event_id, target_table, target_id) VALUES (?, 'plot_thread', 1)",
        (ev1["id"],),
    )
    raw.execute(
        "INSERT INTO relation ("
        "book_id, from_character_id, to_character_id, warmth, note, "
        "from_story_event_id, source, created_at"
        ") VALUES (?, ?, ?, 1, 'bạn', ?, 'manual', '2026-11-18T00:00:00Z')",
        (book["id"], c1["id"], c2["id"], ev1["id"]),
    )
    raw.commit()
    raw.close()

    # Áp nâng cấp 025 qua open_database
    conn = open_database(db_path)
    try:
        ev_ids_after = [
            r[0] for r in conn.execute("SELECT id FROM story_event ORDER BY id").fetchall()
        ]
        sc_ids_after = [
            r[0] for r in conn.execute("SELECT id FROM scene ORDER BY id").fetchall()
        ]
        cm_ids_after = [
            r[0] for r in conn.execute("SELECT id FROM calendar_mark ORDER BY id").fetchall()
        ]
        assert ev_ids_after == [ev1["id"], ev2["id"]]
        assert sc_ids_after == scene_ids_before
        assert cm_ids_after == [cm1["id"]]

        _assert_post_025_invariants(conn, book["id"], chap["id"], ver["id"])
    finally:
        conn.close()

    # DB tạo mới từ đầu cũng đạt các điểm trên
    fresh_conn = open_database(tmp_path / "fresh.db")
    try:
        fb = create_book(fresh_conn, "Sách mới")
        fch = create_chapter(fresh_conn, fb["id"], "Chương 1")
        fver = save_chapter_content(fresh_conn, fch["id"], "Nội dung mới.")
        _assert_post_025_invariants(fresh_conn, fb["id"], fch["id"], fver["id"])
    finally:
        fresh_conn.close()


def test_p4_5_brief_fallback_gap_years_months_days(tmp_path: Path):
    """Kiểm tra brief_fallback ghép dòng cách cuối chương trước với năm, tháng, ngày."""
    conn = open_database(tmp_path / "brief_gap.db")
    try:
        book_id = create_book(conn, "Sách brief gap")["id"]
        c1 = create_character(conn, book_id, {"name": "Lan"})
        ch = create_chapter(conn, book_id, "Chương 1")
        c_ref = f"C-{c1['id']}"

        outline = _make_outline_for_check()
        outline["scenes"][0]["pov"] = c_ref
        outline["scenes"][0]["present"] = [c_ref]
        outline["scenes"][1]["pov"] = c_ref
        outline["scenes"][1]["present"] = [c_ref]

        outline["time_plan"] = {"gap_days": 0, "certainty": "exact", "note": ""}
        brief_zero = build_fallback_brief(conn, ch["id"], outline)
        assert brief_zero["frame"]["now"] == "buổi sáng, nối liền cuối chương trước"

        outline["time_plan"] = {"gap_days": 3, "gap_months": 2, "certainty": "exact", "note": ""}
        brief_md = build_fallback_brief(conn, ch["id"], outline)
        assert brief_md["frame"]["now"] == "buổi sáng, cách cuối chương trước 2 tháng 3 ngày"

        outline["time_plan"] = {"gap_days": 0, "gap_months": 0, "gap_years": 1, "certainty": "exact", "note": ""}
        brief_y = build_fallback_brief(conn, ch["id"], outline)
        assert brief_y["frame"]["now"] == "buổi sáng, cách cuối chương trước 1 năm"
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P7.2h: Gói ngữ cảnh, ứng viên, summarize, update_state cho sách solar
# ---------------------------------------------------------------------------


def test_p7_2h_solar_context_pack_and_candidates(tmp_path: Path):
    """Sách solar 3 chương: Ngày truyện, Chương trước kết thúc ở, sự kiện exact/approx, ứng viên Mốc tính ngày & từ ngày."""
    conn = open_database(tmp_path / "solar_pack.db")
    try:
        book_id = create_book(conn, "Sách dương lịch 3 chương")["id"]
        update_setting_profile(
            conn,
            book_id,
            {
                "cultural_sphere": "vn_indigenous",
                "temporal_era": "contemporary_modern",
                "world_rule_mode": "mundane_realistic",
                "narrative_pov": "third_limited",
                "calendar_kind": "solar",
                "calendar_start_date": "2026-11-16",  # thứ Hai
            },
        )
        ngoc = create_character(conn, book_id, {"name": "Ngọc", "tier": "main"})
        minh = create_character(conn, book_id, {"name": "Minh", "tier": "main"})
        c_ngoc = f"C-{ngoc['id']}"
        c_minh = f"C-{minh['id']}"

        create_calendar_mark(conn, book_id, {"story_day": 1, "label": "Khai hội"})

        ch1 = create_chapter(conn, book_id, "Chương 1")
        save_chapter_content(conn, ch1["id"], "Nội dung chương 1.")
        update_chapter_story_days(conn, ch1["id"], 1, 2)

        ch2 = create_chapter(conn, book_id, "Chương 2")
        save_chapter_content(conn, ch2["id"], "Nội dung chương 2.")
        update_chapter_story_days(conn, ch2["id"], 14, 14)

        ch3 = create_chapter(conn, book_id, "Chương 3")
        save_chapter_content(conn, ch3["id"], "Nội dung chương 3.")
        update_chapter_story_days(conn, ch3["id"], 15, 15)

        # Sự kiện 1: ngày 14 (Chủ nhật, 29/11/2026), exact, buổi tối -> hôm qua (tối qua) so với ngày 15 (thứ Hai, 30/11/2026)
        create_story_event(
            conn,
            book_id,
            {
                "content": "Ngọc gặp Minh dưới hiên mưa",
                "story_day": 14,
                "day_certainty": "exact",
                "time_of_day": "evening",
                "chapter_id": ch2["id"],
                "character_ids": [ngoc["id"], minh["id"]],
            },
        )
        # Sự kiện 2: ngày 1 (thứ Hai, 16/11/2026), exact, buổi sáng, có mốc Khai hội -> cách 2 tuần lịch so với 30/11
        create_story_event(
            conn,
            book_id,
            {
                "content": "Ngọc nhận hộp sơn mài",
                "story_day": 1,
                "day_certainty": "exact",
                "time_of_day": "morning",
                "chapter_id": ch1["id"],
                "character_ids": [ngoc["id"], minh["id"]],
            },
        )
        # Sự kiện 3: ngày 2 (thứ Ba, 17/11/2026), approximate, buổi chiều
        create_story_event(
            conn,
            book_id,
            {
                "content": "Tin đồn chuyến tàu lan khắp phố",
                "story_day": 2,
                "day_certainty": "approximate",
                "time_of_day": "afternoon",
                "chapter_id": ch1["id"],
                "character_ids": [ngoc["id"]],
            },
        )

        # Trạng thái nhân vật từ ngày 1
        create_state_row(
            conn,
            book_id,
            {
                "subject_character_id": ngoc["id"],
                "attr_key": "possession",
                "value": "hộp sơn mài cũ",
                "from_chapter_number": ch1["number"],
                "valid_from_day": 1,
            },
        )

        # 1) Gói ngữ cảnh draft cho chương 3 (một ngày: 15)
        pack_draft_ch3 = build_context_pack(conn, ch3["id"], "draft")
        text_ch3 = pack_draft_ch3["text"]
        assert "- Ngày truyện: thứ Hai, 30/11/2026 (ngày truyện 15)" in text_ch3
        assert (
            "- tối qua (Chủ nhật, 29/11), ngày truyện 14: Ngọc gặp Minh dưới hiên mưa [Ngọc, Minh]"
            in text_ch3
        )
        assert "tối qua (Chủ nhật, 29/11), ngày truyện 14, buổi tối" not in text_ch3
        assert (
            "- khoảng 2 tuần trước (16/11), buổi sáng, ngày truyện 1, Khai hội: Ngọc nhận hộp sơn mài [Ngọc, Minh]"
            in text_ch3
        )
        assert (
            "- khoảng thứ Ba, 17/11/2026 (ngày truyện 2), buổi chiều: Tin đồn chuyến tàu lan khắp phố [Ngọc]"
            in text_ch3
        )

        # 2) Gói ngữ cảnh draft cho chương 1 (khoảng ngày 1–2 + mốc lịch Khai hội)
        pack_draft_ch1 = build_context_pack(conn, ch1["id"], "draft")
        assert (
            "- Ngày truyện: thứ Hai, 16/11/2026 – thứ Ba, 17/11/2026 (ngày truyện 1–2), Khai hội"
            in pack_draft_ch1["text"]
        )

        # 3) Gói ngữ cảnh outline cho chương 3: dòng Chương trước kết thúc ở
        pack_outline_ch3 = build_context_pack(conn, ch3["id"], "outline")
        assert (
            "- Chương trước kết thúc ở: Chủ nhật, 29/11/2026 (ngày truyện 14)"
            in pack_outline_ch3["text"]
        )

        # 8c.10: story_date_iso chỉ để vẽ mặt trăng trên màn, không được lọt vào gói gửi AI
        for pack in (pack_draft_ch3, pack_draft_ch1, pack_outline_ch3):
            packed = json.dumps(pack, ensure_ascii=False)
            assert "story_date_iso" not in packed and "2026-11-" not in packed

        # 4) Khối ứng viên (candidates) cho chương 3: Mốc tính ngày, trạng thái (từ ...), sự kiện exact & approximate
        outline_ch3 = {
            "chapter_goal": "Ngọc và Minh đối chiếu lá thư.",
            "time_plan": {"gap_days": 1, "certainty": "exact", "note": "Hôm sau"},
            "scenes": [
                {
                    "scene_index": 1,
                    "day_offset": 0,
                    "flashback_day": None,
                    "time_of_day": "morning",
                    "location": "Gian nhà giữa",
                    "pov": c_ngoc,
                    "present": [c_ngoc, c_minh],
                    "purpose": "Mở hộp",
                    "beats": [
                        make_beat("Hai người mở hộp", because="Cần kiểm chứng", actors=[c_ngoc, c_minh]),
                    ],
                }
            ],
            "ends_on": {"kind": "lơ lửng", "text": "Có tiếng gõ cửa."},
            "recall_queries": [],
            "proposals": {
                "new_characters": [],
                "new_threads": [],
                "new_debts": [],
                "new_facts": [],
                "closes_act": False,
            },
        }
        cand = gather_candidates(conn, ch3["id"], outline_ch3, DEFAULT_PRESET)
        cand_text = cand["text"]
        assert (
            "Mốc tính ngày: thứ Hai, 30/11/2026 (ngày truyện 15) (cảnh đầu chương này)"
            in cand_text
        )
        assert "(từ thứ Hai, 16/11/2026 (ngày truyện 1))" in cand_text
        assert "tối qua (Chủ nhật, 29/11), ngày truyện 14 — Ngọc gặp Minh dưới hiên mưa" in cand_text
        assert "tối qua (Chủ nhật, 29/11), ngày truyện 14, buổi tối" not in cand_text
        assert (
            "khoảng 2 tuần trước (16/11), buổi sáng, ngày truyện 1, Khai hội — Ngọc nhận hộp sơn mài"
            in cand_text
        )
    finally:
        conn.close()


def test_p7_2h_solar_summarize_update_state_and_timeline_finding(tmp_path: Path):
    """P5.4: build_summarize_prompt, build_update_state_prompt và chữ phát hiện timeline T1 của sách solar."""
    conn = open_database(tmp_path / "solar_pipeline.db")
    try:
        book_id = create_book(conn, "Sách solar pipeline")["id"]
        update_setting_profile(
            conn,
            book_id,
            {
                "calendar_kind": "solar",
                "calendar_start_date": "2026-11-16",
            },
        )
        ngoc = create_character(conn, book_id, {"name": "Ngọc", "tier": "main"})
        minh = create_character(conn, book_id, {"name": "Minh", "tier": "main"})
        c_ngoc = f"C-{ngoc['id']}"
        c_minh = f"C-{minh['id']}"

        ch1 = create_chapter(conn, book_id, "Chương 1")
        save_chapter_content(conn, ch1["id"], "Nội dung chương 1.")
        update_chapter_story_days(conn, ch1["id"], 14, 14)

        ch2 = create_chapter(conn, book_id, "Chương 2")
        ver2 = save_chapter_content(conn, ch2["id"], _SAMPLE_TEXT)

        # build_summarize_prompt cho chương 2: chương trước kết thúc ở ngày 14
        sum_prompt = build_summarize_prompt(conn, ch2["id"], DEFAULT_PRESET)
        assert "- Ngày truyện: Chủ nhật, 29/11/2026 (ngày truyện 14)" in sum_prompt

        # Dàn ý chương 2: gap_days = 1 -> dàn ý ngày 15 (thứ Hai, 30/11/2026)
        outline = {
            "chapter_goal": "Kiểm lệch ngày.",
            "time_plan": {"gap_days": 1, "certainty": "exact", "note": "Hôm sau"},
            "scenes": [
                {
                    "scene_index": 1,
                    "day_offset": 0,
                    "flashback_day": None,
                    "time_of_day": "evening",
                    "location": "Gian nhà giữa",
                    "pov": c_ngoc,
                    "present": [c_ngoc, c_minh],
                    "purpose": "Đọc thư",
                    "beats": [
                        make_beat("Ngọc đọc thư", because="Cần kiểm", actors=[c_ngoc, c_minh]),
                        make_beat("Minh báo tàu hoãn", because="Mưa lớn", actors=[c_minh]),
                    ],
                }
            ],
            "ends_on": {"kind": "lơ lửng", "text": "Ngoài ngõ có bóng người."},
            "recall_queries": [],
            "proposals": {
                "new_characters": [],
                "new_threads": [],
                "new_debts": [],
                "new_facts": [],
                "closes_act": False,
            },
        }
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
            "VALUES (?, ?, '2026-11-18T10:00:00+07:00', '2026-11-18T10:00:00+07:00')",
            (ch2["id"], json.dumps(outline, ensure_ascii=False)),
        )
        conn.commit()

        # AI summarize gợi offset_days = 3 -> chữ gợi ra ngày 17 (thứ Tư, 2/12/2026), lệch với dàn ý ngày 15
        summary_reply = {
            "scenes": [
                {
                    "scene_index": 1,
                    "location": "Gian nhà giữa",
                    "time_of_day": "evening",
                    "time_expr": {
                        "text": "ba ngày sau",
                        "anchor": "previous_chapter",
                        "offset_days": 3,
                        "certainty": "exact",
                    },
                    "present": [
                        {"character": c_ngoc, "mode": "active"},
                        {"character": c_minh, "mode": "silent"},
                    ],
                    "summary": "Ngọc và Minh đọc thư mật trong gian nhà giữa lúc trời mưa.",
                }
            ],
            "events": [
                {
                    "scene_index": 1,
                    "content": "Ngọc mở chiếc hộp sơn mài và đọc tờ giấy gấp tư.",
                    "participants": [c_ngoc, c_minh],
                    "kind": "reveal",
                    "quote": "Cô đặt chiếc hộp sơn mài lên bàn và mở tờ giấy gấp tư.",
                }
            ],
            "chapter_summary": ("Ngọc mở hộp sơn mài đọc thư cùng Minh giữa cơn mưa tối. " * 9).strip()[:480],
            "one_line": "Ngọc đọc thư mật cùng Minh trong gian nhà giữa.",
            "new_names": [],
            "ends_at": {
                "location": "Gian nhà giữa",
                "hanging": "Bóng người xuất hiện ngoài ngõ.",
            },
        }

        def _handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {"message": {"content": json.dumps(summary_reply, ensure_ascii=False)}}
                    ],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 80},
                },
            )

        run_summarize(
            conn,
            ch2["id"],
            config=_TEST_AI_CONFIG,
            transport=httpx.MockTransport(_handler),
        )

        # Kiểm chữ phát hiện timeline T1 dùng format_story_day
        findings = [
            f for f in list_findings(conn, ver2["id"]) if f.get("source") == "timeline"
        ]
        assert len(findings) == 1
        assert (
            "cảnh 1: dàn ý thứ Hai, 30/11/2026 (ngày truyện 15), "
            "chữ gợi ra thứ Tư, 2/12/2026 (ngày truyện 17)"
        ) in findings[0]["advice"]

        # Kiểm build_update_state_prompt: biên niên vừa rút hiện format_story_day
        upd_prompt = build_update_state_prompt(conn, ch2["id"], DEFAULT_PRESET)
        assert "(thứ Hai, 30/11/2026 (ngày truyện 15))" in upd_prompt
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P7.2i: API story_events và calendar_marks trả story_date_text
# ---------------------------------------------------------------------------


def test_p7_2i_api_story_date_text_solar_and_none(tmp_path: Path):
    """GET story_events và calendar_marks có story_date_text đúng chữ ở sách solar và rỗng ở sách none."""
    db_path = tmp_path / "api_date_text.db"
    conn = open_database(db_path)
    try:
        solar_book_id = create_book(conn, "Sách solar API")["id"]
        update_setting_profile(
            conn,
            solar_book_id,
            {
                "calendar_kind": "solar",
                "calendar_start_date": "2026-11-16",
            },
        )
        create_story_event(
            conn,
            solar_book_id,
            {"content": "Ngày mở đầu", "story_day": 1, "day_certainty": "exact"},
        )
        create_story_event(
            conn,
            solar_book_id,
            {"content": "Chuyện trước mở đầu", "story_day": -30, "day_certainty": "exact"},
        )
        create_story_event(
            conn,
            solar_book_id,
            {"content": "Không rõ ngày", "story_day": None, "day_certainty": "unknown"},
        )
        create_calendar_mark(conn, solar_book_id, {"story_day": 1, "label": "Mở đầu"})
        create_calendar_mark(conn, solar_book_id, {"story_day": 0, "label": "Đêm trước"})

        none_book_id = create_book(conn, "Sách none API")["id"]
        create_story_event(
            conn,
            none_book_id,
            {"content": "Sự kiện sách không lịch", "story_day": 1, "day_certainty": "exact"},
        )
        create_calendar_mark(conn, none_book_id, {"story_day": 1, "label": "Mốc sách không lịch"})
    finally:
        conn.close()

    with TestClient(
        create_app(db_path, config_path=tmp_path / "config.toml")
    ) as client:
        assert (
            client.post(
                "/api/auth/setup", json={"password": "Mat-khau-thu-123"}
            ).status_code
            == 204
        )
        # Sách solar
        r_ev_solar = client.get(f"/api/books/{solar_book_id}/story_events")
        assert r_ev_solar.status_code == 200
        ev_by_content = {item["content"]: item for item in r_ev_solar.json()}
        assert ev_by_content["Ngày mở đầu"]["story_date_text"] == "thứ Hai, 16/11/2026"
        assert ev_by_content["Chuyện trước mở đầu"]["story_date_text"] == "thứ Sáu, 16/10/2026"
        assert ev_by_content["Không rõ ngày"]["story_date_text"] == ""

        r_cm_solar = client.get(f"/api/books/{solar_book_id}/calendar_marks")
        assert r_cm_solar.status_code == 200
        cm_by_day = {item["story_day"]: item for item in r_cm_solar.json()}
        assert cm_by_day[1]["story_date_text"] == "thứ Hai, 16/11/2026"
        assert cm_by_day[0]["story_date_text"] == "Chủ nhật, 15/11/2026"

        # Sách none
        r_ev_none = client.get(f"/api/books/{none_book_id}/story_events")
        assert r_ev_none.status_code == 200
        assert len(r_ev_none.json()) == 1
        assert r_ev_none.json()[0]["story_date_text"] == ""

        r_cm_none = client.get(f"/api/books/{none_book_id}/calendar_marks")
        assert r_cm_none.status_code == 200
        assert len(r_cm_none.json()) == 1
        assert r_cm_none.json()[0]["story_date_text"] == ""


def test_story_date_iso_is_read_only_field_of_event_list(tmp_path: Path):
    """8c.10: danh sách Biên niên có story_date_iso; ngày không đổi ra lịch được thì null."""
    db_path = tmp_path / "date_iso.db"
    cases = {
        # ngày mở đầu -> {ngày truyện: ngày dương lịch}
        "2024-02-28": {1: "2024-02-28", 2: "2024-02-29", 3: "2024-03-01", 0: "2024-02-27", -58: "2023-12-31", None: None},
        "2023-02-28": {2: "2023-03-01"},
        "0071-08-03": {1: "0071-08-03", 11: "0071-08-13"},
        "0001-01-02": {1: "0001-01-02", 0: "0001-01-01", -1: None},
        "9999-12-30": {2: "9999-12-31", 3: None, 10**12: None},
        None: {1: None, -5: None},
    }
    books = {}
    conn = open_database(db_path)
    try:
        for start, days in cases.items():
            book_id = books[start] = create_book(conn, f"Sách {start}")["id"]
            if start:
                update_setting_profile(conn, book_id, {"calendar_kind": "solar", "calendar_start_date": start})
            for day in days:
                certainty = "unknown" if day is None else "approximate"
                create_story_event(conn, book_id, {"content": f"Việc {day}", "story_day": day, "day_certainty": certainty})
        assert all("story_date_iso" not in ev for ev in list_story_events(conn, books["2024-02-28"]))
    finally:
        conn.close()

    with TestClient(create_app(db_path, config_path=tmp_path / "config.toml")) as client:
        client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"})
        for start, days in cases.items():
            rows = client.get(f"/api/books/{books[start]}/story_events").json()
            assert {ev["story_day"]: ev["story_date_iso"] for ev in rows} == days, start
            assert all(bool(ev["story_date_text"]) == bool(ev["story_date_iso"]) for ev in rows)


def test_p6_js_calendar_controls_and_safety():
    """Kiểm tĩnh các chuỗi nguyên văn P6 và quy tắc an toàn ở world.js, story_events.js, outline_review.js."""
    world_js = (_REPO_ROOT / "web" / "js" / "world.js").read_text(encoding="utf-8")
    story_events_js = (_REPO_ROOT / "web" / "js" / "story_events.js").read_text(encoding="utf-8")
    outline_review_js = (_REPO_ROOT / "web" / "js" / "outline_review.js").read_text(encoding="utf-8")

    for text in (
        "Không lịch (ngày thứ 1, 2, 3…)",
        "Dương lịch",
        "Ngày mở đầu",
        "Năm tự đặt",
        "Cách ghi năm",
        "năm Thiên Bảo thứ {n}",
        "pf_day1",
        "pf_year",
        "pf_year_tpl",
        "calendar_kind",
        "calendar_start_date",
        "custom_year_start",
        "custom_year_template",
    ):
        assert text in world_js, f"world.js thiếu chuỗi P6: {text!r}"

    for text in (
        "story_date_text",
        'infoKey: "bn_day"',
    ):
        assert text in story_events_js, f"story_events.js thiếu chuỗi P6: {text!r}"
    # 8b.8c: câu giải thích ngày 1, ngày 0 và số âm chuyển vào nút "i" của ô Ngày truyện
    ui_text_js = (_REPO_ROOT / "web" / "js" / "ui_text.js").read_text(encoding="utf-8")
    assert "Ngày 1 là ngày mở đầu; 0 và số âm là trước khi mở truyện." in ui_text_js
    assert 'min = "1"' not in story_events_js

    for text in (
        "gap_months",
        "gap_years",
        "flashback_day",
        "Cách cuối chương trước",
        "Số tháng",
        "Số năm",
    ):
        assert text in outline_review_js, f"outline_review.js thiếu phần P6: {text!r}"
    assert ".style." not in outline_review_js

    for name, src in (
        ("world.js", world_js),
        ("story_events.js", story_events_js),
        ("outline_review.js", outline_review_js),
    ):
        for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML"):
            assert forbidden not in src, f"{name} không được dùng {forbidden}"
