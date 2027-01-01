"""Kiểm thử GĐ8d 8d.4b: mục Sổ thiết lập theo cảnh (Q261) và điều đổi sau hồi ở gói lập dàn ý (Q262)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from app.context_pack import build_context_pack
from app.pipeline import (
    approve_outline,
    create_writing_run,
    get_chapter_plan,
    list_writing_steps,
)
from app.pipeline.brief import build_brief_packet
from app.pipeline.draft import build_draft_packet
from app.preset import get_effective_preset
from app.world import (
    create_lore_entry,
    create_plot_unit,
    delete_lore_entry,
    list_lore_entries,
    strip_entity_ids,
    update_lore_entry,
)
from tests.test_open_beats import (
    _TEST_AI_CONFIG,
    _make_queued_transport,
    _make_sample_outline,
    _seed_book,
)

INDEX_TITLE = "## Thông tin thế giới có thể lấy ra"
CHAPTER_TITLE = "## Thông tin thế giới cho chương này"


@pytest.fixture
def env(tmp_path: Path):
    data = _seed_book(tmp_path)
    yield data
    data["conn"].close()


def _lore(env: dict[str, Any], title: str, content: str = "", **fields: Any) -> str:
    entry = create_lore_entry(
        env["conn"], env["book_id"], {"title": title, "content": content, **fields}
    )
    return f"L-{entry['id']}"


def _outline(env: dict[str, Any], *scene_lore: Any) -> dict[str, Any]:
    outline = _make_sample_outline(env["lan_ref"], env["minh_ref"], env["thread_ref"])
    for scene, value in zip(outline["scenes"], scene_lore):
        if value is not None:
            scene["lore_ids"] = value
    return outline


def _run_outline(env: dict[str, Any], outline: dict[str, Any]) -> dict[str, Any]:
    """Chạy vai lập dàn ý; trả dàn ý đã chốt, lượt viết, nhật ký gói và chữ đã gửi."""
    transport, recorded = _make_queued_transport(
        [{"content": json.dumps(outline, ensure_ascii=False)}]
    )
    run = create_writing_run(
        env["conn"], env["ch1_id"], "Đi bến đò.", config=_TEST_AI_CONFIG, transport=transport
    )
    assert run["status"] == "awaiting_outline_approval"
    assert len(recorded) == 1, "không được gọi lại AI vì lore_ids"
    row = env["conn"].execute(
        "SELECT gate_results_json, packet_log_json FROM writing_step WHERE role = 'outline'"
    ).fetchone()
    return {
        "run": run,
        "outline": json.loads(row[0])[0]["normalized_outline"],
        "log": json.loads(row[1]),
        "sent": "\n".join(m["content"] for m in recorded[0]["messages"]),
    }


def _chosen(outline: dict[str, Any]) -> list[Any]:
    return [scene.get("lore_ids") for scene in outline["scenes"]]


def _approve(env: dict[str, Any], outline: dict[str, Any]) -> None:
    """Lưu thẳng dàn ý đã duyệt để dựng gói của hai vai sau."""
    env["conn"].execute(
        "INSERT INTO chapter_plan (chapter_id, outline_json, approved_at, created_at) "
        "VALUES (?, ?, '2026-12-23', '2026-12-23') "
        "ON CONFLICT(chapter_id) DO UPDATE SET outline_json = excluded.outline_json",
        (env["ch1_id"], json.dumps(outline, ensure_ascii=False)),
    )
    env["conn"].commit()


def _packets(env: dict[str, Any], outline: dict[str, Any], **budget: int) -> dict[str, Any]:
    _approve(env, outline)
    preset = get_effective_preset(env["conn"], env["book_id"])
    preset = {**preset, "context_budget_chars": {**preset["context_budget_chars"], **budget}}
    return {
        "brief": build_brief_packet(env["conn"], env["ch1_id"], preset),
        "draft": build_draft_packet(env["conn"], env["ch1_id"], outline, preset),
    }


def _user(packet: Any) -> str:
    return packet.messages[1]["content"]


def _block(packet: Any) -> str:
    return next((b.content for b in packet.blocks if b.group == "scene_lore_entries"), "")


# ---------------------------------------------------------------- Lập dàn ý


def test_outline_gets_only_the_short_index(env) -> None:
    ranked = _lore(env, "Nhất Mạch", "Người ở bậc này nhanh hơn thường.\nCâu hai chỉ cho người viết.")
    long = _lore(env, "Chợ nổi", "x" * 400)
    _lore(env, "Nhà cổ", "")
    _lore(env, "Mật thất", "Dưới giếng.", author_only=1)
    _lore(env, "Linh khí", "Đất trời có linh khí.", always_include=1)
    pack = build_context_pack(env["conn"], env["ch1_id"], "outline")
    text = next(s["text"] for s in pack["sections"] if s["section"] == "lore_index")
    lines = text.splitlines()
    assert lines[0] == INDEX_TITLE
    assert lines[1] == f"- {long} Chợ nổi: " + "x" * 149 + "…"
    assert lines[2:] == [f"- {ranked} Nhất Mạch: Người ở bậc này nhanh hơn thường."]
    assert "Câu hai" not in pack["text"] and "Mật thất" not in pack["text"]
    assert pack["text"].count("Đất trời có linh khí.") == 1


def test_no_index_block_when_nothing_to_choose(env) -> None:
    _lore(env, "Linh khí", "Đất trời có linh khí.", always_include=1)
    pack = build_context_pack(env["conn"], env["ch1_id"], "outline")
    assert INDEX_TITLE not in pack["text"]
    result = _run_outline(env, _outline(env, ["L-1"], None))
    assert _chosen(result["outline"]) == [None, None]


def test_index_is_cut_before_always_sent_entries(env) -> None:
    for n in range(20):
        _lore(env, f"Nơi số {n:02d}", "a" * 100)
    _lore(env, "Linh khí", "Đất trời có linh khí.", always_include=1)
    full = len(build_context_pack(env["conn"], env["ch1_id"], "outline")["text"])
    pack = build_context_pack(env["conn"], env["ch1_id"], "outline", budget_chars=full - 500)
    sections = {s["section"]: s for s in pack["sections"]}
    assert sections["lore_index"]["status"] == "trimmed"
    assert sections["lore_index"]["dropped_items"] == 5
    assert sections["lore_entries"]["status"] == "sent"


def test_ai_choice_is_kept_and_unknown_ids_are_dropped(env) -> None:
    a, b = _lore(env, "Nhất Mạch", "Bậc đầu."), _lore(env, "Nhị Mạch", "Bậc hai.")
    secret = _lore(env, "Mật thất", "Dưới giếng.", author_only=1)
    always = _lore(env, "Linh khí", "Có linh khí.", always_include=1)
    result = _run_outline(env, _outline(env, [f"{b} (Nhị Mạch)", a.lower(), b, "L-999", secret, always], "rác"))
    assert _chosen(result["outline"]) == [[b, a], []]
    assert '"lore_ids": ["mã mục"]' in result["sent"]
    assert [(x["lore_id"], x["status"]) for x in result["log"]["lore_index"]] == [(a, "sent"), (b, "sent")]


@pytest.mark.parametrize("value", [None, 7, {}, [None, 1.5, {"id": 1}], True])
def test_odd_lore_ids_never_fail_the_outline(env, value) -> None:
    _lore(env, "Nhất Mạch", "Bậc đầu.")
    outline = _outline(env)
    outline["scenes"][0]["lore_ids"] = value
    assert _chosen(_run_outline(env, outline)["outline"]) == [[], []]


def test_names_in_scene_text_are_added_once(env) -> None:
    dock = _lore(env, "Khu Bến Đò", "Bến cũ.")
    ledger = _lore(env, "cuốn sổ giao nhận", "Sổ của kho.")
    _lore(env, "Rương", "Một tiếng nên không so tên.")
    _lore(env, "Cuốn sổ giao", "Trùng một phần nhưng vẫn trọn từ.", always_include=1)
    _lore(env, "uốn sổ", "Không trọn từ.")
    _lore(env, "Cuốn sổ gi", "Không trọn từ ở cuối.")
    outline = _outline(env)
    outline["scenes"][0]["location"] = "Cổng khu bến  đò"
    outline["scenes"][0]["purpose"] = "Mở rương."
    result = _run_outline(env, outline)
    assert _chosen(result["outline"]) == [[dock], [ledger]]


# ---------------------------------------------------------------- Bản giao, viết chương


def test_each_role_gets_exactly_the_chosen_entries(env) -> None:
    a = _lore(env, "Nhất Mạch", "Bậc đầu.\nĐoạn hai của bậc đầu.")
    b = _lore(env, "Sòng bạc", "Mở suốt đêm.")
    _lore(env, "Núi xa", "Không ai chọn.")
    packets = _packets(env, _outline(env, [a], [b, a]))
    for role, packet in packets.items():
        assert _block(packet) == (
            f"{CHAPTER_TITLE}\n"
            "- Nhất Mạch (cảnh 1, 2): Bậc đầu.\nĐoạn hai của bậc đầu.\n"
            "- Sòng bạc (cảnh 2): Mở suốt đêm."
        ), role
        assert _user(packet).count("Bậc đầu.") == 1, role
        assert "Không ai chọn" not in packet.text, role
        assert "lore_ids" not in packet.text, role
        assert not re.search(r"\bL-\d", packet.text), role
        assert [(x["lore_id"], x["scenes"], x["status"]) for x in packet.packet_log["scene_lore_entries"]] == [
            (a, [1, 2], "sent"),
            (b, [2], "sent"),
        ], role


@pytest.mark.parametrize("scene_lore", [(None, None), ([], [])])
def test_nothing_chosen_leaves_packets_as_before(env, scene_lore) -> None:
    before = {role: p.messages for role, p in _packets(env, _outline(env)).items()}
    _lore(env, "Kho hàng", "Có tên trong chữ của cảnh nhưng tác giả đã bỏ.")
    after = _packets(env, _outline(env, *scene_lore))
    assert {role: p.messages for role, p in after.items()} == before
    assert all("scene_lore_entries" not in p.packet_log for p in after.values())


def test_changes_after_approval_are_read_when_sending(env) -> None:
    refs = {
        name: _lore(env, name, f"Nội dung {name}.")
        for name in ("Còn đó", "Bị xóa", "Thành bí mật", "Hết chữ", "Luôn gửi")
    }
    ids = {name: int(ref[2:]) for name, ref in refs.items()}
    outline = _outline(env, [*refs.values(), "L-999"], [])
    conn = env["conn"]
    update_lore_entry(conn, ids["Còn đó"], {"content": "Chữ mới."})
    delete_lore_entry(conn, ids["Bị xóa"])
    update_lore_entry(conn, ids["Thành bí mật"], {"author_only": 1})
    update_lore_entry(conn, ids["Hết chữ"], {"content": ""})
    update_lore_entry(conn, ids["Luôn gửi"], {"always_include": 1})
    for role, packet in _packets(env, outline).items():
        assert _block(packet) == f"{CHAPTER_TITLE}\n- Còn đó (cảnh 1): Chữ mới.", role
        assert "Thành bí mật" not in packet.text, role


def test_entries_of_another_book_are_never_sent(env) -> None:
    from app.storage import create_book

    other = create_book(env["conn"], "Sách khác")["id"]
    entry = create_lore_entry(env["conn"], other, {"title": "Của sách khác", "content": "Lạc."})
    for packet in _packets(env, _outline(env, [f"L-{entry['id']}"])).values():
        assert _block(packet) == ""


def test_too_long_packets_drop_last_scene_first_then_always_sent(env) -> None:
    first, both = _lore(env, "Mục đầu", "a" * 3000), _lore(env, "Mục chung", "b" * 3000)
    last = _lore(env, "Mục cuối", "c" * 3000)
    _lore(env, "Linh khí", "d" * 3000, always_include=1)
    outline = _outline(env, [first, both], [last, both])
    full = {role: len(p.text) for role, p in _packets(env, outline).items()}

    cut = _packets(env, outline, **{role: n - 100 for role, n in full.items()})
    for role, packet in cut.items():
        assert "a" * 3000 in packet.text and "b" * 3000 in packet.text, role
        assert "c" * 3000 not in packet.text, role
        assert [x["status"] for x in packet.packet_log["scene_lore_entries"]] == ["sent", "sent", "dropped"], role
        assert {"group": "scene_lore_entries", "line": f"{last} Mục cuối"} in packet.packet_log["dropped_items"]
    assert "d" * 3000 in cut["draft"].text

    none = _packets(env, outline, **{role: n - 8000 for role, n in full.items()})
    for role, packet in none.items():
        assert CHAPTER_TITLE not in _user(packet), role
        assert {x["status"] for x in packet.packet_log["scene_lore_entries"]} == {"dropped"}, role
    assert "d" * 3000 in none["draft"].text
    assert "d" * 3000 not in _packets(env, outline, draft=full["draft"] - 9500)["draft"].text


def test_author_removal_survives_the_whole_run(env) -> None:
    """Bỏ mục ở màn Duyệt dàn ý thì mục không quay lại, dù tên có trong chữ của cảnh."""
    kept, removed = _lore(env, "Nhất Mạch", "Chữ giữ lại."), _lore(env, "Kho hàng", "Chữ đã bỏ.")
    result = _run_outline(env, _outline(env, [kept]))
    outline = result["outline"]
    assert _chosen(outline) == [[kept], [removed]]
    outline["scenes"][1]["lore_ids"] = []
    transport, recorded = _make_queued_transport([{"content": "{}"}, {"content": "{}"}, {"content": "Lan đi."}])
    approve_outline(
        env["conn"], result["run"]["id"], outline, config=_TEST_AI_CONFIG, transport=transport
    )
    assert _chosen(get_chapter_plan(env["conn"], env["ch1_id"])["outline_json"]) == [[kept], []]
    roles = [s["role"] for s in list_writing_steps(env["conn"], chapter_id=env["ch1_id"])]
    assert {"brief", "draft"} <= set(roles)
    bodies = ["\n".join(m["content"] for m in body["messages"]) for body in recorded]
    with_lore = [body for body in bodies if "Chữ giữ lại." in body]
    assert len(with_lore) >= 2
    assert not any("Chữ đã bỏ." in body for body in bodies)


def test_lore_codes_are_removed_from_author_text() -> None:
    assert strip_entity_ids("Lan tới sòng (L-12), gặp Minh.", {}) == "Lan tới sòng, gặp Minh."
    assert strip_entity_ids("Lan tới sòng (L-12).", {}, strip_debt_fact_ids=True) == "Lan tới sòng."


def test_draft_entries_carry_names_instead_of_codes(env) -> None:
    ref = _lore(env, "Nhất Mạch", f"Người giữ là {env['lan_ref']}. Xem (L-2) và (F-3).")
    block = _block(_packets(env, _outline(env, [ref]))["draft"])
    assert "Người giữ là Lan." in block
    assert not re.search(r"\b[CLF]-\d", block)


def test_ids_cut_from_the_index_are_not_accepted(env, monkeypatch) -> None:
    """Mục bị cắt khỏi danh sách thì AI chưa thấy, nên mã ấy cũng bị bỏ."""
    from app.pipeline import outline as outline_module

    refs = [_lore(env, f"Nơi số {n:02d}", "a" * 100) for n in range(20)]
    full = len(build_context_pack(env["conn"], env["ch1_id"], "outline", direction="Đi bến đò.")["text"])
    real = outline_module.build_context_pack
    monkeypatch.setattr(
        outline_module,
        "build_context_pack",
        lambda *args, **kwargs: real(*args, **{**kwargs, "budget_chars": full - 500}),
    )
    result = _run_outline(env, _outline(env, [refs[0], refs[-1]]))
    assert [x["status"] for x in result["log"]["lore_index"]][::19] == ["sent", "dropped"]
    assert _chosen(result["outline"]) == [[refs[0]], []]


# ---------------------------------------------------------------- Điều đổi sau hồi (Q262)


@pytest.mark.parametrize("end_state", ["Lan không còn nhà để về.", ""])
def test_outline_sees_what_changes_after_the_act(env, end_state) -> None:
    conn = env["conn"]
    arc = create_plot_unit(conn, env["book_id"], {"level": "arc", "title": "Arc", "purpose": "Đi xa."})
    act = create_plot_unit(
        conn,
        env["book_id"],
        {"level": "act", "parent_id": arc["id"], "title": "Hồi", "purpose": "Mở.", "end_state": end_state},
    )
    conn.execute("UPDATE chapter SET plot_unit_id = ? WHERE id = ?", (act["id"], env["ch1_id"]))
    conn.commit()
    text = build_context_pack(conn, env["ch1_id"], "outline")["text"]
    assert ("- Điều đổi sau hồi: Lan không còn nhà để về." in text.splitlines()) == bool(end_state)
    assert ("Điều đổi sau hồi" in text) == bool(end_state)
    for packet in _packets(env, _outline(env)).values():
        assert "Điều đổi sau hồi" not in packet.text


def test_choices_do_not_touch_the_lore_book(env) -> None:
    _lore(env, "Kho hàng", "Chữ.")
    before = list_lore_entries(env["conn"], env["book_id"])
    _run_outline(env, _outline(env))
    assert list_lore_entries(env["conn"], env["book_id"]) == before


_REVIEW_SCRIPT = """
const D = __DATA__;
const approved = [];
let loreStatus = 200;
const h = createHarness({
  onFetch: async (url, opts = {}) => {
    const m = (opts.method || 'GET').toUpperCase();
    const ok = (o) => ({ ok: true, status: 200, json: async () => o });
    if (url.endsWith('/approve_outline') && m === 'POST') { approved.push(JSON.parse(opts.body)); return ok({ id: 1, status: 'briefing' }); }
    if (url === `/api/books/${D.book.id}/lore_entries`) return loreStatus === 200 ? ok(D.lore) : { ok: false, status: loreStatus, json: async () => ({ detail: 'hỏng' }) };
    if (url === `/api/chapters/${D.ch2.id}`) return ok(D.ch2);
    if (url === `/api/chapters/${D.ch2.id}/writing_runs`) return ok(D.ch2Runs);
    if (url === `/api/writing_steps?chapter_id=${D.ch2.id}`) return ok(D.ch2Steps);
    if (url.startsWith('/api/writing_steps/')) return ok(D.ch2StepDetail);
    if (url === `/api/books/${D.book.id}`) return ok(D.book);
    if (url === `/api/books/${D.book.id}/characters`) return ok(D.characters);
    if (url === `/api/books/${D.book.id}/plot_threads`) return ok(D.threads);
    if (url === `/api/books/${D.book.id}/setting_profile`) return ok({});
    if (url.includes('/address_suggestions')) return ok({ suggestions: [] });
    return ok([]);
  }
});
const LINE = 'Thông tin thế giới dùng ở cảnh này';
const open = async () => {
  const box = h.doc.createElement('div');
  h.appRoot.appendChild(box);
  await h.ctx.renderOutlineReview(box, D.ch2.id, null);
  await h.flush(6);
  return box;
};
const lines = (box) => {
  box.querySelectorAll('button').filter(b => b.textContent.startsWith('Xem chi tiết cảnh')).forEach(b => b.click());
  return box.querySelectorAll('.ol-extra dt').filter(e => e.textContent.startsWith(LINE)).map(e => e.parentNode.querySelector('dd').textContent);
};
const save = async (box) => { box.querySelectorAll('button').find(b => b.textContent === 'Lưu cảnh').click(); await h.flush(); };
const out = {};
const box = await open();
out.before = lines(box);
box.querySelector('[data-ol-edit-scene="0"]').click();
out.options = box.querySelector('#outline-scene-add-lore-0').querySelectorAll('option').map(o => o.textContent);
box.querySelectorAll('button').find(b => b.getAttribute('aria-label') === 'Bỏ Nhất Mạch').click();
const sel = box.querySelector('#outline-scene-add-lore-0');
sel.value = 'L-13';
sel.dispatchEvent({ type: 'change' });
box.querySelector('#outline-beat-outcome-0-1').value = 'Thành biết người gửi thư.';
await save(box);
box.querySelector('[data-ol-edit-scene="1"]').click();
box.querySelector('#outline-beat-outcome-1-0').value = 'Toàn tìm thấy bức thư.';
await save(box);
out.after = lines(box);
box.querySelectorAll('button').find(b => b.textContent.includes('Duyệt và viết')).click();
await h.flush(4);
const again = h.dialog.querySelectorAll('button').find(b => b.textContent === 'Vẫn duyệt và viết');
if (again) { again.click(); await h.flush(6); }
out.approved = approved.map(a => a.outline.scenes.map(s => s.lore_ids === undefined ? null : s.lore_ids));
box.remove();
loreStatus = 500;
const box2 = await open();
out.failedLines = lines(box2);
box2.querySelector('[data-ol-edit-scene="0"]').click();
out.failedPicker = Boolean(box2.querySelector('#outline-scene-add-lore-0'));
console.log(JSON.stringify(out));
"""


def test_review_screen_shows_and_edits_scene_lore(tmp_path: Path) -> None:
    """Dòng tên mục theo cảnh; bỏ, thêm mục rồi duyệt thì dàn ý gửi đi mang đúng mã; tải mục hỏng thì ẩn phần này."""
    from tests.test_ui_writing_8b6 import _run_node, _seed_server_data

    data = _seed_server_data(tmp_path)
    data["lore"] = [
        {"id": 11, "title": "Nhất Mạch", "content": "Nhanh hơn thường.", "always_include": 0, "author_only": 0},
        {"id": 13, "title": "<b>Kho</b>", "content": "Một cửa.", "always_include": 0, "author_only": 0},
        {"id": 14, "title": "Linh khí", "content": "Có.", "always_include": 1, "author_only": 0},
        {"id": 15, "title": "Mật thất", "content": "Kín.", "always_include": 0, "author_only": 1},
        {"id": 16, "title": "Chưa viết", "content": " ", "always_include": 0, "author_only": 0},
    ]
    detail = data["ch2StepDetail"]
    outline = json.loads(detail["output_text"])
    outline["scenes"][0]["lore_ids"] = ["L-11"]
    detail["output_text"] = json.dumps(outline, ensure_ascii=False)
    out = _run_node(_REVIEW_SCRIPT, data)
    assert out["before"][:2] == ["Nhất Mạch", "Không có mục nào"]
    assert out["options"] == ["Thêm mục…", "<b>Kho</b>"]
    assert out["after"][0] == "<b>Kho</b>"
    assert out["approved"][0][0] == ["L-13"]
    assert out["failedLines"] == [] and out["failedPicker"] is False
