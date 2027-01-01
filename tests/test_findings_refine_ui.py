"""Bộ kiểm thử GĐ5 5.4: trang Kiểm tra cho sửa văn, câu trích UTF-16, hai số và so hai bản."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import time
from typing import Any
import unicodedata

from fastapi.testclient import TestClient
import httpx

from app.config import save_config
from app.main import create_app
from app.repetition_check.chapter_stat import record_chapter_stat
from app.storage import (
    create_book,
    create_chapter,
    create_finding,
    open_database,
    save_chapter_content,
)
from app.style_check import compute_chapter_diff, extract_sentence_for_offset, load_rules

_REPO_ROOT = Path(__file__).resolve().parent.parent

_TEST_AI_CONFIG: dict[str, Any] = {
    "connection": {
        "first_token_timeout_s": 10,
        "stream_gap_timeout_s": 5,
        "retry_count": 0,
    },
    "defaults": {
        "chat_model": "model-chuan",
        "fallback_model": "",
        "embedding_model": "",
    },
    "provider": [
        {
            "name": "mock",
            "kind": "openai_compatible",
            "base_url": "https://mock.local/v1",
            "api_key": "sk-mock-secret",
        }
    ],
    "model": [
        {"name": "model-chuan", "provider": "mock", "max_output_tokens": 16000},
    ],
}

# Bảng đối chiếu đầy đủ mọi tên nhóm mục 4 (c) của nhiệm vụ GD5-NV04
_EXPECTED_GROUP_LABELS = [
    "Từ ưa dùng lặp nhiều",
    "Tả mắt, ánh nhìn theo khuôn",
    "Tả giọng nói quá nhiều",
    "Tả ngoại hình theo khuôn",
    "Tả im lặng, không gian theo khuôn",
    "Ví von đã mòn",
    "Cảm xúc tả vòng",
    "Cử chỉ theo khuôn",
    "Phản ứng cơ thể cường điệu",
    "Lặp cử chỉ",
    "Quá nhiều cái liếc, ngẩng, quay, gật",
    "Đuôi câu tả tay, mắt, giọng",
    "Nhân vật dừng lại một chút quá nhiều lần",
    "Tả mùi quá nhiều lần",
    "Đồ vật nào cũng được chỉ rõ nằm ở đâu",
    'Khuôn "không phải… mà là…"',
    "Tự hỏi tự đáp",
    "Cuối chương tổng kết hoặc hẹn trước",
    "Gọi đủ tên một món đồ nhiều lần",
    "Người kể giảng lại lời vừa nói",
    "Nhiều lượt thoại quá dài",
    "Câu quá dài",
    "Từ nối kiểu văn nghị luận",
    "Người kể nhắc tới chính câu chuyện",
    "Cái dừng đo bằng giây",
    'Bị động "được… bởi"',
    'Chữ "một cách"',
    'Chữ "sự", "việc" dày',
    'Khuôn "đối với… mà nói"',
    "Lối viết convert",
    "Từ không hợp bối cảnh truyện",
    "Hình ảnh so sánh lặp qua nhiều chương",
    'Chữ "tột cùng", "vô bờ"',
    'Chữ "khô khốc"',
    '"Hít một hơi thật sâu"',
    "Mở chương bằng mốc giờ",
    "Gạch ngang chen giữa câu",
    'Dấu câu viết lặp "!!", "??"',
    "Tiếng động viết theo âm đọc",
    'Chữ "nói cách khác"',
    'Ký ức "ùa về"',
    'Chữ như "khẽ" lặp nhiều lần',
    'Chữ "bất giác"',
    "Chú tiếng nước ngoài trong ngoặc đơn",
    "Cặp đối lập quen",
    'Đuôi câu "đến lạ", "hơn bao giờ hết"',
    "Tính từ bị kéo tới mức gắt nhất",
    'Vế "đến mức…" thêm vào cho câu nặng hơn',
    'Chữ "hẳn" quá dày',
    'Chữ "chiếc" quá dày',
    "Mấy chữ AI hay dùng",
    "Tiếng động lặp lại",
    "Lỗi văn khác",
    "Xưng hô lệch bảng xưng hô",
    "Lỗi logic chưa sửa, cần tác giả xem",
    "Lỗi logic lớn đã sửa",
    "Lỗi logic nhỏ đã sửa",
    "Ghi chú khác của bước sửa văn",
]


def _setup_client(tmp_path: Path, name: str = "ui54.db") -> tuple[Path, Path, Any, TestClient]:
    db_path = tmp_path / name
    cfg_path = tmp_path / "config.toml"
    save_config(_TEST_AI_CONFIG, cfg_path)
    app = create_app(db_path, config_path=cfg_path)
    client = TestClient(app)
    assert client.post("/api/auth/setup", json={"password": "Mat-khau-thu-123"}).status_code == 204
    return db_path, cfg_path, app, client


def _utf16_slice(text: str, start_u16: int, end_u16: int) -> str:
    raw = text.encode("utf-16-le")
    return raw[start_u16 * 2 : end_u16 * 2].decode("utf-16-le")


def test_every_rule_code_has_a_group_on_the_findings_page() -> None:
    """Luật mới thiếu tên nhóm thì bị dồn vào "Lỗi văn khác"."""
    findings_js = (_REPO_ROOT / "web" / "js" / "findings.js").read_text(encoding="utf-8")
    for rule in load_rules():
        if rule.error_code != "V0":
            assert f'"{rule.error_code}": {{ key:' in findings_js, rule.id


def test_54_grouping_labels_order_and_static_ui_checks(tmp_path: Path):
    """Tiêu chí 5.2, 5.7, 5.10: đủ 4 nguồn văn phong + timeline, đủ bảng tên nhóm, nhãn Ưu tiên sửa."""
    findings_js = (_REPO_ROOT / "web" / "js" / "findings.js").read_text(encoding="utf-8")
    app_css = (_REPO_ROOT / "web" / "css" / "app.css").read_text(encoding="utf-8")

    # Tiêu chí 5.10: đổi nhãn mức block -> "Ưu tiên sửa", không còn "Phải sửa"
    assert "Ưu tiên sửa" in findings_js
    assert "Phải sửa" not in findings_js

    ui_text_js = (_REPO_ROOT / "web" / "js" / "ui_text.js").read_text(encoding="utf-8")
    combined_ui = findings_js + "\n" + ui_text_js

    # Tiêu chí 5.7 (cập nhật GD8b-NV07 theo ui_text.js): các chữ nút và thẻ bắt buộc
    for expected in (
        "Sửa văn",
        "Sửa lại",
        "Đang sửa văn chương {n}…",
        "Chương {n} vẫn giữ bản cũ",
        "Đã sửa văn xong chương {n}.",
        "Sửa văn chương {n} chưa đạt, chương giữ bản cũ.",
        "Bản này chưa được dò lỗi văn.",
        "Trước khi sửa văn",
        "Sau khi sửa văn",
    ):
        assert expected in combined_ui, f"Thiếu chuỗi bắt buộc trong findings.js/ui_text.js: {expected!r}"

    # Tiêu chí 5.2: đủ toàn bộ tên nhóm ở bảng mục 4 (c)
    for label in _EXPECTED_GROUP_LABELS:
        assert label in findings_js, f"Thiếu tên nhóm mục 4(c) trong findings.js: {label!r}"

    # CSS dùng biến tokens.css cho so hai bản
    assert ".d-add" in app_css and ".d-cut" in app_css
    assert ".kt-sides" in app_css
    assert "var(--danger-soft)" in app_css

    # Kiểm API với đủ 4 nguồn văn phong + timeline
    db_path, _, _, client = _setup_client(tmp_path, "grouping.db")
    with client:
        book = client.post("/api/books", json={"title": "Sách gom nhóm"}).json()
        chap = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 1"}).json()
        text = (
            "Lan bước vào sân, ánh mắt sắc lạnh nhìn quanh.\n\n"
            "Cô mở cửa một cách lặng lẽ rồi lập tức quay đi. Rầm! Rầm!\n\n"
            "Bác ơi, con về rồi."
        )
        ver = client.post(
            f"/api/chapters/{chap['id']}/chapter_versions",
            json={"content": text},
        ).json()

        conn = open_database(db_path)
        try:
            from app.storage import replace_findings

            for _src in ("rule", "address", "repetition"):
                replace_findings(conn, ver["id"], _src, [])
            conn.commit()
            pos_eye = text.index("ánh mắt sắc lạnh")
            pos_mc = text.index("một cách")
            pos_lt = text.index("lập tức")
            pos_ram = text.index("Rầm!")
            pos_addr = text.index("Bác ơi")

            created_rows = [
                create_finding(
                    conn,
                    ver["id"],
                    {
                        "source": "rule",
                        "rule_id": "SAO_002_EYE",
                        "error_code": "SAO-002",
                        "severity": "block",
                        "start_offset": pos_eye,
                        "end_offset": pos_eye + len("ánh mắt sắc lạnh"),
                        "excerpt": "ánh mắt sắc lạnh",
                        "advice": "Tránh tả mắt theo khuôn.",
                    },
                ),
                create_finding(
                    conn,
                    ver["id"],
                    {
                        "source": "rule",
                        "rule_id": "DICH_002_MOT_CACH",
                        "error_code": "DICH-002",
                        "severity": "observe",
                        "start_offset": pos_mc,
                        "end_offset": pos_mc + len("một cách"),
                        "excerpt": "một cách",
                        "advice": "Bỏ chữ một cách.",
                    },
                ),
                create_finding(
                    conn,
                    ver["id"],
                    {
                        "source": "rule",
                        "rule_id": "CONV_001_LAP_TUC",
                        "error_code": "CONV-001",
                        "severity": "observe",
                        "start_offset": pos_lt,
                        "end_offset": pos_lt + len("lập tức"),
                        "excerpt": "lập tức",
                        "advice": "Đổi chữ convert.",
                    },
                ),
                create_finding(
                    conn,
                    ver["id"],
                    {
                        "source": "address",
                        "rule_id": "ADDR001",
                        "error_code": None,
                        "severity": "observe",
                        "start_offset": pos_addr,
                        "end_offset": pos_addr + len("Bác ơi"),
                        "excerpt": "Bác ơi",
                        "advice": "Xưng hô lệch bảng.",
                    },
                ),
                create_finding(
                    conn,
                    ver["id"],
                    {
                        "source": "repetition",
                        "rule_id": "SOUND_EFFECT_REPEAT",
                        "error_code": "V0",
                        "severity": "observe",
                        "start_offset": pos_ram,
                        "end_offset": pos_ram + len("Rầm!"),
                        "excerpt": "Rầm!",
                        "advice": "Tiếng động lặp lại.",
                    },
                ),
                create_finding(
                    conn,
                    ver["id"],
                    {
                        "source": "refine",
                        "rule_id": "REFINE_NOTE_UNFIXED",
                        "error_code": None,
                        "severity": "block",
                        "advice": "Chưa sửa được chi tiết thời tiết.",
                    },
                ),
                create_finding(
                    conn,
                    ver["id"],
                    {
                        "source": "refine",
                        "rule_id": "REFINE_NOTE_MAJOR",
                        "error_code": None,
                        "severity": "observe",
                        "advice": "Đã chỉnh lại tên cổng làng.",
                    },
                ),
                create_finding(
                    conn,
                    ver["id"],
                    {
                        "source": "refine",
                        "rule_id": "REFINE_NOTE_MINOR",
                        "error_code": None,
                        "severity": "suggest",
                        "advice": "Đã gọn lại câu đối thoại.",
                    },
                ),
                create_finding(
                    conn,
                    ver["id"],
                    {
                        "source": "refine",
                        "rule_id": "REFINE_NOTE_OTHER",
                        "error_code": None,
                        "severity": "observe",
                        "advice": "Ghi chú thêm từ bước sửa văn.",
                    },
                ),
                create_finding(
                    conn,
                    ver["id"],
                    {
                        "source": "refine",
                        "rule_id": "REFINE_UNRESOLVED",
                        "error_code": None,
                        "severity": "observe",
                        "advice": "Trượt chốt C1 độ dài.",
                    },
                ),
                create_finding(
                    conn,
                    ver["id"],
                    {
                        "source": "timeline",
                        "rule_id": "T1",
                        "error_code": None,
                        "severity": "observe",
                        "advice": "Lệch ngày truyện ở cảnh 2.",
                    },
                ),
            ]
        finally:
            conn.close()

        res = client.get(f"/api/chapters/{chap['id']}/findings")
        assert res.status_code == 200
        api_items = res.json()
        assert len(api_items) == len(created_rows)
        sources = {it["source"] for it in api_items}
        assert {"rule", "address", "repetition", "refine", "timeline"} <= sources

    # Nếu có Node.js, chạy hàm đặt tên và sắp xếp chỗ máy thấy trong findings.js
    node_bin = shutil.which("node")
    if node_bin:
        node_script = r"""
const fs = require("fs");
const vm = require("vm");
const code = fs.readFileSync(process.env.FINDINGS_JS, "utf8");
const items = JSON.parse(process.env.ITEMS_JSON);
const ctx = {
  console,
  document: {},
  window: {},
  callApi: async () => null,
  showToast: () => {},
  navigateTo: () => {},
  updateTopbar: () => {},
  openModal: () => {},
  closeModal: () => {},
};
vm.createContext(ctx);
vm.runInContext(code, ctx);
// Cho mức nặng nằm sau trong chương, để thấy hàm xếp theo mức trước rồi mới tới vị trí
const shown = ctx._ktSortFindings(items.filter((it) => !ctx._isRefineUnresolvedFinding(it)).reverse()
  .map((it, i) => ({ ...it, utf16_start: i })));
const levels = vm.runInContext("_FINDING_SEVERITY_MAP", ctx);
console.log(JSON.stringify(shown.map((it) => ({
  source: it.source, severity: it.severity, level: levels[it.severity].label, label: ctx._resolveFindingGroup(it).label,
}))));
"""
        node_env = {
            "FINDINGS_JS": str(_REPO_ROOT / "web" / "js" / "findings.js"),
            "ITEMS_JSON": json.dumps(api_items, ensure_ascii=False),
        }
        if "SystemRoot" in os.environ:
            node_env["SystemRoot"] = os.environ["SystemRoot"]
        proc = subprocess.run(
            [node_bin, "-e", node_script],
            env=node_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        assert proc.returncode == 0, f"Node check lỗi: {proc.stderr}"
        parsed = json.loads(proc.stdout)
        assert list(dict.fromkeys(f["severity"] for f in parsed)) == ["block", "observe", "suggest"]
        assert list(dict.fromkeys(f["level"] for f in parsed)) == ["Ưu tiên sửa", "Nên xem", "Gợi ý"]
        # Chỗ lệch ngày truyện không có tên riêng, các chỗ khác đều có
        assert [f["label"] for f in parsed if f["source"] == "timeline"] == ["Lỗi văn khác"]
        style = [f for f in parsed if f["source"] != "timeline"]
        assert {
            "Tả mắt, ánh nhìn theo khuôn",
            "Lỗi logic chưa sửa, cần tác giả xem",
            'Chữ "một cách"',
            "Lối viết convert",
            "Xưng hô lệch bảng xưng hô",
            "Tiếng động lặp lại",
            "Lỗi logic lớn đã sửa",
            "Ghi chú khác của bước sửa văn",
            "Lỗi logic nhỏ đã sửa",
        } == {f["label"] for f in style}
        # REFINE_UNRESOLVED không lọt vào danh sách
        assert len(style) == 9


def test_repeat_findings_group_by_phrase():
    """Mỗi cụm lặp một dòng, không phân biệt hoa thường; lỗi khác và lỗi không vị trí giữ riêng."""
    node_bin = shutil.which("node")
    if not node_bin:
        return
    script = r"""
const fs = require("fs"), vm = require("vm");
const ctx = { console, document: {}, window: {} };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), ctx);
const content = "\u{1F600} Giỏ nhựa đỏ.\ngiỏ nhựa đỏ, sổ nợ. sổ nợ";
const at = (rule_id, text, from = 0) => {
  const start = content.indexOf(text, from);
  return { rule_id, utf16_start: start, utf16_end: start + text.length };
};
const list = [
  at("NHIP_005_NGRAM", "Giỏ nhựa đỏ"), at("NHIP_005_NGRAM", "sổ nợ"), at("KHAC", "sổ nợ"),
  at("NHIP_005_NGRAM", "giỏ nhựa đỏ"), { rule_id: "NHIP_005_NGRAM", utf16_start: null, utf16_end: null },
];
console.log(JSON.stringify(ctx._ktGroupRepeats(list, content).map((g) => [g.phrase, g.items.length])));
"""
    proc = subprocess.run(
        [node_bin, "-e", script, str(_REPO_ROOT / "web" / "js" / "findings.js")],
        capture_output=True, text=True, encoding="utf-8", check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == [["Giỏ nhựa đỏ", 2], ["sổ nợ", 1], ["", 1], ["", 1]]


def test_54_sentence_extraction_and_no_position_finding(tmp_path: Path):
    """Tiêu chí 5.3: trích đúng câu giữa, không dính câu trước/sau; phát hiện không vị trí không lỗi."""
    text = "Trời mưa. Lan mở cửa, ánh mắt sắc lạnh lóe lên. Cô bước ra."
    start_off = text.index("ánh mắt sắc lạnh")
    end_off = start_off + len("ánh mắt sắc lạnh")

    assert (
        extract_sentence_for_offset(text, start_off, end_off)
        == "Lan mở cửa, ánh mắt sắc lạnh lóe lên."
    )

    db_path, _, _, client = _setup_client(tmp_path, "sentence.db")
    with client:
        book = client.post("/api/books", json={"title": "Sách câu trích"}).json()
        chap = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 1"}).json()
        ver = client.post(
            f"/api/chapters/{chap['id']}/chapter_versions",
            json={"content": text},
        ).json()

        conn = open_database(db_path)
        try:
            from app.storage import replace_findings

            for _src in ("rule", "address", "repetition"):
                replace_findings(conn, ver["id"], _src, [])
            conn.commit()
            f_pos = create_finding(
                conn,
                ver["id"],
                {
                    "source": "rule",
                    "rule_id": "SAO_002_EYE",
                    "error_code": "SAO-002",
                    "severity": "block",
                    "start_offset": start_off,
                    "end_offset": end_off,
                    "excerpt": "Trời mưa. Lan mở cửa, ánh mắt sắc lạnh",
                    "advice": "Đổi cách tả ánh nhìn.",
                },
            )
            f_no_pos = create_finding(
                conn,
                ver["id"],
                {
                    "source": "refine",
                    "rule_id": "REFINE_NOTE_MINOR",
                    "severity": "suggest",
                    "advice": "Đã chỉnh nhịp câu cuối.",
                },
            )
        finally:
            conn.close()

        items = client.get(f"/api/chapters/{chap['id']}/findings").json()
        by_id = {it["id"]: it for it in items}

        assert by_id[f_pos["id"]]["sentence"] == "Lan mở cửa, ánh mắt sắc lạnh lóe lên."
        assert "Trời mưa." not in by_id[f_pos["id"]]["sentence"]
        assert by_id[f_pos["id"]]["utf16_start"] == start_off
        assert by_id[f_pos["id"]]["utf16_end"] == end_off

        assert by_id[f_no_pos["id"]]["sentence"] is None
        assert by_id[f_no_pos["id"]]["utf16_start"] is None
        assert by_id[f_no_pos["id"]]["utf16_end"] is None


def test_54_utf16_offsets_with_non_bmp_emoji_and_nfd(tmp_path: Path):
    """Tiêu chí 5.4: vị trí UTF-16 chính xác khi trước chỗ lỗi có '𠀋', emoji và DB lưu NFD."""
    nfc_text = "𠀋 đầu dòng 😀 Lan mở cửa, ánh mắt sắc lạnh lóe lên. Cô bước ra."
    nfd_text = unicodedata.normalize("NFD", nfc_text)
    assert nfd_text != nfc_text  # chắc chắn chuỗi DB đang ở dạng NFD

    target = "ánh mắt sắc lạnh"
    py_start = nfc_text.index(target)
    py_end = py_start + len(target)

    db_path, _, _, client = _setup_client(tmp_path, "utf16.db")
    with client:
        book = client.post("/api/books", json={"title": "Sách UTF-16"}).json()
        chap = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 1"}).json()

        # Lưu bản nháp và bản ai_refine chứa NFD trực tiếp để chắc chắn DB giữ nguyên NFD
        conn = open_database(db_path)
        try:
            v1 = save_chapter_content(conn, chap["id"], "𠀋 đầu dòng 😀 Bản nháp cũ.", source="ai_draft")
            v2 = save_chapter_content(conn, chap["id"], nfd_text, source="ai_refine")
            # Ghi thẳng NFD xuống DB (phòng trường hợp save_chapter_content chuẩn hóa NFC)
            conn.execute("UPDATE chapter_version SET content = ? WHERE id = ?", (nfd_text, v2["id"]))
            conn.commit()
            f = create_finding(
                conn,
                v2["id"],
                {
                    "source": "rule",
                    "rule_id": "SAO_002_EYE",
                    "error_code": "SAO-002",
                    "severity": "block",
                    "start_offset": py_start,
                    "end_offset": py_end,
                    "excerpt": target,
                    "advice": "Tránh tả ánh mắt sáo.",
                },
            )
        finally:
            conn.close()

        findings_res = client.get(f"/api/chapters/{chap['id']}/findings").json()
        view_res = client.get(f"/api/chapters/{chap['id']}/refine_view").json()

        api_content = view_res["current_chapter_version"]["content"]
        assert api_content == nfc_text

        item = next(it for it in findings_res if it["id"] == f["id"])
        u16_s = item["utf16_start"]
        u16_e = item["utf16_end"]
        # Có 2 ký tự ngoài BMP ("𠀋" và "😀") đứng trước chỗ lỗi -> lệch +2 đơn vị UTF-16
        assert u16_s == py_start + 2
        assert u16_e == py_end + 2
        assert _utf16_slice(api_content, u16_s, u16_e) == target

        # Mọi mảnh bên phải của diff cũng khớp tuyệt đối với vị trí UTF-16 của api_content
        assert view_res["diff"] is not None
        for block in view_res["diff"]["blocks"]:
            for para_segs in block["right_paragraphs"]:
                for seg in para_segs:
                    assert _utf16_slice(api_content, seg["utf16_start"], seg["utf16_end"]) == seg["text"]


def test_54_rates_before_after_and_unmeasured_readonly(tmp_path: Path):
    """Tiêu chí 5.5: hai số của bản ai_refine & bản liền trước; bản viết tay chưa đo không ghi DB."""
    db_path, _, _, client = _setup_client(tmp_path, "rates.db")
    with client:
        book = client.post("/api/books", json={"title": "Sách hai số"}).json()
        chap1 = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 1"}).json()
        chap2 = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 2"}).json()

        conn = open_database(db_path)
        try:
            v1 = save_chapter_content(conn, chap1["id"], "Bản nháp có vài câu cần sửa.", source="ai_draft")
            v2 = save_chapter_content(conn, chap1["id"], "Bản đã sửa gọn gàng hơn.", source="ai_refine")
            record_chapter_stat(conn, v1["id"], block_per_1000=3.2, observe_per_1000=7.5)
            record_chapter_stat(conn, v2["id"], block_per_1000=0.8, observe_per_1000=2.1)

            save_chapter_content(conn, chap2["id"], "Chương tác giả tự viết tay.", source="manual")
            stat_count_before = conn.execute("SELECT COUNT(*) FROM chapter_stat").fetchone()[0]
        finally:
            conn.close()

        # Chương 1: bản hiện hành là ai_refine -> trả đủ hai số trước và sau
        res1 = client.get(f"/api/chapters/{chap1['id']}/refine_view")
        assert res1.status_code == 200
        body1 = res1.json()
        assert body1["current_chapter_version"]["id"] == v2["id"]
        assert body1["previous_chapter_version"]["id"] == v1["id"]
        assert body1["previous_stat"]["measured"] is True
        assert body1["previous_stat"]["block_per_1000"] == 3.2
        assert body1["previous_stat"]["observe_per_1000"] == 7.5
        assert body1["current_stat"]["measured"] is True
        assert body1["current_stat"]["block_per_1000"] == 0.8
        assert body1["current_stat"]["observe_per_1000"] == 2.1

        # Chương 2: bản viết tay chưa đo -> measured=False và KHÔNG ghi thêm hàng chapter_stat nào
        res2 = client.get(f"/api/chapters/{chap2['id']}/refine_view")
        assert res2.status_code == 200
        body2 = res2.json()
        assert body2["current_stat"]["measured"] is False
        assert body2["previous_chapter_version"] is None
        assert body2["previous_stat"] is None
        assert body2["diff"] is None

        conn = open_database(db_path)
        try:
            stat_count_after = conn.execute("SELECT COUNT(*) FROM chapter_stat").fetchone()[0]
            assert stat_count_after == stat_count_before
        finally:
            conn.close()


def test_54_diff_four_cases_including_15000_words_speed():
    """Tiêu chí 5.6: giống hệt, đổi 1 chữ trên 11 đoạn, gộp 2 đoạn + viết lại đoạn khác, 15.000 chữ < 2s."""
    # Ca 1: hai bản giống hệt -> không tô gì
    same_text = "\n\n".join([f"Đoạn văn số {i} giữ nguyên từng chữ." for i in range(1, 6)])
    diff_same = compute_chapter_diff(same_text, same_text)
    assert diff_same["has_changes"] is False
    for blk in diff_same["blocks"]:
        assert blk["kind"] == "equal"
        for p in blk["left_paragraphs"]:
            assert all(s["op"] == "equal" for s in p)
        for p in blk["right_paragraphs"]:
            assert all(s["op"] == "equal" for s in p)

    # Ca 2: đổi đúng 1 chữ trong 1 đoạn, 10 đoạn còn lại y nguyên
    paras_before = [f"Đoạn thứ {i} kể chuyện buổi sáng yên bình ở làng." for i in range(1, 12)]
    paras_after = list(paras_before)
    paras_after[5] = paras_after[5].replace("yên bình", "lặng gió")
    diff_one = compute_chapter_diff("\n\n".join(paras_before), "\n\n".join(paras_after))
    assert diff_one["has_changes"] is True
    equal_blocks = [b for b in diff_one["blocks"] if b["kind"] == "equal"]
    changed_blocks = [b for b in diff_one["blocks"] if b["kind"] != "equal"]
    assert len(equal_blocks) == 10
    assert len(changed_blocks) == 1
    dels = [
        s["text"]
        for p in changed_blocks[0]["left_paragraphs"]
        for s in p
        if s["op"] == "delete"
    ]
    inss = [
        s["text"]
        for p in changed_blocks[0]["right_paragraphs"]
        for s in p
        if s["op"] == "insert"
    ]
    assert dels == ["yên bình"]
    assert inss == ["lặng gió"]

    # Ca 3: gộp 2 đoạn thành 1 và viết lại 1 đoạn khác -> đoạn không đổi vẫn khớp, đoạn gộp không tô cả
    b_paras = [
        "Đoạn một giữ nguyên hoàn toàn từ đầu đến cuối.",
        "Lan mở cửa gỗ bước ra hiên.",
        "Gió sớm thổi qua hàng cau trước sân.",
        "Đoạn bốn cũng giữ nguyên không đụng tới.",
        "Bản cũ của đoạn năm rất dài dòng và nặng nề.",
        "Đoạn sáu khép lại cảnh sáng nay.",
    ]
    a_paras = [
        "Đoạn một giữ nguyên hoàn toàn từ đầu đến cuối.",
        "Lan mở cửa gỗ bước ra hiên. Gió sớm thổi qua hàng cau trước sân.",
        "Đoạn bốn cũng giữ nguyên không đụng tới.",
        "Đoạn năm được viết mới gọn gàng, sáng rõ hơn.",
        "Đoạn sáu khép lại cảnh sáng nay.",
    ]
    diff_merge = compute_chapter_diff("\n\n".join(b_paras), "\n\n".join(a_paras))
    equal_texts = [
        b["right_paragraphs"][0][0]["text"]
        for b in diff_merge["blocks"]
        if b["kind"] == "equal"
    ]
    assert "Đoạn một giữ nguyên hoàn toàn từ đầu đến cuối." in equal_texts
    assert "Đoạn bốn cũng giữ nguyên không đụng tới." in equal_texts
    assert "Đoạn sáu khép lại cảnh sáng nay." in equal_texts
    # Ở khối gộp 2 đoạn -> 1 đoạn, phần câu gốc vẫn khớp equal (không tô cả đoạn)
    merged_block = diff_merge["blocks"][1]
    merged_equal_chars = sum(
        len(s["text"])
        for p in merged_block["right_paragraphs"]
        for s in p
        if s["op"] == "equal"
    )
    merged_total_chars = len(a_paras[1])
    assert merged_equal_chars >= merged_total_chars - 3

    # Ca 4: chương 15.000 chữ viết lại khoảng 1/3 -> dưới 2 giây
    base_sentence = "Sáng hôm ấy Lan đi dọc con đê đất đỏ, gió sông thổi mát rượi qua hàng tre xanh ven làng."
    # Mỗi đoạn ~50 chữ -> 300 đoạn = ~15.000 chữ
    big_before: list[str] = []
    big_after: list[str] = []
    for idx in range(300):
        para_b = f"Đoạn {idx + 1}. " + " ".join([base_sentence, base_sentence, "Mọi người vẫn làm việc như thường lệ."])
        big_before.append(para_b)
        if idx % 3 == 0:
            para_a = (
                f"Đoạn {idx + 1}. Buổi sớm trời quang, Lan men theo bờ đê nghe tiếng gió lùa qua rặng tre đầu xóm. "
                "Nắng mới trải nhẹ trên mặt sông, người trong làng đã lục tục ra đồng từ sớm."
            )
            big_after.append(para_a)
        else:
            big_after.append(para_b)

    before_big_text = "\n\n".join(big_before)
    after_big_text = "\n\n".join(big_after)
    assert len(before_big_text.split()) >= 14500

    t0 = time.perf_counter()
    diff_big = compute_chapter_diff(before_big_text, after_big_text)
    elapsed = time.perf_counter() - t0
    assert elapsed < 2.0, f"So hai bản 15.000 chữ mất {elapsed:.3f}s (>= 2.0s)"
    assert diff_big["has_changes"] is True
    assert sum(1 for b in diff_big["blocks"] if b["kind"] == "equal") == 200


def test_54_button_flags_and_dismiss_persistence(tmp_path: Path):
    """Tiêu chí 5.7 & 5.9: cờ has_ai_refine_version / has_refine_unresolved và giữ trạng thái Bỏ qua."""
    db_path, _, _, client = _setup_client(tmp_path, "flags.db")
    with client:
        book = client.post("/api/books", json={"title": "Sách cờ nút"}).json()
        chap1 = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 1"}).json()
        chap2 = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 2"}).json()

        conn = open_database(db_path)
        try:
            v1 = save_chapter_content(conn, chap1["id"], "Bản nháp đầu tiên.", source="ai_draft")
            f_rule = create_finding(
                conn,
                v1["id"],
                {
                    "source": "rule",
                    "rule_id": "DICH_002_MOT_CACH",
                    "error_code": "DICH-002",
                    "severity": "observe",
                    "start_offset": 0,
                    "end_offset": 8,
                    "excerpt": "Bản nháp",
                    "advice": "Sửa thử.",
                },
            )
            v2 = save_chapter_content(conn, chap2["id"], "Bản nháp chương 2.", source="ai_draft")
            create_finding(
                conn,
                v2["id"],
                {
                    "source": "refine",
                    "rule_id": "REFINE_UNRESOLVED",
                    "severity": "observe",
                    "advice": "Lần sửa trước trượt chốt C2.",
                },
            )
        finally:
            conn.close()

        # 1) Chưa có ai_refine và chưa có REFINE_UNRESOLVED -> hai cờ đều sai
        view1 = client.get(f"/api/chapters/{chap1['id']}/refine_view").json()
        assert view1["has_ai_refine_version"] is False
        assert view1["has_refine_unresolved"] is False

        # Tiêu chí 5.9: Bỏ qua một phát hiện rule rồi gọi lại API vẫn giữ "dismissed"
        put_res = client.put(f"/api/findings/{f_rule['id']}", json={"status": "dismissed"})
        assert put_res.status_code == 200
        assert put_res.json()["status"] == "dismissed"
        reloaded = client.get(f"/api/chapters/{chap1['id']}/findings").json()
        assert reloaded[0]["status"] == "dismissed"

        # 2) Có ai_refine trong lịch sử, kể cả khi bản hiện hành đổi sang manual -> has_ai_refine_version True
        conn = open_database(db_path)
        try:
            save_chapter_content(conn, chap1["id"], "Bản đã sửa văn.", source="ai_refine")
            save_chapter_content(conn, chap1["id"], "Tác giả sửa tay lại.", source="manual")
        finally:
            conn.close()

        view1_after = client.get(f"/api/chapters/{chap1['id']}/refine_view").json()
        assert view1_after["current_chapter_version"]["source"] == "manual"
        assert view1_after["has_ai_refine_version"] is True
        assert view1_after["has_refine_unresolved"] is False
        assert view1_after["diff"] is None

        # 3) Chưa từng có ai_refine nhưng bản hiện hành có REFINE_UNRESOLVED
        view2 = client.get(f"/api/chapters/{chap2['id']}/refine_view").json()
        assert view2["has_ai_refine_version"] is False
        assert view2["has_refine_unresolved"] is True


def test_54_post_refine_with_fake_ai_updates_view_and_409_on_active_run(tmp_path: Path):
    """Tiêu chí 5.8: POST /refine đạt -> refine_view trả ai_refine + bản trước + hai số; đang chạy -> 409."""
    draft_text = (
        "Sáng sớm trời mát. Lan mở cánh cửa gỗ nhìn ra khoảng sân lát gạch đỏ.\n\n"
        "Hơn thế nữa, cô đặt chiếc cốc sứ cũ lên mặt bàn tre rồi lắng nghe tiếng chim bên vườn.\n\n"
        "“Hôm nay trời đẹp thật,” Lan nói nhỏ rồi cầm chiếc giỏ mây ra chợ."
    )
    refined_text = (
        "Sáng sớm trời mát. Lan mở cánh cửa gỗ nhìn ra khoảng sân lát gạch đỏ.\n\n"
        "Cô đặt chiếc cốc sứ cũ lên mặt bàn tre rồi lắng nghe tiếng chim bên vườn.\n\n"
        "“Hôm nay trời đẹp thật,” Lan nói nhỏ rồi cầm chiếc giỏ mây ra chợ."
    )

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "model-chuan",
                "choices": [
                    {
                        "message": {"content": refined_text},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 90},
            },
        )

    db_path, _, app, client = _setup_client(tmp_path, "refine_api.db")
    app.state.ai_transport = httpx.MockTransport(_handler)

    with client:
        book = client.post("/api/books", json={"title": "Sách sửa văn API"}).json()
        client.post(f"/api/books/{book['id']}/characters", json={"name": "Lan", "tier": "main"})
        chap = client.post(f"/api/books/{book['id']}/chapters", json={"title": "Chương 1"}).json()
        ver_before = client.post(
            f"/api/chapters/{chap['id']}/chapter_versions",
            json={"content": draft_text},
        ).json()

        # Gọi /refine qua AI giả -> đạt
        res_ref = client.post(f"/api/chapters/{chap['id']}/refine")
        assert res_ref.status_code == 200
        assert res_ref.json()["refined"] is True

        view = client.get(f"/api/chapters/{chap['id']}/refine_view")
        assert view.status_code == 200
        vbody = view.json()
        assert vbody["current_chapter_version"]["source"] == "ai_refine"
        assert vbody["previous_chapter_version"]["id"] == ver_before["id"]
        assert vbody["current_stat"]["measured"] is True
        assert vbody["previous_stat"]["measured"] is True
        assert vbody["has_ai_refine_version"] is True
        assert vbody["has_refine_unresolved"] is False
        assert vbody["diff"] is not None
        assert vbody["diff"]["has_changes"] is True

        # Đang có lượt viết chạy -> 409 kèm detail đọc được
        conn = open_database(db_path)
        try:
            conn.execute(
                "INSERT INTO writing_run (chapter_id, direction, status, created_at) "
                "VALUES (?, 'Viết tiếp', 'drafting', '2026-12-03T12:00:00Z')",
                (chap["id"],),
            )
            conn.commit()
        finally:
            conn.close()

        res_409 = client.post(f"/api/chapters/{chap['id']}/refine")
        assert res_409.status_code == 409
        assert "đang có lượt viết" in res_409.json()["detail"]
