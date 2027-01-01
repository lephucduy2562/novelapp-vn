"""Kiểm thử 8d.3: gợi ý thế giới, nhận người, hồ sơ và xưng hô ở nơi thiết lập sách."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import sqlite3
import threading

from fastapi.testclient import TestClient
import pytest

from app import storage, world
from app.pipeline import (
    build_brief_packet,
    build_card_suggest_packet,
    build_consolidate_packet,
    build_draft_packet,
    build_plan_unit_packet,
    build_refine_packet,
    build_summarize_packet,
    build_update_state_packet,
    setting_suggest,
)
from app.pipeline.role_prompt import load_prompt_file
from app.context_pack import build_context_pack
from app.preset import get_effective_preset
from app.storage import save_chapter_content
from app.world.setup_people import _guess_own_role
from tests.test_gd5_nv07_context_packet import _make_sample_outline, _seed_multichapter_book
from tests.test_book_setup_ai_8d2 import (  # noqa: F401  (ai, client là fixture dùng chung)
    FakeAI,
    _create,
    _direct,
    _direction,
    _save,
    _three,
    _waiting,
    ai,
    client,
)

PEOPLE = [
    {"name": "Hạnh", "gender": "nữ", "age": 27, "role": "main", "relation_to_main": "", "main_to_person": "", "about": "Người về quê."},
    {"name": "Liên", "gender": "nữ", "age": 53, "role": "support", "relation_to_main": "dì út", "main_to_person": "cháu", "about": "Người ở lại."},
    {"name": "Mai", "gender": "nữ", "age": 58, "role": "support", "relation_to_main": "mẹ", "main_to_person": "con", "about": "Mẹ."},
    {"name": "Sáu", "gender": "nam", "age": 60, "role": "support", "relation_to_main": "chủ nợ", "main_to_person": "", "about": "Đòi nợ."},
]


def _item(group: str, title: str, source: str = "ai") -> dict:
    return {"group": group, "title": title, "content": f"Nội dung {title}.", "source": source}


def _setting(**changes) -> dict:
    return {
        "summary": "Một thị trấn ven sông.",
        "cultural_sphere": "vn_indigenous",
        "temporal_era": "contemporary_modern",
        "world_rule_mode": "mundane_realistic",
        "story_elements": [],
        "power_system": {"mode": "none", "reason": "Truyện đời thường.", "fact": "Ai cũng là người thường.", "source": "ai"},
        "fixed_facts": [{"content": "Nhà là của chung.", "source": "author"}, {"content": "Năm 1998.", "source": "memory"}],
        "entries": [_item("place", "Căn nhà"), _item("society", "Lệ thi cử", "memory")],
        **changes,
    }


def _ranked(**changes) -> dict:
    return _setting(
        power_system={"mode": "ranked", "reason": "Có võ đài.", "fact": "Võ công có năm bậc.", "source": "author"},
        entries=[_item("power", "Năm bậc"), _item("place", "Võ đài")],
        **changes,
    )


def _suggest(client: TestClient, book: str, status: int = 200, **body) -> dict:
    res = client.post(f"{book}/book_setup/setting_suggest", json=body)
    assert res.status_code == status, res.text
    return res.json()


def _post(client: TestClient, book: str, name: str, status: int = 200, **body) -> dict:
    res = client.post(f"{book}/book_setup/{name}", json=body)
    assert res.status_code == status, res.text
    return res.json()


def _with_direction(client: TestClient, ai: FakeAI, *, people: list | None = None, **body) -> str:
    """Sách đã chọn hướng một, người trong hướng là PEOPLE."""
    book = _create(client, **body)
    reply = _three("H")
    for direction in reply["directions"]:
        direction["people"] = copy.deepcopy(people or PEOPLE)
    reply["directions"][1]["people"] = [
        {**copy.deepcopy(PEOPLE[0]), "name": "Vy"},
        {**copy.deepcopy(PEOPLE[1]), "relation_to_main": "bác", "about": "Khác."},
        {**copy.deepcopy(PEOPLE[2]), "name": "Hòa"},
    ]
    ai.replies.append(reply)
    _direct(client, book)
    _save(client, book, chosen_direction={"round_index": 0, "direction_index": 0})
    return book


def _statuses(setup: dict) -> dict[str, str]:
    return {i["title"] or i["content"]: i["status"] for i in setup["world_draft"]["items"]}


def _changes(setup: dict, **by_title) -> dict:
    """Thay đổi của các mục theo tên; dấu gạch dưới thay cho khoảng trắng."""
    items = []
    for item in setup["world_draft"]["items"]:
        change = by_title.get((item["title"] or item["content"]).replace(" ", "_").rstrip("."))
        if change:
            items.append({**{k: item[k] for k in ("id", "status", "title", "content")}, **change})
    assert len(items) == len(by_title)
    return {"items": items}


def _power(setup: dict, **changes) -> dict:
    power = setup["world_draft"]["power"]
    return {"power": {**{k: power[k] for k in ("mode", "fact", "items_mode")}, **changes}}


def _lore(client: TestClient, book: str) -> list[tuple[str, str]]:
    return sorted((e["title"], e["content"]) for e in client.get(f"{book}/lore_entries").json())


def _facts(client: TestClient, book: str) -> list[str]:
    return [f["content"] for f in client.get(f"{book}/fixed_facts").json()]


# ---------------------------------------------------------------- Thế giới


def test_setting_suggest_reads_the_chosen_direction_and_note(client, ai) -> None:
    book = _with_direction(
        client, ai, author_text="Bán nhà ven sông.", setting_choice_json={"cultural_sphere": "vn_indigenous"}
    )
    _save(client, book, author_note="Đừng cho ai chết.")
    ai.replies = [_setting()]
    setup = _suggest(client, book)

    prompt, version = load_prompt_file("setting_suggest.md")
    assert version == 10
    assert prompt in ai.sent[-1]["messages"][0]["content"]
    text = ai.user_text()
    assert "Bán nhà ven sông." in text and "- Nếp sống: Việt Nam" in text and "- Thời đại: chưa biết" in text
    assert "## Tác giả nói thêm khi chọn\nĐừng cho ai chết." in text
    direction = json.loads(text.split("## Hướng truyện tác giả đã chọn\n")[1].split("\n\n## ")[0])
    assert direction["title"] == "H1" and direction["people"][1]["relation_to_main"] == "dì út"
    assert direction["people"][0]["gender"] == "nữ"
    assert "round_index" not in direction
    assert "Mức sức mạnh tác giả đã chọn" not in text

    assert setup["current_step"] == "world" and setup["world_draft"]["is_accepted"] is False
    assert _statuses(setup) == {
        "Nhà là của chung.": "picked",
        "Năm 1998.": "waiting",
        "Căn nhà": "picked",
        "Lệ thi cử": "waiting",
    }
    assert _waiting(client) == ("world_waiting", "world")
    assert "setting_draft_json" not in setup


def test_setting_suggest_needs_a_direction(client, ai) -> None:
    book = _create(client)
    assert "hướng truyện" in _suggest(client, book, 400)["detail"]
    assert ai.sent == []


def test_nothing_reaches_the_book_until_accepted_and_memory_needs_its_own_yes(client, ai) -> None:
    book = _with_direction(client, ai)
    ai.replies = [_setting()]
    setup = _suggest(client, book)
    assert _lore(client, book) == [] and _facts(client, book) == []
    assert client.get(f"{book}/setting_profile").json()["cultural_sphere"] is None

    _save(client, book, world=_changes(setup, Lệ_thi_cử={"status": "picked"}, Căn_nhà={"title": "Nhà gỗ", "content": "Hai gian."}))
    setup = _post(client, book, "accept_world")
    assert _lore(client, book) == [("Lệ thi cử", "Nội dung Lệ thi cử."), ("Nhà gỗ", "Hai gian.")]
    assert _facts(client, book) == ["Ai cũng là người thường.", "Nhà là của chung."]
    profile = client.get(f"{book}/setting_profile").json()
    assert (profile["cultural_sphere"], profile["temporal_era"], profile["world_rule_mode"], profile["story_elements"]) == (
        "vn_indigenous", "contemporary_modern", "mundane_realistic", [],
    )
    assert setup["current_step"] == "character" and setup["world_draft"]["is_accepted"] is True
    assert _statuses(setup)["Năm 1998."] == "waiting"
    edited = {i["title"]: i["is_edited"] for i in setup["world_draft"]["items"]}
    assert edited["Nhà gỗ"] is True and edited["Lệ thi cử"] is False

    # Bấm nhận lần nữa không ghi trùng.
    _post(client, book, "accept_world")
    assert len(_lore(client, book)) == 2 and len(_facts(client, book)) == 2


def test_after_accepting_edits_go_to_the_book_and_back(client, ai) -> None:
    book = _with_direction(client, ai)
    ai.replies = [_setting()]
    _suggest(client, book)
    setup = _post(client, book, "accept_world")

    setup = _save(client, book, world={
        **_changes(setup, Căn_nhà={"content": "Đã dột."}, Nhà_là_của_chung={"content": "Nhà chia đôi."}, Lệ_thi_cử={"status": "picked"}),
        **_power(setup, mode="soft", fact="Có người thấy ma."),
    })
    assert _lore(client, book) == [("Căn nhà", "Đã dột."), ("Lệ thi cử", "Nội dung Lệ thi cử.")]
    assert _facts(client, book) == ["Có người thấy ma.", "Nhà chia đôi."]
    assert _statuses(setup)["Lệ thi cử"] == "accepted"

    # Sửa, xóa ở mục Thế giới của sách thì màn này theo.
    entries = sorted(client.get(f"{book}/lore_entries").json(), key=lambda e: e["id"])
    assert client.put(f"/api/lore_entries/{entries[0]['id']}", json={"title": "Nhà cũ"}).status_code == 200
    assert client.delete(f"/api/lore_entries/{entries[1]['id']}").status_code < 300
    items = {i["title"] for i in client.get(f"{book}/book_setup").json()["world_draft"]["items"]}
    assert "Nhà cũ" in items and "Lệ thi cử" not in items and "Căn nhà" not in items


def test_choices_made_by_the_author_win_over_the_ai(client, ai) -> None:
    book = _with_direction(client, ai, setting_choice_json={"temporal_era": "pre_modern", "story_elements": ["rebirth"]})
    # Giá trị sai ở câu tác giả đã chọn không đáng để gọi lại.
    ai.replies = [_setting(temporal_era="sai", story_elements=["system"])]
    setup = _suggest(client, book)
    assert setup["world_draft"]["temporal_era"] == "pre_modern"
    assert setup["world_draft"]["story_elements"] == ["rebirth"]

    # Đổi ở phần Ý tưởng sau khi dựng: báo phần thế giới làm theo bản cũ, và nhận theo câu mới.
    choice = {**setup["setting_choice_json"], "cultural_sphere": "east_asian_sinosphere"}
    setup = _save(client, book, setting_choice_json=choice)
    assert "world" in setup["stale_steps"]
    assert setup["world_draft"]["cultural_sphere"] == "east_asian_sinosphere"
    _post(client, book, "accept_world")
    assert client.get(f"{book}/setting_profile").json()["cultural_sphere"] == "east_asian_sinosphere"


def test_world_goes_stale_with_the_direction_and_can_be_kept_or_redone(client, ai) -> None:
    book = _with_direction(client, ai)
    ai.replies = [_setting()]
    _suggest(client, book)
    setup = _post(client, book, "accept_world")
    assert setup["stale_steps"] == []
    assert _save(client, book, title="Tên khác")["stale_steps"] == []
    setup = _save(client, book, chosen_direction={"round_index": 0, "direction_index": 1})
    assert setup["stale_steps"] == ["world"]
    assert len(_lore(client, book)) == 1
    assert _save(client, book, keep_step="world")["stale_steps"] == []

    _save(client, book, author_note="Thêm bão.")
    ai.replies = [_setting(entries=[_item("place", "Bến sông")])]
    setup = _suggest(client, book)
    assert setup["stale_steps"] == [] and setup["world_draft"]["is_accepted"] is False
    # Mục đã nhận vẫn ở trong sách và vẫn hiện, mục cũ chưa nhận thì bỏ.
    assert _statuses(setup) == {
        "Nhà là của chung.": "accepted", "Căn nhà": "accepted", "Năm 1998.": "waiting", "Bến sông": "picked",
    }
    assert len({i["id"] for i in setup["world_draft"]["items"]}) == len(setup["world_draft"]["items"])
    _post(client, book, "accept_world")
    assert [t for t, _ in _lore(client, book)] == ["Bến sông", "Căn nhà"]
    assert _facts(client, book).count("Ai cũng là người thường.") == 1


def test_power_only_replaces_the_power_items_and_keeps_the_rest(client, ai) -> None:
    book = _with_direction(client, ai)
    ai.replies = [_ranked()]
    setup = _suggest(client, book)
    _save(client, book, world={**_power(setup, mode="soft", fact="Có người có khả năng đặc biệt."), **_changes(setup, Võ_đài={"status": "dropped"})})
    ranked_again = _ranked()
    soft = _setting(
        summary="Tóm tắt khác.",
        power_system={"mode": "soft", "reason": "Theo tác giả.", "fact": "Chỉ một người thấy ma.", "source": "ai"},
        entries=[_item("power", "Mắt âm"), _item("place", "Nơi khác")],
    )
    ai.replies = [ranked_again, soft]
    setup = _suggest(client, book, power_only=True)
    assert '"mode" là "soft"' in ai.user_text(-2)
    assert 'Tác giả đã chọn mức "soft"' in ai.sent[-1]["messages"][-1]["content"]
    assert setup["world_draft"]["summary"] == "Một thị trấn ven sông."
    assert setup["world_draft"]["power"]["fact"] == "Chỉ một người thấy ma."
    assert setup["world_draft"]["power"]["items_mode"] == "soft"
    assert _statuses(setup) == {
        "Nhà là của chung.": "picked", "Năm 1998.": "waiting", "Võ đài": "dropped", "Mắt âm": "picked",
    }
    # Mức tác giả tự chọn còn hiệu lực ở lần gợi ý lại cả phần.
    ai.replies = [soft]
    _suggest(client, book)
    assert '"mode" là "soft"' in ai.user_text()


def test_power_only_after_accepting_waits_for_each_new_item(client, ai) -> None:
    book = _with_direction(client, ai)
    ai.replies = [_ranked()]
    _suggest(client, book)
    setup = _post(client, book, "accept_world")
    _save(client, book, world=_power(setup, mode="soft", fact="Không xếp bậc."))
    ai.replies = [_setting(power_system={"mode": "soft", "reason": "R", "fact": "F.", "source": "ai"}, entries=[_item("power", "Mắt âm")])]
    setup = _suggest(client, book, power_only=True)
    statuses = _statuses(setup)
    assert statuses["Năm bậc"] == "accepted" and statuses["Mắt âm"] == "waiting"
    assert [t for t, _ in _lore(client, book)] == ["Năm bậc", "Võ đài"]


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"summary": " "}, "summary"),
        ({"temporal_era": "medieval"}, "temporal_era"),
        ({"temporal_era": "early_modern_transitional"}, "era"),
        ({"power_system": "không"}, "mode"),
        ({"power_system": {"mode": "none", "reason": "", "fact": "F"}}, "power"),
        ({"fixed_facts": [{"content": "x" * 501, "source": "ai"}]}, "fixed_facts"),
        ({"entries": []}, "entries"),
        ({"entries": [{"group": "place", "title": "", "content": "C", "source": "ai"}]}, "entries"),
    ],
)
def test_check_setting_suggest_reports_what_is_missing(changes: dict, code: str) -> None:
    choice = dict.fromkeys(("cultural_sphere", "temporal_era", "world_rule_mode", "story_elements"))
    assert setting_suggest.check_setting_suggest(_setting(), choice) == []
    assert code in [e["code"] for e in setting_suggest.check_setting_suggest(_setting(**changes), choice)]


def test_unknown_group_and_source_are_tidied() -> None:
    clean = setting_suggest._clean_setting_suggestion
    odd = clean(_setting(entries=[_item("weather", "Mưa", "guess"), {"group": "power", "title": "P", "content": "C", "source": "ai"}], fixed_facts=[{"content": "A"}]))
    assert [(i["group"], i["source"]) for i in odd["items"]] == [("fact", "ai"), ("other", "ai")]
    # Có mục nhớ lại từ nguyên tác thì mục không nhãn cũng phải kiểm lại.
    fan = clean(_setting(fixed_facts=[{"content": "A"}], entries=[_item("place", "B", "memory")]))
    assert [i["source"] for i in fan["items"]] == ["memory", "memory"]
    assert len(clean(_setting(fixed_facts=[{"content": str(i), "source": "ai"} for i in range(9)]))["items"]) == 8


@pytest.mark.parametrize(
    "bad",
    [
        {"items": [{"id": 99, "status": "picked", "title": "A", "content": "B"}]},
        {"items": [{"id": 0, "status": "lạ", "title": "A", "content": "B"}]},
        {"items": [{"id": 0, "status": "picked", "title": "", "content": " "}]},
        {"power": {"mode": "x", "fact": "F", "items_mode": "none"}},
        {"power": {"mode": "none", "fact": "", "items_mode": "none"}},
        {"la": 1},
    ],
)
def test_bad_world_changes_are_refused_and_leave_the_draft(client, ai, bad: dict) -> None:
    book = _with_direction(client, ai)
    ai.replies = [_setting()]
    before = _suggest(client, book)["world_draft"]
    _save(client, book, 400, world=bad)
    assert client.get(f"{book}/book_setup").json()["world_draft"] == before


def test_accepting_the_world_is_all_or_nothing(client, ai, monkeypatch) -> None:
    from app.world import setting_draft

    book = _with_direction(client, ai)
    ai.replies = [_setting()]
    _suggest(client, book)

    def fail(*_args, **_kwargs):
        raise ValueError("hỏng giữa chừng")

    monkeypatch.setattr(setting_draft, "create_lore_entry", fail)
    _post(client, book, "accept_world", 400)
    assert _facts(client, book) == []
    assert client.get(f"{book}/setting_profile").json()["cultural_sphere"] is None
    assert client.get(f"{book}/book_setup").json()["world_draft"]["is_accepted"] is False


def test_world_error_remembers_power_only_and_shows_on_the_shelf(client, ai) -> None:
    book = _with_direction(client, ai)
    ai.replies = [500]
    _suggest(client, book, 502)
    setup = client.get(f"{book}/book_setup").json()
    assert (setup["ai_error"]["role"], setup["ai_error"]["power_only"]) == ("setting_suggest", False)
    assert _waiting(client) == ("world_error", "world")
    ai.replies = [_setting()]
    _suggest(client, book)
    # Gợi ý riêng phần sức mạnh: lúc đang chạy và lúc lỗi đều nói rõ là việc ấy, câu bối cảnh AI ghi lạ cũng không sao.
    ai.gate, ai.arrived = threading.Event(), threading.Event()
    ai.replies = [_setting(temporal_era="lạ")]
    thread = threading.Thread(target=lambda: _suggest(client, book, power_only=True))
    thread.start()
    assert ai.arrived.wait(10)
    running = client.get(f"{book}/book_setup").json()["ai_run"]
    ai.gate.set()
    thread.join(20)
    ai.gate = None
    assert running["power_only"] is True
    setup = client.get(f"{book}/book_setup").json()
    assert setup["ai_run"] is None and setup["ai_error"] is None
    assert setup["world_draft"]["temporal_era"] == "contemporary_modern"
    ai.replies = [500]
    _suggest(client, book, 502, power_only=True)
    assert client.get(f"{book}/book_setup").json()["ai_error"]["power_only"] is True


# ---------------------------------------------------------------- Người và xưng hô


def _people(setup: dict) -> dict[str, dict]:
    return {p["name"]: p for p in setup["people_draft"]["people"]}


def _payload(setup: dict, *extra: dict, **by_name) -> dict:
    draft = setup["people_draft"]
    rows = []
    for person in draft["people"]:
        row = {k: v for k, v in person.items() if k != "character_id"}
        rows.append({**row, **by_name.get(person["name"], {})})
    return {"relation_main_id": draft["relation_main_id"], "people": [*rows, *extra]}


def _new_person(person_id: int, name: str, **changes) -> dict:
    return {
        "id": person_id, "name": name, "gender": None, "age": None, "about": "", "relation_to_main": "",
        "main_to_person": "", "is_main": False, "is_picked": True, **changes,
    }


def _pairs(setup: dict) -> dict[str, tuple]:
    names = {p["character_id"]: p["name"] for p in setup["people_draft"]["people"]}

    def side(value):
        return value and (value["self_term"], value["listener_term"])

    return {
        f"{names[p['first_character_id']]}-{names[p['second_character_id']]}": (
            p["relation"], side(p["first"]), side(p["second"]), p["source"],
        )
        for p in setup["people_draft"]["pairs"]
    }


def _characters(client: TestClient, book: str) -> dict[str, dict]:
    return {c["name"]: c for c in client.get(f"{book}/characters").json()}


def test_people_come_from_the_direction_and_enter_the_book_when_accepted(client, ai) -> None:
    book = _with_direction(client, ai, setting_choice_json={"cultural_sphere": "vn_indigenous", "temporal_era": "contemporary_modern"})
    ai.replies = [_setting()]
    _suggest(client, book)
    setup = _post(client, book, "accept_world")
    assert list(_people(setup)) == ["Hạnh", "Liên", "Mai", "Sáu"]
    assert _characters(client, book) == {} and setup["people_draft"]["pairs"] == []

    setup = _save(client, book, people=_payload(setup, Mai={"is_picked": False}, Hạnh={"about": "Người về bán nhà."}))
    setup = _post(client, book, "accept_people")
    characters = _characters(client, book)
    assert {n: (c["tier"], c["gender"], c["age"]) for n, c in characters.items()} == {
        "Hạnh": ("main", "female", 27), "Liên": ("support", "female", 53), "Sáu": ("support", "male", 60),
    }
    assert characters["Hạnh"]["core_json"] == {"identity": "Người về bán nhà."}
    assert "Mai" not in _people(setup)
    pairs = _pairs(setup)
    assert pairs["Hạnh-Liên"] == ("dì út", ("cháu", "dì"), ("dì", "cháu"), "relation")
    # Bảng không có "chủ nợ" nên chỉ đoán theo tuổi, và phải nói ra.
    assert pairs["Hạnh-Sáu"][0] == "chủ nợ" and pairs["Hạnh-Sáu"][3] == "age"
    assert pairs["Liên-Sáu"] == ("", None, None, None)
    relations = {
        (r["from_character_id"], r["to_character_id"]): r["bond_role"]
        for name in ("Hạnh", "Sáu")
        for r in client.get(f"/api/characters/{characters[name]['id']}/relations").json()
    }
    ids = {n: c["id"] for n, c in characters.items()}
    assert relations[(ids["Hạnh"], ids["Liên"])] == "cháu — dì út"
    assert relations[(ids["Sáu"], ids["Hạnh"])] == "chủ nợ"
    assert setup["current_step"] == "character"

    _post(client, book, "accept_people")
    assert len(_characters(client, book)) == 3


def test_accepting_nobody_or_a_taken_name_changes_nothing(client, ai) -> None:
    book = _with_direction(client, ai)
    setup = client.get(f"{book}/book_setup").json()
    nobody = {name: {"is_picked": False} for name in _people(setup)}
    _save(client, book, people=_payload(setup, **nobody))
    _post(client, book, "accept_people", 400)
    _save(client, book, people=_payload(setup, Sáu={"name": "liên"}))
    assert "liên" in _post(client, book, "accept_people", 400)["detail"].lower()
    assert _characters(client, book) == {}
    assert client.get(f"{book}/book_setup").json()["people_draft"]["is_accepted"] is False


def test_editing_an_accepted_person_updates_the_book_and_the_terms(client, ai) -> None:
    book = _with_direction(client, ai, setting_choice_json={"cultural_sphere": "vn_indigenous", "temporal_era": "contemporary_modern"})
    ai.replies = [_setting()]
    _suggest(client, book)
    _post(client, book, "accept_world")
    setup = _post(client, book, "accept_people")

    setup = _save(client, book, people=_payload(setup, _new_person(9, "Tú", gender="male", age=20, relation_to_main="em trai"), Sáu={"relation_to_main": "bác", "about": "Bác cả."}))
    pairs = _pairs(setup)
    assert pairs["Hạnh-Sáu"] == ("bác", ("cháu", "bác"), ("bác", "cháu"), "relation")
    assert pairs["Hạnh-Tú"] == ("em trai", ("chị", "em"), ("em", "chị"), "relation")
    characters = _characters(client, book)
    assert characters["Sáu"]["core_json"] == {"identity": "Bác cả."} and characters["Tú"]["age"] == 20

    # Tự ghi cách gọi rồi đổi tuổi: cách gọi tự ghi vẫn giữ.
    pair = {"first_character_id": characters["Hạnh"]["id"], "second_character_id": characters["Sáu"]["id"]}
    setup = _save(client, book, character_pair={**pair, "first": {"self_term": "em", "listener_term": "ông anh"}, "second": None})
    assert _pairs(setup)["Hạnh-Sáu"] == ("bác", ("em", "ông anh"), None, "author")
    setup = _save(client, book, people=_payload(setup, Sáu={"age": 40}))
    assert _pairs(setup)["Hạnh-Sáu"][1] == ("em", "ông anh")
    # Ghi quan hệ mới thì cách gọi đổi theo; quan hệ bảng không biết thì giữ cách tự ghi.
    assert _pairs(_save(client, book, character_pair={**pair, "relation": "chủ nợ cũ"}))["Hạnh-Sáu"][1] == ("em", "ông anh")
    assert _pairs(_save(client, book, character_pair={**pair, "relation": "cậu ruột"}))["Hạnh-Sáu"] == (
        "cậu ruột", ("cháu", "cậu"), ("cậu", "cháu"), "relation",
    )
    # Cặp hai người phụ cũng đặt được.
    other = {"first_character_id": characters["Liên"]["id"], "second_character_id": characters["Mai"]["id"]}
    assert _pairs(_save(client, book, character_pair={**other, "relation": "chị gái"}))["Liên-Mai"][1:3] == (("em", "chị"), ("chị", "em"))


def test_changing_the_main_person_does_not_reuse_old_relations(client, ai) -> None:
    book = _with_direction(client, ai)
    setup = _post(client, book, "accept_people")
    setup = _save(client, book, people=_payload(setup, Hạnh={"is_main": False}, Mai={"is_main": True}))
    pairs = _pairs(setup)
    assert pairs["Mai-Liên"][0] == "" and pairs["Mai-Hạnh"][0] == "con"
    assert _characters(client, book)["Mai"]["tier"] == "main"


def test_relations_are_ignored_when_the_named_main_is_not_taken(client, ai) -> None:
    book = _with_direction(client, ai)
    setup = client.get(f"{book}/book_setup").json()
    _save(client, book, people=_payload(setup, Hạnh={"is_picked": False}, Liên={"is_main": True}))
    pairs = _pairs(_post(client, book, "accept_people"))
    assert pairs["Liên-Mai"][0] == ""


def test_people_go_stale_and_can_be_renewed_without_losing_anyone(client, ai) -> None:
    book = _with_direction(client, ai)
    _post(client, book, "accept_people")
    setup = _save(client, book, chosen_direction={"round_index": 0, "direction_index": 1})
    assert setup["stale_steps"] == ["character"]
    setup = _save(client, book, renew_people=True)
    assert setup["stale_steps"] == [] and setup["people_draft"]["is_accepted"] is False
    # Liên có ở cả hai hướng nên không thêm lần nữa.
    assert list(_people(setup)) == ["Vy", "Liên", "Hòa", "Hạnh", "Mai", "Sáu"]
    assert _people(setup)["Vy"]["character_id"] is None
    setup = _post(client, book, "accept_people")
    assert sorted(_characters(client, book)) == sorted(["Hạnh", "Hòa", "Liên", "Mai", "Sáu", "Vy"])
    assert _pairs(setup)["Vy-Hòa"][0] == "mẹ"


def test_a_person_deleted_in_the_book_leaves_the_screen(client, ai) -> None:
    book = _with_direction(client, ai)
    _post(client, book, "accept_people")
    lien_id = _characters(client, book)["Liên"]["id"]
    assert client.delete(f"/api/characters/{lien_id}").status_code < 300
    setup = client.get(f"{book}/book_setup").json()
    assert "Liên" not in _people(setup) and all("Liên" not in k for k in _pairs(setup))


@pytest.mark.parametrize(
    ("relation", "gender", "expected"),
    [
        ("Dì út", "female", "cháu"), ("mẹ", "male", "con"), ("con gái", "male", "bố"), ("con gái", None, ""),
        ("em họ", "female", "chị"), ("bạn thân", None, "bạn thân"), ("con nợ", "male", ""), ("anh hàng xóm", "male", ""),
        ("con trai của chủ nhà", "female", ""), ("mẹ chồng", "female", "con dâu"), ("sư tỷ", "male", "sư đệ"), ("", "male", ""),
    ],
)
def test_guess_own_role_only_when_sure(relation: str, gender: str | None, expected: str) -> None:
    assert _guess_own_role(relation, gender) == expected


# ---------------------------------------------------------------- Hồ sơ


def _card(tag: str = "A") -> dict:
    keys = ("identity", "knowledge_voice", "inner_nature", "appearance", "backstory")
    fields = {key: f"{tag} {key}" for key in keys}
    return {
        "routed": [
            {"kind": "state", "text": f"{tag} đang ở quê."},
            {"kind": "goal", "text": f"{tag} bán nhà."},
            {"kind": "fact", "text": f"{tag} giấu một chuyện."},
        ],
        "filtered": [],
        "similar_to": [],
        "options": [{"summary": f"{tag}{i}", "fields": {k: f"{v} {i}" for k, v in fields.items()}} for i in range(3)],
        "thin": fields,
    }


def _sheet(client: TestClient, book: str, character_id: int) -> tuple:
    database = client.app.state.database_path
    with sqlite3.connect(database) as db:
        states = [r[0] for r in db.execute("SELECT value FROM state_row WHERE subject_character_id = ?", (character_id,))]
        goals = [r[0] for r in db.execute("SELECT content FROM character_goal WHERE character_id = ?", (character_id,))]
        facts = db.execute("SELECT COUNT(*) FROM story_fact").fetchone()[0]
    core = next(c for c in _characters(client, book).values() if c["id"] == character_id)["core_json"]
    return core, states, goals, facts


def test_card_is_written_from_the_about_line_not_the_premise(client, ai) -> None:
    book = _with_direction(client, ai)
    _post(client, book, "accept_people")
    main_id = _characters(client, book)["Hạnh"]["id"]
    ai.replies = [_card()]
    setup = _post(client, book, "card_suggest", character_id=main_id)
    sent = json.dumps(ai.sent[-1], ensure_ascii=False)
    assert "Người về quê." in sent and "Truyện H1." not in sent
    (card,) = setup["cards"]
    assert card["pick"] is None and len(card["options"]) == 3 and card["other_routed_count"] == 1
    assert card["options"][1]["fields"][0] == {"label": "Thông tin cơ bản", "text": "A identity 1"}
    assert _waiting(client) == ("card_waiting", "character")
    assert _sheet(client, book, main_id) == ({"identity": "Người về quê."}, [], [], 0)


def test_choosing_a_card_can_be_changed_without_leftovers(client, ai) -> None:
    book = _with_direction(client, ai)
    _post(client, book, "accept_people")
    main_id = _characters(client, book)["Hạnh"]["id"]
    ai.replies = [_card()]
    _post(client, book, "card_suggest", character_id=main_id)

    setup = _post(client, book, "choose_card", character_id=main_id, pick=1, routed_indexes=[0, 1])
    assert setup["cards"][0]["pick"] == 1 and setup["cards"][0]["routed_indexes"] == [0, 1]
    core, states, goals, facts = _sheet(client, book, main_id)
    assert core["appearance"] == "A appearance 1" and (states, goals, facts) == (["A đang ở quê."], ["A bán nhà."], 0)
    assert _waiting(client)[0] is None

    _post(client, book, "choose_card", character_id=main_id, pick=2, routed_indexes=[1])
    core, states, goals, _ = _sheet(client, book, main_id)
    assert core["identity"] == "A identity 2" and (states, goals) == ([], ["A bán nhà."])
    _post(client, book, "choose_card", character_id=main_id, pick="thin")
    assert _sheet(client, book, main_id) == ({"identity": "Người về quê."}, [], [], 0)

    # Viết lại: bản đã chọn vẫn ở trong hồ sơ tới khi chọn bản mới, rồi thay hết.
    _post(client, book, "choose_card", character_id=main_id, pick=0, routed_indexes=[0])
    ai.replies = [_card("B")]
    setup = _post(client, book, "card_suggest", character_id=main_id)
    assert setup["cards"][0]["pick"] is None and _sheet(client, book, main_id)[1] == ["A đang ở quê."]
    _post(client, book, "choose_card", character_id=main_id, pick=0, routed_indexes=[0])
    assert _sheet(client, book, main_id)[1] == ["B đang ở quê."]


def test_bad_card_choices_are_refused(client, ai) -> None:
    book = _with_direction(client, ai)
    _post(client, book, "accept_people")
    main_id, lien_id = (_characters(client, book)[n]["id"] for n in ("Hạnh", "Liên"))
    _post(client, book, "choose_card", 400, character_id=main_id, pick=0)
    ai.replies = [_card()]
    _post(client, book, "card_suggest", character_id=main_id)
    before = _sheet(client, book, main_id)
    for body in ({"pick": 3}, {"pick": "x"}, {"pick": True}, {"pick": 0, "routed_indexes": [2]}, {"pick": 0, "routed_indexes": [7]}):
        _post(client, book, "choose_card", 400, character_id=main_id, **body)
    _post(client, book, "choose_card", 400, character_id=lien_id, pick=0)
    _post(client, book, "card_suggest", 400, character_id=999)
    assert _sheet(client, book, main_id) == before


def test_card_error_stays_until_retried_while_other_work_goes_on(client, ai) -> None:
    book = _with_direction(client, ai)
    setup = _post(client, book, "accept_people")
    main_id = _characters(client, book)["Hạnh"]["id"]
    ai.replies = ["hỏng", "hỏng"]
    _post(client, book, "card_suggest", 502, character_id=main_id)
    setup = _save(client, book, people=_payload(setup, Sáu={"age": 61}))
    assert (setup["ai_error"]["role"], setup["ai_error"]["character_id"]) == ("card_suggest", main_id)
    assert _waiting(client) == ("card_error", "character")
    ai.replies = [_card()]
    assert _post(client, book, "card_suggest", character_id=main_id)["ai_error"] is None


def test_stopping_a_card_keeps_nothing_and_frees_the_book(client, ai) -> None:
    book = _with_direction(client, ai)
    _post(client, book, "accept_people")
    main_id = _characters(client, book)["Hạnh"]["id"]
    ai.gate, ai.replies = threading.Event(), [_card(), _card("B")]
    results = []
    worker = threading.Thread(target=lambda: results.append(client.post(f"{book}/book_setup/card_suggest", json={"character_id": main_id}).status_code))
    worker.start()
    assert ai.arrived.wait(20)
    run = client.get(f"{book}/book_setup").json()["ai_run"]
    assert (run["role"], run["character_id"]) == ("card_suggest", main_id)
    assert _waiting(client) == ("card_running", "character")
    _post(client, book, "stop_ai")
    ai.gate.set()
    worker.join(20)
    assert results == [409]
    ai.gate = None
    setup = client.get(f"{book}/book_setup").json()
    assert setup["cards"] == [] and setup["ai_run"] is None and setup["ai_error"] is None
    assert _post(client, book, "card_suggest", character_id=main_id)["cards"][0]["options"][0]["summary"] == "B0"


def test_unaccepted_parts_never_reach_any_writing_role(tmp_path: Path) -> None:
    """Dựng gói thật của mọi vai viết trên sách có đủ gợi ý chưa nhận."""
    env = _seed_multichapter_book(tmp_path, "goi_viet.db")
    conn, book_id = env["conn"], env["book_id"]
    try:
        lan, minh = int(env["lan"]["id"]), int(env["minh"]["id"])
        ch2, ch3 = int(env["ch2"]["id"]), int(env["ch3"]["id"])
        conn.execute("INSERT INTO book_setup (book_id, setting_choice_json, updated_at) VALUES (?, ?, '2026-12-23')",
            (book_id, json.dumps(dict.fromkeys(("cultural_sphere", "temporal_era", "world_rule_mode", "story_elements")))),)
        conn.execute("UPDATE book SET setup_status = 'preparing' WHERE id = ?", (book_id,))
        conn.commit()
        direction = _direction("CHUANHAN-hướng", people=[{**p, "name": f"CHUANHAN-{p['name']}", "gender": None} for p in PEOPLE])
        world.add_direction_round(conn, book_id, {"directions": [direction] * 3, "request_note": ""}, "b")
        world.update_book_setup(conn, book_id, {"chosen_direction": {"round_index": 0, "direction_index": 0}, "author_note": "CHUANHAN-dặn"})
        items = [
            {"group": group, "title": title, "content": f"Phòng sách {title}.", "source": source}
            for group, title, source in (
                ("place", "DANHAN", "ai"), ("place", "CHUANHAN-bỏ", "ai"), ("fact", "", "memory"), ("society", "CHUANHAN-nhớ", "memory"),
            )
        ]
        items[2]["content"] = "CHUANHAN-điều nhớ"
        suggestion = {
            "summary": "CHUANHAN-tóm tắt", "cultural_sphere": "vn_indigenous", "temporal_era": "contemporary_modern",
            "world_rule_mode": "mundane_realistic", "story_elements": [],
            "power": {"mode": "none", "reason": "CHUANHAN-vì sao", "fact": "DANHAN sức mạnh."}, "items": items,
        }
        setup = world.save_world_suggestion(conn, book_id, suggestion, "x")
        dropped = next(i for i in setup["world_draft"]["items"] if i["title"] == "CHUANHAN-bỏ")
        change = {**{k: dropped[k] for k in ("id", "title", "content")}, "status": "dropped"}
        world.update_book_setup(conn, book_id, {"world": {"items": [change]}})

        outline = _make_sample_outline(f"C-{lan}", f"C-{minh}")
        conn.execute(
            "INSERT INTO chapter_plan (chapter_id, outline_json, brief_json, brief_text, approved_at, created_at) "
            "VALUES (?, ?, '{}', 'Bản giao.', '2026-12-01', '2026-12-01')",
            (ch3, json.dumps(outline, ensure_ascii=False)),
        )
        conn.commit()
        save_chapter_content(conn, ch3, "Lan bước vào phòng sách.")
        preset = get_effective_preset(conn, book_id)
        units = world.list_plot_units(conn, book_id)
        arc, act = (int(next(u for u in units if u["level"] == level)["id"]) for level in ("arc", "act"))

        def sent() -> str:
            packets = [
                build_brief_packet(conn, ch3, preset),
                build_draft_packet(conn, ch3, outline, preset),
                build_refine_packet(conn, ch3, preset),
                build_summarize_packet(conn, ch2, preset),
                build_update_state_packet(conn, ch2, preset),
                build_card_suggest_packet(conn, lan, preset=preset),
                build_plan_unit_packet(conn, arc, preset),
            ]
            texts = [json.dumps(p.messages, ensure_ascii=False) for p in packets]
            pack = build_context_pack(conn, ch3, "outline")
            return "\n".join([*texts, json.dumps(pack, ensure_ascii=False, default=str)])

        before = sent()
        assert "NHAN" not in before
        world.accept_setup_world(conn, book_id)
        world.close_plot_unit(conn, act)
        after = sent() + json.dumps(build_consolidate_packet(conn, act, preset).messages, ensure_ascii=False)
        assert "DANHAN" in after and "DANHAN sức mạnh." in after
        assert "CHUANHAN" not in after
    finally:
        conn.close()


# ---------------------------------------------------------------- Bối cảnh vào sách, câu trả lời lạ (phiên 3)

CHOICE = dict.fromkeys(("cultural_sphere", "temporal_era", "world_rule_mode", "story_elements"))


def _profile(client: TestClient, book: str) -> dict:
    profile = client.get(f"{book}/setting_profile").json()
    return {key: profile[key] for key in CHOICE}


def test_changing_the_setting_after_accepting_reaches_the_book(client, ai) -> None:
    book = _with_direction(client, ai)
    ai.replies.append(_setting())
    _suggest(client, book)
    _save(client, book, setting_choice_json={**CHOICE, "temporal_era": "futuristic"})
    assert _profile(client, book) == CHOICE
    _post(client, book, "accept_world")
    setup = _save(client, book, setting_choice_json={**CHOICE, "temporal_era": "pre_modern"})
    assert _profile(client, book) == {key: setup["world_draft"][key] for key in CHOICE}
    assert _profile(client, book)["temporal_era"] == "pre_modern"
    # Trả câu ấy về "chưa biết" thì lại theo gợi ý đã nhận.
    _save(client, book, setting_choice_json=CHOICE)
    assert _profile(client, book)["temporal_era"] == "contemporary_modern"


def test_ai_setting_that_clashes_with_the_author_is_left_blank(client, ai) -> None:
    book = _with_direction(client, ai)
    ai.replies.append(
        _setting(cultural_sphere="east_asian_sinosphere", temporal_era="early_modern_transitional")
    )
    _suggest(client, book)
    _save(client, book, setting_choice_json={**CHOICE, "cultural_sphere": "vn_indigenous"})
    _post(client, book, "accept_world")
    profile = _profile(client, book)
    assert (profile["cultural_sphere"], profile["temporal_era"]) == ("vn_indigenous", None)


def test_people_use_the_chosen_setting_when_the_world_is_skipped(client, ai) -> None:
    choice = {
        **CHOICE,
        "cultural_sphere": "east_asian_sinosphere",
        "temporal_era": "pre_modern",
        "world_rule_mode": "martial_arts",
    }
    book = _with_direction(client, ai, setting_choice_json=choice)
    _save(client, book, current_step="character")
    pairs = _post(client, book, "accept_people")["people_draft"]["pairs"]
    assert _profile(client, book) == choice
    assert next(p for p in pairs if p["relation"] == "dì út")["first"]["listener_term"] == "di mẫu"


def test_unaccepted_ai_setting_never_follows_the_people_into_the_book(client, ai) -> None:
    book = _with_direction(client, ai, setting_choice_json={**CHOICE, "temporal_era": "pre_modern"})
    ai.replies.append(_setting())
    _suggest(client, book)
    _post(client, book, "accept_people")
    assert _profile(client, book) == {**CHOICE, "temporal_era": "pre_modern"}


def test_skipping_an_old_part_never_moves_back(client, ai) -> None:
    book = _with_direction(client, ai)
    _save(client, book, current_step="opening")
    assert _save(client, book, current_step="character")["current_step"] == "opening"


@pytest.mark.parametrize(
    "changes",
    [
        {"cultural_sphere": ["vn_indigenous"]},
        {"power_system": {"mode": ["none"], "reason": "r", "fact": "f"}},
        {"entries": [{**_item("place", "Nhà"), "source": ["ai"]}]},
    ],
)
def test_wrong_types_from_the_ai_never_crash(client, ai, changes: dict) -> None:
    book = _with_direction(client, ai)
    ai.replies += [_setting(**changes), _setting()]
    assert _suggest(client, book)["world_draft"]["items"]


def test_an_age_the_book_cannot_hold_is_left_blank(client, ai) -> None:
    people = copy.deepcopy(PEOPLE)
    people[1]["age"] = 30000
    book = _with_direction(client, ai, people=people)
    assert _post(client, book, "accept_people")["people_draft"]["people"][1]["age"] is None


# ---------------------------------------------------------------- Chọn xưng hô cho cả hai chiều


@pytest.fixture(scope="module")
def pair_db(tmp_path_factory):
    connection = storage.open_database(str(tmp_path_factory.mktemp("pair") / "pair.db"))
    storage.apply_migrations(connection)
    yield connection
    connection.close()


@pytest.mark.parametrize(
    ("role", "first", "second", "is_guess"),
    [
        # Chỉ ghi một bên: bên kia lấy vai đi cặp, hai chiều phải khớp nhau.
        ("sư phụ", "con/sư phụ", "ta/con", False),
        ("sư huynh", "em/sư huynh", "anh/sư muội", False),
        ("kẻ thù", "ta/ngươi", "ta/ngươi", False),
        ("vua", "thần/bệ hạ", "bổn vương/khanh", False),
        # Chữ "khách" nằm trong một vai khác: không lấy cách gọi của quán trọ, đoán theo tuổi và nói rõ.
        ("khách thuê", "tại hạ/công tử", "tại hạ/cô nương", True),
        ("chủ nhà — khách thuê", "tại hạ/công tử", "tại hạ/cô nương", True),
        ("khách bán nhà — người môi giới", "tại hạ/công tử", "tại hạ/cô nương", True),
        # Đúng là khách với người bán thì vẫn theo quan hệ.
        ("tiểu nhị", "ta/tiểu nhị", "tiểu nhân/khách quan", False),
    ],
)
def test_both_ways_come_from_the_same_relation(pair_db, role, first, second, is_guess) -> None:
    book_id = storage.create_book(pair_db, "T", "")["id"]
    world.update_setting_profile(
        pair_db,
        book_id,
        {"cultural_sphere": "east_asian_sinosphere", "temporal_era": "pre_modern", "world_rule_mode": "martial_arts"},
    )
    an = world.create_character(pair_db, book_id, {"name": "An", "gender": "female", "age": 30})["id"]
    binh = world.create_character(pair_db, book_id, {"name": "Bình", "gender": "male", "age": 34})["id"]
    ends = (an, binh) if "—" in role else (binh, an)
    world.create_relation(
        pair_db, book_id, {"from_character_id": ends[0], "to_character_id": ends[1], "bond_role": role}
    )
    pair = world.suggest_address_pair(pair_db, book_id, an, binh)
    assert ["/".join(pair[side].values()) for side in ("first", "second")] == [first, second]
    assert pair["age_fallback"] is is_guess


@pytest.mark.parametrize(
    ("setting", "role", "people", "first", "second"),
    [
        # Bạn thân thời xưa: người lớn tuổi hơn là huynh hoặc tỷ ở cả hai chiều.
        ("xua", "bạn thân", ("female", 18, "female", 18), "tỷ/muội", "muội/tỷ"),
        ("xua", "bạn thân", ("female", 20, "male", 25), "muội/huynh", "huynh/muội"),
        # Vai ghi bằng lời thường thì lấy đúng từ xưa của vai ấy.
        ("xua", "cậu ruột — cháu gái", ("female", 28, "male", 51), "cháu/cữu phụ", "ta/cháu"),
        # Người lạ cách nhau một thế hệ thì theo tuổi.
        ("xua", "người lạ", ("male", 22, "female", 70), "vãn bối/tiền bối", "ta/tiểu hữu"),
        ("xua", "người lạ", ("male", 22, "female", 25), "tại hạ/cô nương", "tại hạ/công tử"),
        # "Chủ nhà" cho thuê không phải chủ nhà gọi người ở.
        ("viet_xua", "khách thuê — chủ nhà", ("female", 30, "male", 59), "cháu/chú", "chú/cháu"),
    ],
)
def test_old_time_terms_fit_age_and_role(pair_db, setting, role, people, first, second) -> None:
    book_id = storage.create_book(pair_db, "T", "")["id"]
    sphere = "east_asian_sinosphere" if setting == "xua" else "vn_indigenous"
    world.update_setting_profile(
        pair_db,
        book_id,
        {"cultural_sphere": sphere, "temporal_era": "pre_modern", "world_rule_mode": "mundane_realistic"},
    )
    an, binh = (
        world.create_character(pair_db, book_id, {"name": name, "gender": gender, "age": age})["id"]
        for name, gender, age in (("An", *people[:2]), ("Bình", *people[2:]))
    )
    world.create_relation(
        pair_db, book_id, {"from_character_id": binh, "to_character_id": an, "bond_role": role}
    )
    pair = world.suggest_address_pair(pair_db, book_id, an, binh)
    assert ["/".join(pair[side].values()) for side in ("first", "second")] == [first, second]
