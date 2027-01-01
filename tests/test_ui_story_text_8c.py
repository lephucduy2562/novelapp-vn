"""GĐ8c đồ họa đợt 3: chữ đặc biệt ở trang đọc (reader.js) và mực ở trang viết (editor.js)."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
_APP_CSS = (_REPO_ROOT / "web/css/app.css").read_text(encoding="utf-8")
# Phần chữ truyện, tới trước khối tương phản cao ở cuối file
_SOURCE = _APP_CSS[_APP_CSS.index("   Chữ truyện ở trang đọc: từng loại chữ") : _APP_CSS.rindex("@media (forced-colors: active)")]
_CSS = re.sub(r"/\*.*?\*/", "", _SOURCE[_SOURCE.index("*/") + 2 :], flags=re.S)


def _node(file: str, script: str, data: object) -> object:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Máy chưa cài node")
    code = "\n".join(
        [
            "const fs = require('fs'), vm = require('vm');",
            "const ctx = vm.createContext({ console });",
            f"vm.runInContext(fs.readFileSync('web/js/{file}', 'utf8'), ctx);",
            f"ctx.data = {json.dumps(data)};",
            f"console.log(JSON.stringify(vm.runInContext({json.dumps(script)}, ctx)));",
        ]
    )
    # Tiến trình riêng, đọc mã từ stdin: khỏi vướng dấu nháy và giới hạn độ dài dòng lệnh của Windows
    done = subprocess.run([node, "-"], input=code, capture_output=True, text=True, encoding="utf-8", cwd=_REPO_ROOT, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def _look(*groups: list[tuple[str, str]]) -> list:
    data = [[{"text_part": kind, "text": text} for kind, text in group] for group in groups]
    return _node("reader.js", "_lookAtGroups(data)", data)


# ---------- nhận loại: đúng thì vẽ, không chắc thì để như lời kể ----------

@pytest.mark.parametrize(
    ("before", "text", "kind", "side"),
    [
        ("Điện thoại rung lên, một tin nhắn mới hiện ra:", "Anh về chưa?", "message", "received"),
        ("Cô gõ nhanh một dòng rồi bấm gửi:", "Em tới rồi.", "message", "sent"),
        ("Phía trên bậu cửa treo tấm biển gỗ:", "Hiệu đồng hồ Thịnh Liêm", "sign", None),
        ("Trên bàn còn một lá thư viết tay:", "Con giữ lấy chiếc đồng hồ này.\nBố.", "note", None),
        ("Ngoài cổng dán tờ thông báo:", "Mất nước từ 8 giờ.", "notice", None),
        ("Ông ngồi nhìn ra sân.", "Một dòng chẳng rõ là gì", None, None),
    ],
)
def test_written_kinds(before: str, text: str, kind: str | None, side: str | None) -> None:
    look = _look([("narration", before)], [("written_text", text)])[1]
    assert (look["type"], look["kind"], look["side"]) == ("written", kind, side)


def test_sounds_and_system_lines_stay_plain() -> None:
    """Chủ dự án bỏ kiểu riêng của hai loại này (31/12/2026)."""
    assert _look([("sound_effect", "Reng... reng... reng!")], [("system_text", "Nhiệm vụ mới: Tìm chìa khóa")]) == [None, None]


@pytest.mark.parametrize(
    ("after", "voice"),
    [
        (" Khải hét lên.", "loud"),
        (" cô thì thầm.", "whisper"),
        (" Anh không quát.", None),
        (" Gió gào ngoài cửa.", None),
        (" Hắn nấp dưới gầm cầu thang.", None),
        (" Tiểu Chu đáp, nhìn người đang quát tháo ngoài kia.", None),
    ],
)
def test_voices(after: str, voice: str | None) -> None:
    look = _look([("dialogue", "“Đi thôi.”"), ("narration", after)])[0]
    assert (look and look["voices"][0]) == voice


# ---------- màu lời thoại ----------

def test_speaker_colors_come_from_tokens_without_background() -> None:
    """Ô có sẵn theo tokens.css, mã tác giả tự chỉnh thì giữ; lời thoại chỉ đổi màu chữ, không tô nền."""
    colors = {"light": "#112233", "light_bg": "#ddeeff", "dark": "#ccddee"}
    css = _node(
        "reader.js",
        "_buildSpeakerColorCss(data)",
        [
            {"id": 1, "dialogue_color_slot": 3, "dialogue_colors": colors},
            {"id": 2, "dialogue_color_slot": 4, "dialogue_color_dark": "#ccddee", "dialogue_colors": colors},
            {"id": 3, "dialogue_color_hue": 40, "dialogue_colors": colors},
        ],
    )
    said = {(m[1], m[0]): m[2] for m in re.findall(r'^(:root:not|\[data-theme).*?reader-dialogue\[data-speaker-id="(\d)"\].*?\{ (.*?) \}$', css, re.M)}
    assert said == {
        ("1", ":root:not"): "color: var(--sp-c3);",
        ("1", "[data-theme"): "color: var(--sp-c3);",
        ("2", ":root:not"): "color: var(--sp-c4);",
        ("2", "[data-theme"): "color: #ccddee;",
        ("3", ":root:not"): "color: #112233;",
        ("3", "[data-theme"): "color: #ccddee;",
    }


# ---------- mực ở trang viết ----------

@pytest.mark.parametrize(
    ("old", "new", "cut", "added"),
    [
        ("Trời mưa to.", "Trời mưa to.", [], []),
        ("", "Đêm", [], ["Đêm"]),
        ("Cô nhìn ra sân.", "Cô lặng lẽ nhìn ra sân.", [], ["lặng lẽ "]),
        ("Ông đứng dậy khỏi ghế.", "Ông đứng dậy.", ["dậy khỏi ghế."], ["dậy."]),
    ],
)
def test_word_compare(old: str, new: str, cut: list[str], added: list[str]) -> None:
    out = _node("editor.js", "_inkCompareWords(data[0], data[1])", [old, new])
    assert [old[a:b] for a, b in out["cut"]] == cut
    assert [new[a:b] for a, b in out["added"]] == added


def test_word_compare_of_very_long_paragraph_stays_quick() -> None:
    """Đoạn quá dài thì coi cả khúc giữa là mới, không so từng tiếng cho khựng."""
    old, new = " ".join(f"a{i}" for i in range(3000)), " ".join(f"b{i}" for i in range(3000))
    out = _node("editor.js", "(() => { const t = Date.now(); const r = _inkCompareWords(data[0], data[1]); return { r, ms: Date.now() - t }; })()", [old, new])
    assert out["r"]["added"] == [[0, len(new)]]
    assert out["ms"] < 500


# ---------- luật của file CSS ----------

def _rules_outside_motion_block() -> str:
    start = [m.start() for m in re.finditer(r"@media screen and \(prefers-reduced-motion: no-preference\) \{", _CSS)]
    css = _CSS
    for at in reversed(start):
        depth = 0
        for i in range(css.index("{", at), len(css)):
            depth += {"{": 1, "}": -1}.get(css[i], 0)
            if depth == 0:
                css = css[:at] + css[i + 1 :]
                break
    return css


def test_colors_come_from_tokens_and_nothing_loops() -> None:
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b(?![^{}]*\{)|\brgba?\(|\bhsla?\(", _CSS)
    assert "infinite" not in _CSS


def test_motion_only_when_allowed() -> None:
    """Tắt Hiệu ứng hoặc Windows giảm chuyển động thì không có gì chạy, và không hàng chữ nào bị giấu."""
    outside = _rules_outside_motion_block()
    assert not re.search(r"^\s*(animation|transition)(-name)?:", outside, re.M)
    assert ".is-waiting" not in outside


def test_typing_is_not_slowed_by_has() -> None:
    """:has() trong trang viết bắt trình duyệt dò lại sau mỗi phím (đo được hơn 1 ms)."""
    writing = re.sub(r"/\*.*?\*/", "", _SOURCE[_SOURCE.index("Trang viết: mực trên tờ giấy") :], flags=re.S)
    assert ".para-p" in writing and ":has(" not in writing
