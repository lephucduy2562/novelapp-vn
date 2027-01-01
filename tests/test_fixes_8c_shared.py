"""GĐ8c, sửa lỗi nhỏ phần 3: những phần dùng chung nhiều màn."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.test_fixes_8c_text_loss import _text
from tests.test_ui_book_setup_8d3 import _run as _setup
from tests.test_ui_save_safety import _run_ui_case

_CSS = (Path(__file__).resolve().parents[1] / "web/css/app.css").read_text(encoding="utf8")


def test_start_page_is_always_checked_again(tmp_path: Path) -> None:
    """Dòng 61: trình duyệt hỏi lại index.html mỗi lần mở; CSS, JS có ?v= thì vẫn được cất."""
    with TestClient(create_app(tmp_path / "a.db", tmp_path / "config.toml")) as client:
        assert client.get("/").headers["cache-control"] == "no-cache"
        script = client.get("/js/app.js?v=1")
        assert script.status_code == 200 and "cache-control" not in script.headers and script.headers["etag"]


@pytest.mark.parametrize(
    ("opened", "back"),
    [
        ("#/books/7", "#/books/7"),
        ("#/chapters/3/read", "#/chapters/3/read"),
        ("#/login", "#/shelf"),
        ("#/khong_co", "#/shelf"),
        ("#//noi.khac", "#/shelf"),
    ],
)
def test_login_returns_to_the_opened_page(opened: str, back: str) -> None:
    """Dòng 23: đăng nhập xong thì về đúng màn đã mở, chỉ nhận đường dẫn trong app và chỉ dùng một lần."""
    out = _run_ui_case(
        """
        const h = createHarness({ files: ['web/js/ui_text.js', 'web/js/api.js', 'web/js/app.js', 'web/js/login.js'] });
        const went = []; h.ctx.navigateTo = (to) => went.push(to);
        h.ctx.window.location.hash = OPENED; h.ctx._loginRememberRoute();
        h.ctx.window.location.hash = '#/login'; h.ctx._loginRememberRoute();
        h.ctx._loginGoBack(); h.ctx._loginGoBack();
        console.log(JSON.stringify(went));
        """.replace("OPENED", repr(opened)),
    )
    assert out == [back, "#/shelf"]


def test_long_run_is_told_in_hours(tmp_path: Path) -> None:
    """Dòng 36: chạy từ một giờ trở lên thì ghi giờ và phút."""
    out = _text(
        tmp_path,
        """
        const at = (s) => h.ctx._uiFormatElapsedVi(1000, 1000 + s * 1000);
        console.log(JSON.stringify([5, 65, 3599, 3600, 47353].map(at)));
        """,
    )
    assert out == ["5 giây", "1 phút 5 giây", "59 phút 59 giây", "1 giờ", "13 giờ 9 phút"]


def test_arrow_keys_move_inside_a_menu(tmp_path: Path) -> None:
    """Dòng 55: mũi tên đi vòng qua các mục, Home và End tới hai đầu."""
    out = _text(
        tmp_path,
        """
        const btn = h.doc.createElement('button'); h.appRoot.appendChild(btn);
        h.ctx._uiBindGlobalUiEvents();
        h.ctx._uiOpenMenu(btn, [{ label: 'Một' }, { label: 'Hai', disabledReason: 'Chưa được' }, { label: 'Ba' }]);
        const seen = [h.doc.activeElement.textContent];
        for (const key of ['ArrowDown', 'ArrowDown', 'ArrowDown', 'ArrowUp', 'Home', 'End']) {
          h.doc.dispatchEvent({ type: 'keydown', key, preventDefault() {} });
          seen.push(h.doc.activeElement.textContent);
        }
        console.log(JSON.stringify(seen.map((s) => s.slice(0, 3))));
        """,
    )
    assert out == ["Một", "Hai", "Ba", "Một", "Ba", "Một", "Ba"]


def test_only_one_row_stays_open(tmp_path: Path) -> None:
    """Dòng 110: mở dòng này thì dòng kia khép; nhóm chứa nó và dòng đang sửa dở thì để yên."""
    out = _text(
        tmp_path,
        """
        const root = h.doc.createElement('div'); h.appRoot.appendChild(root);
        h.ctx._uiKeepOneOpen(root, 'it');
        const make = (title, bodyNode) => { const r = h.ctx._uiRenderCollapsible({ title, bodyNode }); r.classList.add('it'); return r; };
        const [a, b, c, nested] = ['a', 'b', 'c', 'inner'].map((t) => make(t));
        const box = h.doc.createElement('div'); box.appendChild(nested);
        const group = make('group', box);
        root.append(a, b, c, group);
        const all = { a, b, c, group, inner: nested }, log = [];
        const press = (r) => { r.querySelector('.srow-h').click(); log.push(Object.keys(all).filter((k) => all[k].classList.contains('is-open')).join()); };
        press(a); press(b); press(b);
        press(group); press(nested);
        a.classList.add('keep-open'); press(a); press(c);
        console.log(JSON.stringify(log));
        """,
    )
    assert out == ["a", "b", "", "group", "group,inner", "a", "a,c"]


def test_folding_a_pair_keeps_half_typed_words() -> None:
    """Dòng 110: cặp xưng hô tự khép vẫn giữ chữ chưa lưu, rời màn thì app còn hỏi."""
    out = _setup(
        """
        db = settled('character', { people_draft: taken() });
        await open();
        el('bs-x-all').click();
        const pairs = h.appRoot.querySelectorAll('.bs-x-r');
        const isOpen = () => pairs.map((r) => r.classList.contains('is-open'));
        pairs[0].querySelector('.srow-h').click();
        const box = pairs[0].querySelectorAll('input')[1]; box.value = 'chữ dở';
        pairs[1].querySelector('.srow-h').click();
        const after = [isOpen().slice(0, 2), box.value, box.isConnected !== false];
        pairs[0].querySelector('.srow-h').click();
        console.log(JSON.stringify([after, isOpen().slice(0, 2), pairs[0].querySelectorAll('input')[1].value]));
        """
    )
    assert out == [[[False, True], "chữ dở", True], [True, False], "chữ dở"]


def test_locked_buttons_are_not_faded() -> None:
    """Dòng 24, 94: nút khóa dùng viền đứt và màu chữ phụ, không làm mờ cả nút."""
    rules = [m for m in re.findall(r"([^{}]+)\{([^{}]*)\}", _CSS) if re.search(r"\.btn(?!-icon)[^,{]*disabled", m[0])]
    assert rules and not [sel for sel, body in rules if "opacity" in body]
    assert re.search(r'\.btn:disabled,\s*\.btn\[aria-disabled="true"\] \{\s*border-style: dashed;\s*color: var\(--ink-2\);', _CSS)
