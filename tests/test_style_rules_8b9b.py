"""Kiểm thử X1 (GD8b-NV09b): bộ luật máy, danh sách tránh tối đa 12 cặp, điều kiện sẵn sàng."""

from __future__ import annotations

from pathlib import Path
import threading
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app import preset as preset_module
from app import storage
from app import style_check
from app import world
from app.pipeline import refine as refine_module
from app.repetition_check import chapter_stat
from tests.test_settings_8b9a import _base_config_toml, _make_client

_CHIEC_TEXT = "Nàng nhặt chiếc nón, chiếc khăn, chiếc áo rồi quay vào nhà."
_STORY_TEXT = "Như đã kể, Lan vốn không phải người dễ bỏ cuộc."


def _setup(tmp_path: Path, config_text: str | None = "") -> tuple[TestClient, Any, int]:
    # Trần đầu ra đủ rộng để dòng "Model cho các vai" không báo trần thấp (có ca riêng ở test_fixes_8b10.py)
    roomy = _base_config_toml().replace("max_output_tokens = 8192", "max_output_tokens = 40000")
    text = roomy if config_text == "" else config_text
    client, db_path, _cfg = _make_client(tmp_path, config_text=text)
    book_id = client.post("/api/books", json={"title": "Bến đò"}).json()["id"]
    return client, storage.open_database(db_path), book_id


def _put_preset(client: TestClient, config: dict[str, Any], book_id: int | None = None) -> Any:
    url = "/api/presets" if book_id is None else f"/api/presets?book_id={book_id}"
    return client.put(url, json={"config_json": config})


def _rule_ids(findings: list[dict[str, Any]]) -> set[str]:
    return {item["rule_id"] for item in findings}


# ---------------------------------------------------------------- Bộ luật


def test_every_rule_has_its_own_readable_title() -> None:
    rules = style_check.load_rules()
    titles = [rule.title for rule in rules]
    assert len(rules) == 85
    assert len(set(titles)) == 85
    for rule in rules:
        assert 0 < len(rule.title) <= 60, rule.id
        assert rule.id not in rule.title and rule.error_code not in rule.title
        assert "‰" not in rule.title and "≥" not in rule.title


def test_list_style_rules_api(tmp_path: Path) -> None:
    client, _conn, _book = _setup(tmp_path)
    data = client.get("/api/style_rules").json()
    by_id = {item["id"]: item for item in data["rules"]}
    assert len(by_id) == 85
    assert "counted_pronouns" not in data
    assert by_id["NGKE_005"]["refine_authority"] == "must"
    assert by_id["SAO_001"]["refine_authority"] == "may"
    assert by_id["CHU_CHIEC"]["refine_authority"] == "note"
    assert by_id["HONG_006"]["refine_authority"] == "note"
    assert by_id["NGKE_005"]["fix_hint"] == "Bỏ câu"
    groups: dict[str, int] = {}
    for item in data["rules"]:
        groups[item["rule_group"]] = groups.get(item["rule_group"], 0) + 1
    assert groups == {
        "broken": 6,
        "convert": 10,
        "cooccur": 5,
        "density": 13,
        "pattern": 19,
        "phrase": 12,
        "position": 3,
        "repeat": 1,
        "world_mismatch": 16,
    }


def test_rule_switches_follow_global_one_rule_at_a_time(tmp_path: Path) -> None:
    client, conn, book_id = _setup(tmp_path)
    assert _put_preset(client, {"rule_switches": {"BS_05": False}}, book_id).status_code == 200
    assert _put_preset(client, {"rule_switches": {"SAO_001": False, "MT005": False}}).status_code == 200
    assert _put_preset(
        client, {"rule_switches": {"BS_05": False, "MT005": True}}, book_id
    ).status_code == 200
    options = preset_module.get_style_check_options(
        preset_module.get_effective_preset(conn, book_id)
    )
    assert options["disabled_rule_ids"] == {"BS_05", "SAO_001"}


def test_preset_validation_of_rule_switches(tmp_path: Path) -> None:
    client, _conn, book_id = _setup(tmp_path)
    res = _put_preset(client, {"rule_switches": {"LUAT_DA_BO": False, "BS_05": False}}, book_id)
    assert res.json()["config_json"]["rule_switches"] == {"BS_05": False}
    assert _put_preset(client, {"rule_switches": {"BS_05": "tắt"}}, book_id).status_code == 400
    assert _put_preset(client, {"rule_switches": []}, book_id).status_code == 400
    # Tên cũ của một luật không phải mã luật.
    res = _put_preset(client, {"rule_switches": {"MT002": False}}, book_id)
    assert res.json()["config_json"]["rule_switches"] == {}


def test_saved_chapter_uses_switches_everywhere(tmp_path: Path) -> None:
    client, conn, book_id = _setup(tmp_path)
    chapter = storage.create_chapter(conn, book_id, "Một")
    text = f"{_STORY_TEXT}\n\n{_CHIEC_TEXT}"
    version = storage.save_chapter_content(conn, chapter["id"], text)
    chapter_version_id = version["id"]

    def _run_all() -> tuple[set[str], float]:
        # Chưa quét lần nào: bước Sửa văn tự quét trong bộ nhớ; sau đó mới quét và ghi như lúc lưu.
        conn.execute("DELETE FROM finding")
        conn.commit()
        refine_scan = refine_module._load_or_scan_draft_findings(
            conn, storage.get_chapter(conn, chapter["id"]), chapter_version_id, text
        )
        gate_scan, _count = refine_module._scan_all_style_findings_in_memory(
            conn, storage.get_chapter(conn, chapter["id"]), text
        )
        saved = style_check.check_chapter_version(conn, chapter_version_id)
        stat = chapter_stat.record_chapter_stat(conn, chapter_version_id)
        ids = {f.rule_id for f in saved.findings}
        assert _rule_ids(storage.list_findings(conn, chapter["id"])) == ids
        assert _rule_ids(refine_scan) == ids
        assert {f.rule_id for f in gate_scan} == ids
        return ids, stat["block_per_1000"]

    before = _run_all()
    assert {"NGKE_005", "CHU_CHIEC"} <= before[0]
    assert before[1] > 0

    _put_preset(client, {"rule_switches": {"NGKE_005": False}}, book_id)
    after = _run_all()
    assert "NGKE_005" not in after[0]
    assert "CHU_CHIEC" in after[0], "Luật không tắt vẫn được nhắc"
    assert after[1] == 0

    # Quét khi luật đang bật, tắt luật rồi mới sửa văn: phát hiện cũ không được gửi đi sửa.
    _put_preset(client, {}, book_id)
    style_check.check_chapter_version(conn, chapter_version_id)
    _put_preset(client, {"rule_switches": {"NGKE_005": False}}, book_id)
    assert "NGKE_005" in _rule_ids(storage.list_findings(conn, chapter["id"]))
    old_scan = refine_module._load_or_scan_draft_findings(
        conn, storage.get_chapter(conn, chapter["id"]), chapter_version_id, text
    )
    assert "NGKE_005" not in _rule_ids(old_scan) and "CHU_CHIEC" in _rule_ids(old_scan)

    # Bật lại ở Thiết lập chung không đè lựa chọn riêng của sách.
    _put_preset(client, {"rule_switches": {"NGKE_005": True}})
    assert "NGKE_005" not in _run_all()[0]


def test_check_pasted_text(tmp_path: Path) -> None:
    client, conn, book_id = _setup(tmp_path)
    changes = conn.total_changes

    def _check(**body: Any) -> list[dict[str, Any]]:
        res = client.post("/api/style_rules/check", json=body)
        assert res.status_code == 200, res.text
        return res.json()["findings"]

    text = f"Trời <b>tối</b>.\n{_STORY_TEXT} Đoạn dán dừng giữa"
    found = _check(text=text, book_id=book_id)
    hit = next(item for item in found if item["rule_id"] == "NGKE_005")
    assert hit["matched_text"].lower() == "như đã kể"
    assert hit["before_text"] == ""
    assert hit["after_text"].startswith(", Lan vốn")
    assert not {"HONG_005", "HONG_006"} & _rule_ids(found)

    assert "NGKE_005" not in _rule_ids(_check(text=text, rule_switches={"NGKE_005": False}))
    assert "CHU_CHIEC" in _rule_ids(_check(text=_CHIEC_TEXT))
    assert _check(text="") == []

    # Chữ tổ hợp rời và ký tự ngoài BMP không làm lệch chỗ bị bắt.
    import unicodedata

    odd = unicodedata.normalize("NFD", "😀 " + _STORY_TEXT)
    hit = next(i for i in _check(text=odd) if i["rule_id"] == "NGKE_005")
    assert hit["matched_text"] == "Như đã kể" and hit["before_text"] == "😀 "

    assert client.post("/api/style_rules/check", json={"text": "a" * 20000}).status_code == 200
    long_res = client.post("/api/style_rules/check", json={"text": "a" * 20001})
    assert long_res.status_code == 400 and long_res.json()["code"] == "lu_test_long"
    assert client.post("/api/style_rules/check", json={"text": "a", "book_id": 999}).status_code == 404
    assert conn.total_changes == changes
    assert conn.execute("SELECT COUNT(*) FROM finding").fetchone()[0] == 0


def test_check_pasted_text_uses_book_setting(tmp_path: Path) -> None:
    client, _conn, book_id = _setup(tmp_path)
    client.put(
        f"/api/books/{book_id}/setting_profile",
        json={
            "cultural_sphere": "vn_indigenous",
            "temporal_era": "contemporary_modern",
            "world_rule_mode": "mundane_realistic",
        },
    )
    body = {"text": "Anh chìa tay ra: “Tại hạ là Minh, mới chuyển về đây.”"}
    with_book = client.post("/api/style_rules/check", json={**body, "book_id": book_id}).json()
    assert "BOI_MODERN_ARCHAIC_001" in _rule_ids(with_book["findings"])
    without = client.post("/api/style_rules/check", json=body).json()
    assert "BOI_MODERN_ARCHAIC_001" not in _rule_ids(without["findings"])


def test_check_pasted_text_cuts_long_context_and_skips_book_names(tmp_path: Path) -> None:
    client, conn, book_id = _setup(tmp_path)

    def _check(text: str, **body: Any) -> list[dict[str, Any]]:
        return client.post("/api/style_rules/check", json={"text": text, **body}).json()["findings"]

    lead, tail = "Bến vắng khách qua đò " * 6, " thuyền về muộn dưới chân cầu" * 6
    text = f"{lead}rồi. Như đã kể, ai cũng biết{tail}."
    hit = next(item for item in _check(text) if item["rule_id"] == "NGKE_005")
    assert hit["before_text"].startswith("…") and hit["after_text"].endswith("…")
    assert len(hit["before_text"]) <= 61 and len(hit["after_text"]) <= 61
    # Chỗ cắt không chém đôi một chữ.
    assert f" {hit['before_text'][1:]}Như đã kể{hit['after_text'][:-1]} " in text

    long_hit = next(item for item in _check("\n\n".join(["“" + "đi mãi, " * 60 + "rồi về.”"] * 4))
                    if item["rule_id"] == "THOAI_003")
    assert long_hit["matched_text"].endswith("…") and len(long_hit["matched_text"]) <= 241

    # Tên riêng của sách nhắc nhiều lần không phải là gọi thừa tên món đồ.
    names = "Cô tới xưởng dệt kim cũ xưa. Rồi xưởng dệt kim cũ xưa im lìm. Đêm, xưởng dệt kim cũ xưa sáng đèn."
    assert "NHIP_005_NGRAM" in _rule_ids(_check(names, book_id=book_id))
    world.create_character(conn, book_id, {"name": "Xưởng Dệt Kim Cũ Xưa", "tier": "support"})
    assert "NHIP_005_NGRAM" not in _rule_ids(_check(names, book_id=book_id))


# ---------------------------------------------------------------- Danh sách tránh


def test_avoid_pairs_stop_at_twelve(tmp_path: Path) -> None:
    client, conn, book_id = _setup(tmp_path)
    url = f"/api/books/{book_id}/style_avoid_pairs"
    ids = [client.post(url, json={"avoid_text": f"chữ {i}"}).json()["id"] for i in range(12)]
    full = client.post(url, json={"avoid_text": "chữ mới"})
    assert full.status_code == 409 and full.json()["code"] == "av_full"
    other = client.post("/api/books", json={"title": "Sách khác"}).json()["id"]
    res = client.post(f"/api/books/{other}/style_avoid_pairs", json={"avoid_text": "chữ mới"})
    assert res.status_code == 201, "Mỗi sách đếm riêng"
    merged = client.post(url, json={"avoid_text": "chữ 3", "prefer_text": "chữ khác"})
    assert merged.status_code == 201 and merged.json()["id"] == ids[3]
    assert client.put(f"/api/style_avoid_pairs/{ids[0]}", json={"note": "ghi"}).status_code == 200
    assert client.delete(f"/api/style_avoid_pairs/{ids[0]}").status_code == 204
    assert client.post(url, json={"avoid_text": "chữ mới"}).status_code == 201

    # Sách cũ đã có nhiều hơn 12 cặp: giữ nguyên, chỉ không thêm được.
    conn.execute(
        "INSERT INTO style_avoid_pair (book_id, avoid_text, prefer_text, note, created_at) "
        "VALUES (?, 'cặp cũ', '', '', '')",
        (book_id,),
    )
    conn.commit()
    assert len(client.get(url).json()) == 13
    assert client.post(url, json={"avoid_text": "nữa"}).status_code == 409


def test_avoid_pairs_two_adds_at_once_never_pass_twelve(tmp_path: Path) -> None:
    client, conn, book_id = _setup(tmp_path)
    db_path = tmp_path / "test.db"
    for i in range(11):
        storage.create_style_avoid_pair(conn, book_id, {"avoid_text": f"chữ {i}"})
    barrier = threading.Barrier(4)
    codes: list[str] = []

    def _add(index: int) -> None:
        own = storage.open_database(db_path)
        try:
            barrier.wait()
            storage.create_style_avoid_pair(own, book_id, {"avoid_text": f"cùng lúc {index}"})
            codes.append("ok")
        except ValueError as err:
            codes.append(getattr(err, "_error_code", "?"))
        finally:
            own.close()

    threads = [threading.Thread(target=_add, args=(i,)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(codes) == ["av_full", "av_full", "av_full", "ok"]
    assert len(client.get(f"/api/books/{book_id}/style_avoid_pairs").json()) == 12


# ---------------------------------------------------------------- Sẵn sàng


def _ready(client: TestClient, book_id: int) -> tuple[dict[str, Any], dict[str, Any]]:
    res = client.get(f"/api/books/{book_id}/readiness")
    assert res.status_code == 200, res.text
    data = res.json()
    return data, {row["condition"]: row for row in data["conditions"]}


def test_readiness_of_empty_book_without_ai(tmp_path: Path) -> None:
    client, conn, book_id = _setup(tmp_path, config_text=None)
    before = conn.execute("PRAGMA data_version").fetchone()[0]
    data, rows = _ready(client, book_id)
    assert data["next_chapter_number"] == 1 and data["active_run"] is None
    assert {k: (v["status"], v["code"]) for k, v in rows.items()} == {
        "ai_connection": ("miss", "ready_ai_miss"),
        "setting_profile": ("soon", "ready_profile_missing"),
        "main_characters": ("soon", "ready_main_none"),
        "act_plan": ("soon", "ready_act_none"),
        "writing_style": ("soon", "ready_style_empty"),
    }
    assert rows["setting_profile"]["params"]["fields"] == [
        "cultural_sphere",
        "temporal_era",
        "world_rule_mode",
    ]
    assert conn.execute("PRAGMA data_version").fetchone()[0] == before, "Chỉ đọc, không ghi"
    assert client.get("/api/books/999/readiness").status_code == 404


def test_readiness_broken_config_counts_as_no_ai(tmp_path: Path) -> None:
    client, _conn, book_id = _setup(tmp_path, config_text="[defaults\n")
    assert _ready(client, book_id)[1]["ai_connection"]["status"] == "miss"


def test_readiness_model_rows(tmp_path: Path) -> None:
    client, conn, book_id = _setup(tmp_path)
    rows = _ready(client, book_id)[1]
    assert rows["ai_connection"]["params"] == {"provider": "prov_a", "model": "model-a"}
    assert rows["role_models"]["code"] == "ready_models_ok"
    assert rows["role_models"]["params"] == {"k": 12, "own": 0}
    preset_module.update_preset(conn, book_id, {"role_models": {"refine": "model-cu", "draft": "model-a"}})
    row = _ready(client, book_id)[1]["role_models"]
    assert (row["status"], row["code"]) == ("soon", "ready_models_gone")
    assert row["params"] == {"role": "refine", "model": "model-cu"}
    preset_module.update_preset(conn, book_id, {"role_models": {"draft": "model-a"}})
    assert _ready(client, book_id)[1]["role_models"]["params"] == {"k": 12, "own": 1}

    # Model hỏng đặt ở Thiết lập chung cũng tính.
    preset_module.update_preset(conn, book_id, {})
    preset_module.update_preset(conn, None, {"role_models": {"outline": "model-cu"}})
    row = _ready(client, book_id)[1]["role_models"]
    assert (row["code"], row["params"]["role"]) == ("ready_models_gone", "outline")


@pytest.mark.parametrize(
    ("config", "role", "code"),
    [
        ({"role_models": {"card_suggest": "cu"}}, "card_suggest", "ready_models_gone_unused"),
        ({"role_models": {"refine": "cu"}, "auto_refine": False}, "refine", "ready_models_gone_unused"),
        ({"role_models": {"brief": "cu"}, "brief_enabled": False}, "brief", "ready_models_gone_unused"),
        (
            {"role_models": {"update_state": "cu"}, "update_state_enabled": False},
            "update_state",
            "ready_models_gone_unused",
        ),
        ({"role_models": {"refine": "cu", "plan_unit": "cu"}}, "refine", "ready_models_gone"),
        # Vai làm lượt viết dừng được nêu trước vai đang tắt.
        (
            {"role_models": {"refine": "cu", "summarize": "cu"}, "auto_refine": False},
            "summarize",
            "ready_models_gone",
        ),
    ],
)
def test_readiness_gone_model_only_stops_run_for_roles_it_uses(
    tmp_path: Path, config: dict[str, Any], role: str, code: str
) -> None:
    client, conn, book_id = _setup(tmp_path)
    preset_module.update_preset(conn, book_id, config)
    row = _ready(client, book_id)[1]["role_models"]
    assert (row["status"], row["code"], row["params"]["role"]) == ("soon", code, role)


def test_readiness_world_rows(tmp_path: Path) -> None:
    client, conn, book_id = _setup(tmp_path)
    client.put(
        f"/api/books/{book_id}/setting_profile",
        json={
            "cultural_sphere": "vn_indigenous",
            "temporal_era": "contemporary_modern",
            "world_rule_mode": "mundane_realistic",
        },
    )
    assert _ready(client, book_id)[1]["setting_profile"]["code"] == "ready_profile_ok"

    # Hai nhân vật phụ có trước để cặp của họ có số nhỏ hơn cặp của nhân vật Chính.
    ba = world.create_character(conn, book_id, {"name": "Ba", "tier": "support"})
    assert "address_terms" not in _ready(client, book_id)[1], "Một nhân vật thì chưa cần xưng hô"
    tu = world.create_character(conn, book_id, {"name": "Tư", "tier": "support"})
    lan = world.create_character(conn, book_id, {"name": "Lan", "tier": "main"})
    conn.execute(
        "UPDATE setting_profile SET pov_character_id = ? WHERE book_id = ?", (lan["id"], book_id)
    )
    conn.commit()
    assert _ready(client, book_id)[1]["setting_profile"]["params"]["pov_name"] == "Lan"
    row = _ready(client, book_id)[1]["main_characters"]
    assert row["code"] == "ready_main_missing"
    assert row["params"] == {"name": "Lan", "character_id": lan["id"]}
    world.update_character(conn, lan["id"], {"core_json": {"identity": "Cô giáo làng."}})
    assert _ready(client, book_id)[1]["main_characters"]["code"] == "ready_main_ok_one"
    minh = world.create_character(
        conn, book_id, {"name": "Minh", "tier": "main", "core_json": {"identity": "Lái đò."}}
    )
    rows = _ready(client, book_id)[1]
    assert rows["main_characters"]["params"] == {"k": 2}
    assert rows["address_terms"]["code"] == "ready_address_none"

    # Cặp của hai nhân vật phụ có trước, nhưng cặp có nhân vật Chính được nêu trước.
    def _term(speaker: int, listener: int) -> dict[str, Any]:
        return {
            "speaker_character_id": speaker,
            "listener_character_id": listener,
            "self_term": "tôi",
            "listener_term": "bạn",
        }

    world.create_address_term(conn, book_id, _term(ba["id"], tu["id"]))
    world.create_address_term(conn, book_id, _term(minh["id"], lan["id"]))
    row = _ready(client, book_id)[1]["address_terms"]
    assert row["code"] == "ready_address_missing"
    assert row["params"] == {"a": "Lan", "b": "Minh", "more": 1}
    world.create_address_term(conn, book_id, _term(lan["id"], minh["id"]))
    world.delete_character(conn, tu["id"])
    assert _ready(client, book_id)[1]["address_terms"]["code"] == "ready_address_ok"

    _put_preset(client, {"style_note": "Kể chậm."})
    row = _ready(client, book_id)[1]["writing_style"]
    assert row["code"] == "ready_style_ok"
    assert row["params"] == {"k": 8, "chapter_length_words": 3000, "plot_density": "balanced"}


def test_readiness_act_rows(tmp_path: Path) -> None:
    client, conn, book_id = _setup(tmp_path)
    arc = world.create_plot_unit(conn, book_id, {"level": "arc", "title": "Một"})
    act = world.create_plot_unit(
        conn, book_id, {"level": "act", "parent_id": arc["id"], "title": "Lũ về", "planned_chapters": 3}
    )
    chapter = storage.create_chapter(conn, book_id, "Một")
    world.set_chapter_plot_unit(conn, chapter["id"], act["id"])
    rows = _ready(client, book_id)[1]
    assert rows["act_plan"]["code"] == "ready_act_missing"
    assert rows["act_plan"]["params"] == {
        "act": 1,
        "next": 1,
        "fields": ["purpose", "turn", "stage_notes"],
    }
    assert (rows["act_cast"]["status"], rows["act_cast"]["params"]) == ("soon", {"act": 1, "k": 0})

    lan = world.create_character(conn, book_id, {"name": "Lan", "tier": "main"})
    world.update_plot_unit(
        conn,
        act["id"],
        {
            "purpose": "Đưa Lan rời làng.",
            "turn": "Đê vỡ.",
            "stage_notes": "(1 chương): Nước lên\n(2 chương): Đê vỡ",
            "cast_json": {"focus": [lan["id"]], "may_appear": [], "absent": []},
        },
    )
    rows = _ready(client, book_id)[1]
    assert rows["act_plan"]["code"] == "ready_act_ok"
    assert rows["act_plan"]["params"] == {
        "act": 1,
        "next": 1,
        "k": 2,
        "stage": 1,
        "title": "Nước lên",
    }
    assert rows["act_cast"]["code"] == "ready_cast_ok"

    storage.save_chapter_content(conn, chapter["id"], "Lan mở cửa.")
    data, rows = _ready(client, book_id)
    assert data["next_chapter_number"] == 2
    assert rows["act_plan"]["params"]["stage"] == 2

    for notes in ("Nước lên\nĐê vỡ", "Nước lên\n(3 chương): Đê vỡ"):
        world.update_plot_unit(conn, act["id"], {"stage_notes": notes})
        assert _ready(client, book_id)[1]["act_plan"]["code"] == "ready_act_ok_no_stage"

    # Chặng nào cũng ghi số chương mà chương sắp viết đã qua chặng cuối.
    world.update_plot_unit(conn, act["id"], {"stage_notes": "(1 chương): Nước lên"})
    row = _ready(client, book_id)[1]["act_plan"]
    assert (row["status"], row["code"]) == ("ok", "ready_act_past_stages")
    assert row["params"] == {"act": 1, "next": 2, "k": 1, "last": 1}

    # Chương sắp viết đã tạo mà không gắn hồi nào.
    second = storage.create_chapter(conn, book_id, "Hai")
    conn.execute("UPDATE chapter SET plot_unit_id = NULL WHERE id = ?", (second["id"],))
    conn.commit()
    rows = _ready(client, book_id)[1]
    assert rows["act_plan"]["code"] == "ready_act_none"
    assert "act_cast" not in rows


def test_readiness_first_chapter_of_act_without_planned_count(tmp_path: Path) -> None:
    client, conn, book_id = _setup(tmp_path)
    arc = world.create_plot_unit(conn, book_id, {"level": "arc", "title": "Một"})
    world.create_plot_unit(
        conn,
        book_id,
        {
            "level": "act",
            "parent_id": arc["id"],
            "title": "Lũ về",
            "purpose": "Đưa Lan rời làng.",
            "turn": "Đê vỡ.",
            "stage_notes": "(2 chương): Nước lên\n(1 chương): Đê vỡ",
        },
    )
    row = _ready(client, book_id)[1]["act_plan"]
    assert row["code"] == "ready_act_ok"
    assert (row["params"]["stage"], row["params"]["title"]) == (1, "Nước lên")


def _add_act(conn: Any, book_id: int, arc_id: int, stage_notes: str, **fields: Any) -> int:
    payload = {
        "level": "act",
        "parent_id": arc_id,
        "title": "Hồi",
        "purpose": "Đưa Lan rời làng.",
        "turn": "Đê vỡ.",
        "stage_notes": stage_notes,
        **fields,
    }
    return world.create_plot_unit(conn, book_id, payload)["id"]


def test_readiness_stage_when_earlier_act_is_still_planned(tmp_path: Path) -> None:
    client, conn, book_id = _setup(tmp_path)
    arc_id = world.create_plot_unit(conn, book_id, {"level": "arc", "title": "Một"})["id"]
    _add_act(conn, book_id, arc_id, "(3 chương): Chưa viết", planned_chapters=3)
    second = _add_act(conn, book_id, arc_id, "(1 chương): Mở\n(1 chương): Kết", planned_chapters=2)
    world.open_plot_unit(conn, second)
    for number, stage in ((1, 1), (2, 2)):
        row = _ready(client, book_id)[1]["act_plan"]
        assert (row["code"], row["params"]["next"]) == ("ready_act_ok", number)
        assert (row["params"]["act"], row["params"]["stage"]) == (2, stage)
        chapter = storage.create_chapter(conn, book_id, f"Chương {number}")
        assert _ready(client, book_id)[1]["act_plan"] == row, "Tạo chương xong vẫn cùng một chặng"
        storage.save_chapter_content(conn, chapter["id"], "Lan mở cửa.")


def test_readiness_stage_when_act_chapters_are_not_consecutive(tmp_path: Path) -> None:
    client, conn, book_id = _setup(tmp_path)
    arc_id = world.create_plot_unit(conn, book_id, {"level": "arc", "title": "Một"})["id"]
    first = _add_act(conn, book_id, arc_id, "(2 chương): Mở\n(1 chương): Kết")
    second = _add_act(conn, book_id, arc_id, "(1 chương): Khác")

    def _write_chapter() -> None:
        chapter = storage.create_chapter(conn, book_id, "Chương")
        storage.save_chapter_content(conn, chapter["id"], "Lan mở cửa.")

    _write_chapter()
    _write_chapter()
    world.close_plot_unit(conn, first)
    _write_chapter()
    world.close_plot_unit(conn, second)
    world.reopen_plot_unit(conn, first)
    # Hồi 1 có chương 1, 2; chương 4 là chương thứ ba của hồi.
    row = _ready(client, book_id)[1]["act_plan"]
    assert row["code"] == "ready_act_ok"
    assert row["params"] == {"act": 1, "next": 4, "k": 2, "stage": 2, "title": "Kết"}
    _write_chapter()
    row = _ready(client, book_id)[1]["act_plan"]
    assert row["code"] == "ready_act_past_stages"
    assert row["params"] == {"act": 1, "next": 5, "k": 2, "last": 4}


def test_readiness_past_stages_when_last_stage_has_multiple_chapters(tmp_path: Path) -> None:
    """Chặng cuối có nhiều hơn 1 chương: last phải là chương cuối của chặng ấy."""
    client, conn, book_id = _setup(tmp_path)
    arc_id = world.create_plot_unit(conn, book_id, {"level": "arc", "title": "Một"})["id"]
    _add_act(conn, book_id, arc_id, "(1 chương): Mở\n(3 chương): Kết")
    for idx in range(1, 5):
        chapter = storage.create_chapter(conn, book_id, f"Chương {idx}")
        storage.save_chapter_content(conn, chapter["id"], "Lan mở cửa.")
    row = _ready(client, book_id)[1]["act_plan"]
    assert (row["status"], row["code"]) == ("ok", "ready_act_past_stages")
    assert row["params"] == {"act": 1, "next": 5, "k": 2, "last": 4}


@pytest.mark.parametrize(
    ("status", "failed", "code"),
    [
        ("awaiting_outline_approval", None, "ready_outline_wait"),
        ("error", "drafting", "ready_run_error"),
        ("drafting", None, None),
        ("done", None, None),
    ],
)
def test_readiness_run_rows(
    tmp_path: Path, status: str, failed: str | None, code: str | None
) -> None:
    client, conn, book_id = _setup(tmp_path)
    chapter = storage.create_chapter(conn, book_id, "Một")
    conn.execute(
        "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
        "VALUES (?, '', ?, ?, '', '2026-12-23T00:00:00+07:00')",
        (chapter["id"], status, failed),
    )
    conn.commit()
    data, rows = _ready(client, book_id)
    if code is None:
        assert "writing_run" not in rows
    else:
        assert rows["writing_run"]["status"] == "wait"
        assert rows["writing_run"]["code"] == code
        assert rows["writing_run"]["params"]["chapter_id"] == chapter["id"]
    if status == "done":
        assert data["active_run"] is None
    else:
        assert data["active_run"]["status"] == status


def test_readiness_picks_the_right_run(tmp_path: Path) -> None:
    client, conn, book_id = _setup(tmp_path)
    ids = [storage.create_chapter(conn, book_id, title)["id"] for title in ("Một", "Hai", "Ba")]

    def _run(chapter_id: int, status: str) -> None:
        conn.execute(
            "INSERT INTO writing_run (chapter_id, direction, status, failed_status, error, created_at) "
            "VALUES (?, '', ?, NULL, '', '2026-12-23T00:00:00+07:00')",
            (chapter_id, status),
        )
        conn.commit()

    for chapter_id in ids[:2]:
        storage.save_chapter_content(conn, chapter_id, "Lan mở cửa.")
    _run(ids[0], "error")
    data, rows = _ready(client, book_id)
    assert data["active_run"] is None and "writing_run" not in rows, "Lượt lỗi ở chương giữa"
    _run(ids[1], "awaiting_outline_approval")
    _run(ids[2], "error")
    data, rows = _ready(client, book_id)
    assert data["active_run"]["chapter_id"] == ids[2], "Lấy lượt của chương sau cùng"
    assert rows["writing_run"]["params"]["step"] == "outlining"


def test_readiness_previous_chapter_needs_resave(tmp_path: Path) -> None:
    client, conn, book_id = _setup(tmp_path)
    chapter = storage.create_chapter(conn, book_id, "Một")
    first = storage.save_chapter_content(conn, chapter["id"], "Lan mở cửa.")
    conn.execute(
        "UPDATE chapter SET summarized_chapter_version_id = ? WHERE id = ?",
        (first["id"], chapter["id"]),
    )
    conn.commit()
    assert "previous_resave" not in _ready(client, book_id)[1]
    storage.save_chapter_content(conn, chapter["id"], "Lan đóng cửa.")
    row = _ready(client, book_id)[1]["previous_resave"]
    assert (row["status"], row["code"]) == ("wait", "ready_resave")
    assert row["params"] == {"n": 1, "next": 2, "chapter_id": chapter["id"]}

    # Chữ đã khớp biên niên nhưng sổ của chương vừa bị hoàn tác thì vẫn cần lưu lại.
    conn.execute(
        "UPDATE chapter SET summarized_chapter_version_id = current_chapter_version_id, "
        "ledger_undone_pending = 1 WHERE id = ?",
        (chapter["id"],),
    )
    conn.commit()
    assert _ready(client, book_id)[1]["previous_resave"]["code"] == "ready_resave"


def test_providers_expose_config_role_models(tmp_path: Path) -> None:
    client, _conn, _book = _setup(tmp_path)
    assert client.get("/api/providers").json()["default_role_models"] == {"draft": "model-b"}
