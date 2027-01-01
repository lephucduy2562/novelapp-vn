"""Kiểm tra biến màu hai phông, tương phản WCAG, họa tiết nền và cấu hình phông/hiệu ứng."""

from pathlib import Path
import re

import pytest


_REPO_ROOT = Path(__file__).resolve().parent.parent
_TOKENS_CSS = _REPO_ROOT / "web" / "css" / "tokens.css"
_DECOR_CSS = _REPO_ROOT / "web" / "css" / "decor.css"
_APP_CSS = _REPO_ROOT / "web" / "css" / "app.css"
_INDEX_HTML = _REPO_ROOT / "web" / "index.html"
_APP_JS = _REPO_ROOT / "web" / "js" / "app.js"
_SETTINGS_JS = _REPO_ROOT / "web" / "js" / "settings.js"
_SHELF_JS = _REPO_ROOT / "web" / "js" / "shelf.js"
_BOOK_JS = _REPO_ROOT / "web" / "js" / "book.js"
_LOGIN_JS = _REPO_ROOT / "web" / "js" / "login.js"
_EDITOR_JS = _REPO_ROOT / "web" / "js" / "editor.js"
_PRESETS_JS = _REPO_ROOT / "web" / "js" / "presets.js"
_TOOLS_JS = _REPO_ROOT / "web" / "js" / "tools.js"
_WRITING_RUNS_JS = _REPO_ROOT / "web" / "js" / "writing_runs.js"
_WRITING_STEPS_JS = _REPO_ROOT / "web" / "js" / "writing_steps.js"
_OUTLINE_REVIEW_JS = _REPO_ROOT / "web" / "js" / "outline_review.js"
_WEB_CSS_DIR = _REPO_ROOT / "web" / "css"
_WEB_JS_DIR = _REPO_ROOT / "web" / "js"

_ALLOWED_APP_CSS_COLOR_COUNTS: dict[str, int] = {}

_V4_JS_FILENAMES = (
    "characters.js",
    "editor.js",
    "settings.js",
    "tools.js",
    "world.js",
    "lore_entries.js",
    "plot_threads.js",
    "foreshadows.js",
    "address_terms.js",
    "story_events.js",
)

_V4_WORLD_JS_FILENAMES = (
    "world.js",
    "characters.js",
    "lore_entries.js",
    "plot_threads.js",
    "foreshadows.js",
    "address_terms.js",
    "story_events.js",
)

_OLD_REQUIRED_VARS = [
    "--paper",
    "--paper-2",
    "--card",
    "--ink",
    "--ink-2",
    "--ink-3",
    "--line",
    "--line-2",
    "--accent",
    "--accent-soft",
    "--on-accent",
    "--danger",
    "--danger-soft",
    "--ok",
    "--scrim",
    "--shadow",
    "--mark-block",
    "--mark-observe",
    "--mark-suggest",
    "--ui-font",
    "--font-read",
    "--sp-1",
    "--sp-2",
    "--sp-3",
    "--sp-4",
    "--sp-5",
    "--sp-6",
    "--sp-8",
    "--radius",
    "--radius-sm",
    "--radius-xs",
    "--radius-pill",
    "--t-xs",
    "--t-sm",
    "--t-base",
    "--t-lg",
    "--t-xl",
    "--reader-font-size",
    "--reader-line-height",
]

_EXPECTED_THEME_VALUES = {
    "--paper": ("#e6e5dd", "#0c0807"),
    "--paper-2": ("#e2dfd3", "#261812"),
    "--card": ("#ece9df", "#1a110d"),
    "--raised": ("#e2dfd3", "#261812"),
    "--ink": ("#171d1c", "#f3e4c6"),
    "--ink-2": ("#4c5653", "#c9b18a"),
    "--ink-3": ("#6c6156", "#948979"),
    "--line": ("rgba(23,29,28,.38)", "rgba(224,178,96,.50)"),
    "--line-2": ("rgba(23,29,28,.16)", "rgba(224,178,96,.20)"),
    "--rule": ("var(--line)", "var(--line)"),
    "--accent": ("#a8281c", "#a8281c"),
    "--accent-hover": ("#8d1f15", "#8d1f15"),
    "--on-accent": ("#fff4de", "#fff4de"),
    "--accent-text": ("#a8281c", "#eebf6a"),
    "--accent-soft": ("rgba(168,40,28,.09)", "rgba(238,191,106,.11)"),
    "--seal": ("#b13925", "#d8674f"),
    "--on-seal": ("#fdf6ea", "#1c0d09"),
    "--gilt": ("#c9972b", "#d6ac55"),
    "--danger": ("#a1262a", "#e58b7c"),
    "--danger-soft": ("rgba(161,38,42,.10)", "rgba(229,139,124,.14)"),
    "--ok": ("#3a6645", "#8fbf95"),
    "--mark-block": ("#a1262a", "#e58b7c"),
    "--mark-observe": ("#855a00", "#e0b04a"),
    "--mark-suggest": ("rgba(168,40,28,.13)", "rgba(238,191,106,.17)"),
    "--rail": ("var(--paper-2)", "var(--paper-2)"),
    "--rail-ink": ("var(--ink)", "var(--ink)"),
    "--rail-ink-2": ("var(--ink-2)", "var(--ink-2)"),
    "--scrim": ("rgba(33,29,26,.42)", "rgba(0,0,0,.6)"),
    "--radius": ("2px", "2px"),
    "--radius-sm": ("2px", "2px"),
    "--radius-xs": ("2px", "2px"),
    "--title-weight": ("500", "500"),
    "--sp-c1": ("#b5013d", "#ff99c4"),
    "--sp-c2": ("#6f5f00", "#dfc755"),
    "--sp-c3": ("#005f00", "#6dcf8b"),
    "--sp-c4": ("#0657a9", "#81c0f1"),
    "--sp-c5": ("#83399a", "#b68ad5"),
    "--sp-c6": ("#71381b", "#ba9655"),
    "--sp-c7": ("#a13f00", "#f8906d"),
    "--sp-c8": ("#006a76", "#52b1a7"),
    "--sky-ink": ("#141b1b", "#f7e8c8"),
    "--sky-ink-2": ("#2d3734", "#d8bf94"),
    "--water-ink": ("#fdf5e4", "#f4f0de"),
    "--water-ink-2": ("#d5e0d2", "#cdd8cc"),
    "--water-line": ("rgba(240,228,200,.55)", "rgba(236,226,196,.46)"),
    "--water-fill": ("rgba(5,38,46,.58)", "rgba(10,22,22,.50)"),
    "--water-shade": ("rgba(4,38,48,.74)", "rgba(8,30,38,.68)"),
    "--water-warn": ("#ffb48e", "#ffb9a0"),
}

_CONTRAST_TABLE_LIGHT = {
    ("--ink", "--card"): 14.1,
    ("--ink", "--paper"): 13.5,
    ("--ink", "--paper-2"): 12.8,
    ("--ink-2", "--card"): 6.3,
    ("--ink-2", "--paper"): 6.0,
    ("--ink-2", "--paper-2"): 5.7,
    ("--ink-3", "--card"): 5.0,
    ("--ink-3", "--paper"): 4.8,
    ("--ink-3", "--paper-2"): 4.5,
    ("--seal", "--card"): 5.0,
    ("--seal", "--paper"): 4.8,
    ("--seal", "--paper-2"): 4.5,
    ("--danger", "--card"): 6.1,
    ("--danger", "--paper"): 5.9,
    ("--danger", "--paper-2"): 5.6,
    ("--ok", "--card"): 5.5,
    ("--ok", "--paper"): 5.2,
    ("--ok", "--paper-2"): 5.0,
    ("--accent-text", "--card"): 5.8,
    ("--accent-text", "--paper"): 5.6,
    ("--accent-text", "--paper-2"): 5.3,
    ("--mark-observe", "--card"): 5.0,
    ("--mark-observe", "--paper"): 4.8,
    ("--mark-observe", "--paper-2"): 4.5,
    ("--on-accent", "--accent"): 6.4,
    ("--rail-ink", "--rail"): 12.8,
    ("--rail-ink-2", "--rail"): 5.7,
}

_CONTRAST_TABLE_DARK = {
    ("--ink", "--card"): 14.8,
    ("--ink", "--paper"): 15.9,
    ("--ink", "--paper-2"): 13.7,
    ("--ink-2", "--card"): 9.0,
    ("--ink-2", "--paper"): 9.6,
    ("--ink-2", "--paper-2"): 8.3,
    ("--ink-3", "--card"): 5.4,
    ("--ink-3", "--paper"): 5.8,
    ("--ink-3", "--paper-2"): 5.0,
    ("--accent-text", "--card"): 10.9,
    ("--accent-text", "--paper"): 11.7,
    ("--accent-text", "--paper-2"): 10.1,
    ("--seal", "--card"): 5.3,
    ("--seal", "--paper"): 5.7,
    ("--seal", "--paper-2"): 4.9,
    ("--pearl", "--card"): 9.2,
    ("--pearl", "--paper"): 9.9,
    ("--pearl", "--paper-2"): 8.5,
    ("--danger", "--card"): 7.4,
    ("--danger", "--paper"): 7.9,
    ("--danger", "--paper-2"): 6.8,
    ("--ok", "--card"): 8.9,
    ("--ok", "--paper"): 9.5,
    ("--ok", "--paper-2"): 8.2,
    ("--on-accent", "--accent"): 6.4,
}

_DARK_RAISED_TEXT_VARS = [
    "--ink",
    "--ink-2",
    "--ink-3",
    "--accent-text",
    "--seal",
    "--pearl",
    "--danger",
    "--ok",
]

def _strip_css_comments(css_text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css_text, flags=re.S)


def _parse_css_blocks(css_text: str) -> list[tuple[str, dict[str, str]]]:
    cleaned = _strip_css_comments(css_text)
    blocks: list[tuple[str, dict[str, str]]] = []
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", cleaned, flags=re.S):
        selector = " ".join(match.group(1).split())
        body = match.group(2)
        props: dict[str, str] = {}
        for item in body.split(";"):
            stmt = item.strip()
            if not stmt or ":" not in stmt:
                continue
            key, val = stmt.split(":", 1)
            props[key.strip()] = val.strip()
        blocks.append((selector, props))
    return blocks


def _normalize_css_value(value: str) -> str:
    return re.sub(r"\s+", "", value).lower()


def _find_theme_blocks(css_text: str) -> tuple[dict[str, str], dict[str, str], list[str]]:
    blocks = _parse_css_blocks(css_text)
    selectors = [sel for sel, _ in blocks]
    light_blocks = [props for sel, props in blocks if '[data-theme="light"]' in sel]
    dark_blocks = [props for sel, props in blocks if '[data-theme="dark"]' in sel]
    assert len(light_blocks) == 1, f"Cần đúng 1 khối light, thấy {len(light_blocks)}"
    assert len(dark_blocks) == 1, f"Cần đúng 1 khối dark, thấy {len(dark_blocks)}"
    return light_blocks[0], dark_blocks[0], selectors


def _relative_luminance(hex_color: str) -> float:
    raw = hex_color.strip().lstrip("#")
    assert len(raw) == 6, f"Chỉ hỗ trợ màu hex 6 ký tự, nhận: {hex_color}"
    channels = [int(raw[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    linear = [
        c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
        for c in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast_ratio(color_a: str, color_b: str) -> float:
    lum_a = _relative_luminance(color_a)
    lum_b = _relative_luminance(color_b)
    lighter = max(lum_a, lum_b)
    darker = min(lum_a, lum_b)
    return (lighter + 0.05) / (darker + 0.05)


def _resolve_var(theme_vars: dict[str, str], name: str) -> str:
    value = theme_vars[name]
    ref = re.fullmatch(r"var\((--[\w-]+)\)", value)
    return _resolve_var(theme_vars, ref.group(1)) if ref else value


def _check_contrast_from_css(css_text: str) -> tuple[list[str], list[str]]:
    light_vars, dark_vars, _ = _find_theme_blocks(css_text)
    mismatches: list[str] = []
    report_lines: list[str] = []

    for theme_name, theme_vars, table in (
        ("Giấy dó", light_vars, _CONTRAST_TABLE_LIGHT),
        ("Sơn mài", dark_vars, _CONTRAST_TABLE_DARK),
    ):
        for (fg_var, bg_var), expected in table.items():
            measured = _contrast_ratio(
                _resolve_var(theme_vars, fg_var), _resolve_var(theme_vars, bg_var)
            )
            diff = abs(measured - expected)
            report_lines.append(
                f"{theme_name:8s} | {fg_var:14s} / {bg_var:9s} | đo={measured:5.2f} | bảng={expected:4.1f} | lệch={diff:4.2f}"
            )
            if diff > 0.1:
                mismatches.append(
                    f"{theme_name} {fg_var}/{bg_var}: đo {measured:.2f}, bảng {expected:.1f} (lệch {diff:.2f} > 0.1)"
                )
            if measured < 4.5:
                mismatches.append(f"{theme_name} {fg_var}/{bg_var}: đo {measured:.2f} < 4.5")

    for fg_var in _DARK_RAISED_TEXT_VARS:
        measured = _contrast_ratio(dark_vars[fg_var], dark_vars["--raised"])
        report_lines.append(
            f"{'Sơn mài':8s} | {fg_var:14s} / {'--raised':9s} | đo={measured:5.2f} | min= 4.6"
        )
        if measured < 4.6:
            mismatches.append(
                f"Sơn mài {fg_var}/--raised: đo {measured:.2f} < 4.6"
            )

    return mismatches, report_lines


def _find_old_theme_word_violations(
    file_entries: list[tuple[str, str, bool]],
) -> list[str]:
    """Tìm từ 'sage'/'indigo' (nguyên từ); allow_migration=True cho phép dòng chứa 'light'/'dark'."""
    pattern = re.compile(r"\b(sage|indigo)\b", re.IGNORECASE)
    violations: list[str] = []
    for rel_path, content, allow_migration in file_entries:
        for line_no, line in enumerate(content.splitlines(), start=1):
            if not pattern.search(line):
                continue
            if allow_migration and ('"light"' in line or '"dark"' in line):
                continue
            violations.append(f"{rel_path}:{line_no}: {line.strip()}")
    return violations


def test_tokens_has_only_light_and_dark_blocks() -> None:
    css_text = _TOKENS_CSS.read_text(encoding="utf-8")
    _, _, selectors = _find_theme_blocks(css_text)
    for sel in selectors:
        low = sel.lower()
        assert not re.search(r"\b(sage|indigo)\b", low), f"Bộ chọn cũ còn tồn tại: {sel}"
        assert "*=" not in sel, f"Không được dùng bộ chọn *=: {sel}"
        if "data-theme" in low:
            assert "html" not in low, f"Bộ chọn data-theme không được gắn html: {sel}"


def test_tokens_values_match_design_table() -> None:
    css_text = _TOKENS_CSS.read_text(encoding="utf-8")
    light_vars, dark_vars, _ = _find_theme_blocks(css_text)

    for var_name, (expected_light, expected_dark) in _EXPECTED_THEME_VALUES.items():
        assert var_name in light_vars, f"Thiếu {var_name} ở khối Giấy dó"
        assert var_name in dark_vars, f"Thiếu {var_name} ở khối Sơn mài"
        assert _normalize_css_value(light_vars[var_name]) == _normalize_css_value(
            expected_light
        ), f"Sai giá trị Giấy dó {var_name}: {light_vars[var_name]}"
        assert _normalize_css_value(dark_vars[var_name]) == _normalize_css_value(
            expected_dark
        ), f"Sai giá trị Sơn mài {var_name}: {dark_vars[var_name]}"

    assert "--pearl" not in light_vars, "--pearl không được có trong khối Giấy dó"
    assert _normalize_css_value(dark_vars["--pearl"]) == "#7cc4b4"

    for extra_var in ("--shadow", "--shadow-pop"):
        assert extra_var in light_vars, f"Thiếu {extra_var} ở khối Giấy dó"
        assert extra_var in dark_vars, f"Thiếu {extra_var} ở khối Sơn mài"


def test_tokens_keep_all_legacy_variables() -> None:
    css_text = _TOKENS_CSS.read_text(encoding="utf-8")
    all_props: set[str] = set()
    for _, props in _parse_css_blocks(css_text):
        all_props.update(props.keys())

    missing = [var for var in _OLD_REQUIRED_VARS if var not in all_props]
    assert not missing, f"Thiếu biến bản cũ trong tokens.css: {missing}"


def test_wcag_contrast_matches_design_table() -> None:
    css_text = _TOKENS_CSS.read_text(encoding="utf-8")
    mismatches, report_lines = _check_contrast_from_css(css_text)
    print("\n--- Bảng đo tương phản WCAG 2.x ---")
    for line in report_lines:
        print(line)
    assert not mismatches, "Sai lệch tương phản:\n" + "\n".join(mismatches)


def test_contrast_checker_selfcheck_negative_cases() -> None:
    assert _contrast_ratio("#000000", "#ffffff") == pytest.approx(21.0, abs=1e-6)
    assert _contrast_ratio("#3a4b5c", "#3a4b5c") == pytest.approx(1.0, abs=1e-6)

    css_text = _TOKENS_CSS.read_text(encoding="utf-8")
    fake_css = css_text.replace("--ink-3: #6c6156;", "--ink-3: #9a9086;", 1)
    assert fake_css != css_text
    mismatches, _ = _check_contrast_from_css(fake_css)
    assert any("--ink-3" in item for item in mismatches)


def test_decor_and_web_assets_remove_old_motifs_and_themes() -> None:
    decor_text = _DECOR_CSS.read_text(encoding="utf-8")
    decor_low = decor_text.lower()
    for forbidden in ("--decor-", "bamboo", "ripple"):
        assert forbidden not in decor_low, f"Còn sót '{forbidden}' trong decor.css"

    entries: list[tuple[str, str, bool]] = []
    for css_file in sorted(_WEB_CSS_DIR.glob("*.css")):
        entries.append((f"web/css/{css_file.name}", css_file.read_text(encoding="utf-8"), False))
    for js_file in sorted(_WEB_JS_DIR.glob("*.js")):
        allow = js_file.name == "app.js"
        entries.append((f"web/js/{js_file.name}", js_file.read_text(encoding="utf-8"), allow))
    entries.append(("web/index.html", _INDEX_HTML.read_text(encoding="utf-8"), True))

    violations = _find_old_theme_word_violations(entries)
    assert not violations, "Còn từ khóa bộ màu cũ ngoài dòng chuyển đổi:\n" + "\n".join(violations)

    # Ca tự kiểm âm tính và dương tính cho bộ lọc nguyên từ
    safe_samples = [("web/js/sample.js", "const message = 'usage'; const USAGE = 1;", False)]
    assert _find_old_theme_word_violations(safe_samples) == []

    bad_samples = [("web/js/sample.js", 'const t = "sage";', False)]
    assert len(_find_old_theme_word_violations(bad_samples)) == 1


def test_index_html_antiflash_script_and_root_attributes() -> None:
    html_text = _INDEX_HTML.read_text(encoding="utf-8")
    html_tag_match = re.search(r"<html\b[^>]*>", html_text, flags=re.I)
    assert html_tag_match is not None
    html_tag = html_tag_match.group(0)
    assert 'data-theme="light"' in html_tag
    assert 'data-motion="on"' in html_tag

    first_script = re.search(r"<script\b([^>]*)>(.*?)</script>", html_text, flags=re.I | re.S)
    first_stylesheet = re.search(r'<link\b[^>]*rel=["\']stylesheet["\'][^>]*>', html_text, flags=re.I)
    assert first_script is not None
    assert first_stylesheet is not None
    assert first_script.start() < first_stylesheet.start(), "Script chống nháy phải đứng trước stylesheet đầu tiên"

    script_attrs = first_script.group(1).lower()
    for forbidden_attr in ("src", "defer", "async"):
        assert not re.search(rf"\b{forbidden_attr}\b", script_attrs), f"Script chống nháy không được có {forbidden_attr}"

    script_body = first_script.group(2)
    for keyword in ("novelapp_theme", "novelapp_motion", "prefers-color-scheme"):
        assert keyword in script_body, f"Script chống nháy thiếu '{keyword}'"


def test_js_theme_and_motion_api_updated() -> None:
    app_js = _APP_JS.read_text(encoding="utf-8")
    themes_match = re.search(r"const\s+APP_THEMES\s*=\s*\[(.*?)\];", app_js, flags=re.S)
    assert themes_match is not None, "Không tìm thấy APP_THEMES trong app.js"
    theme_ids = re.findall(r'id:\s*"([^"]+)"', themes_match.group(1))
    assert theme_ids == ["system", "light", "dark"], f"APP_THEMES sai thứ tự/giá trị: {theme_ids}"

    for fn_name in ("resolveAppTheme", "getAppMotion", "setAppMotion"):
        assert re.search(rf"\bfunction\s+{fn_name}\s*\(", app_js), f"Thiếu hàm {fn_name} trong app.js"

    forbidden_in_js = [
        "cycleAppTheme",
        "getAppThemeLabel",
        "Đêm nâu",
        "Trà xanh",
        "Mực lam",
        "Giấy ngà",
    ]
    for js_file in sorted(_WEB_JS_DIR.glob("*.js")):
        content = js_file.read_text(encoding="utf-8")
        for token in forbidden_in_js:
            assert token not in content, f"Còn sót '{token}' trong {js_file.name}"


def _find_css_literal_colors(css_text: str) -> list[tuple[int, str, str]]:
    """Tìm mã màu hex hoặc rgb()/rgba() ngoài chú thích CSS, giữ nguyên số dòng."""
    without_comments = re.sub(
        r"/\*.*?\*/",
        lambda match: "\n" * match.group(0).count("\n"),
        css_text,
        flags=re.S,
    )
    pattern = re.compile(r"#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)|rgba?\(")
    findings: list[tuple[int, str, str]] = []
    for line_no, line in enumerate(without_comments.splitlines(), start=1):
        for match in pattern.finditer(line):
            findings.append((line_no, match.group(0), line.strip()))
    return findings


def test_app_css_has_no_new_literal_colors() -> None:
    app_css_text = _APP_CSS.read_text(encoding="utf-8")
    findings = _find_css_literal_colors(app_css_text)

    counts: dict[str, int] = {}
    unexpected: list[str] = []
    for line_no, token, line_text in findings:
        counts[token] = counts.get(token, 0) + 1
        if token not in _ALLOWED_APP_CSS_COLOR_COUNTS or (
            counts[token] > _ALLOWED_APP_CSS_COLOR_COUNTS[token]
        ):
            unexpected.append(f"dòng {line_no}: {token} — {line_text}")

    assert not unexpected, "Phát hiện mã màu viết thẳng mới trong app.css:\n" + "\n".join(unexpected)
    assert counts == _ALLOWED_APP_CSS_COLOR_COUNTS, (
        f"Số lượng mã màu cũ trong app.css thay đổi: {counts} != {_ALLOWED_APP_CSS_COLOR_COUNTS}"
    )

    # Ca thử dương tính và âm tính
    assert _find_css_literal_colors(".x{color:#123456}") == [
        (1, "#123456", ".x{color:#123456}")
    ]
    assert (
        _find_css_literal_colors(
            ".seal{filter:url(#rough)}\n#app-root{color:var(--ink)}"
        )
        == []
    )


def test_index_html_brand_seal_and_torn_edge_filter() -> None:
    html_text = _INDEX_HTML.read_text(encoding="utf-8")
    assert '<filter id="torn-edge"' in html_text, "index.html thiếu <filter id=\"torn-edge\""

    brand_match = re.search(
        r'<div\s+class="nav-brand"[^>]*>(.*?)</div>',
        html_text,
        flags=re.S,
    )
    assert brand_match is not None, "Không tìm thấy .nav-brand trong index.html"
    brand_inner = brand_match.group(1)
    assert 'class="seal"' in brand_inner, ".nav-brand thiếu class=\"seal\""
    assert 'id="nav-book-title"' in brand_inner, ".nav-brand thiếu tên sách đang mở (GĐ8c §2.2)"


def test_one_vermilion_primary_button_for_both_themes() -> None:
    """GĐ8c §3.2: nút chính là nút son, một luật dùng cho cả hai nền, không họa tiết riêng."""
    blocks = _parse_css_blocks(_APP_CSS.read_text(encoding="utf-8"))
    base = [props for sel, props in blocks if ".btn-primary" in sel.split(", ") and "background" in props]
    assert len(base) == 1
    assert base[0]["background"] == "var(--accent)"
    assert base[0]["color"] == "var(--on-accent)"

    hover = [props for sel, props in blocks if sel == ".btn-primary:hover"]
    assert len(hover) == 1
    assert hover[0]["background"] == "var(--accent-hover)"
    assert hover[0]["color"] == "var(--on-accent)"

    decor_selectors = [sel for sel, _ in _parse_css_blocks(_DECOR_CSS.read_text(encoding="utf-8"))]
    assert not [sel for sel in decor_selectors if ".btn-primary" in sel]


def _find_invalid_outline_none_selectors(css_text: str) -> list[str]:
    """Trả về các bộ chọn đặt outline: none/0 ngoài .input:focus và .textarea:focus."""
    invalid: list[str] = []
    for selector, props in _parse_css_blocks(css_text):
        outline_val = _normalize_css_value(props.get("outline", ""))
        outline_style = _normalize_css_value(props.get("outline-style", ""))
        if outline_val in {"none", "0", "0px"} or outline_style == "none":
            inner_selector = selector.rsplit("{", 1)[-1].strip()
            for part in inner_selector.split(","):
                part_clean = part.strip()
                # .main-container là cả vùng nội dung, nhận tiêu điểm bằng mã khi đổi màn, không phải một nút
                if part_clean == ".main-container:focus":
                    continue
                if ".input:focus" not in part_clean and ".textarea:focus" not in part_clean:
                    invalid.append(part_clean)
    return invalid


def test_focus_visible_rules_and_no_forbidden_outline_none() -> None:
    app_css_text = _APP_CSS.read_text(encoding="utf-8")
    blocks = _parse_css_blocks(app_css_text)

    base = [props for sel, props in blocks if sel == ":focus-visible"]
    assert len(base) == 1
    assert base[0]["outline"] == "2px solid var(--accent-text)"
    # son trên nền then chỉ đạt 2,6:1 nên viền tiêu điểm không dùng --accent
    for sel, props in blocks:
        if ":focus" in sel:
            for key in ("outline", "outline-color"):
                assert "var(--accent)" not in props.get(key, ""), sel

    invalid_outlines = _find_invalid_outline_none_selectors(app_css_text)
    assert not invalid_outlines, (
        "Phát hiện luật outline: none/0 ngoài .input:focus / .textarea:focus: "
        + ", ".join(invalid_outlines)
    )

    # Ca thử dương tính và âm tính
    assert _find_invalid_outline_none_selectors(".x:focus{outline:none}") == [".x:focus"]
    assert _find_invalid_outline_none_selectors(".input:focus{outline:none}") == []


def test_modal_panel_width_and_dark_theme_rule() -> None:
    app_css_text = _APP_CSS.read_text(encoding="utf-8")
    modal_blocks = [
        props for sel, props in _parse_css_blocks(app_css_text) if sel == ".modal-panel"
    ]
    assert modal_blocks, "Không tìm thấy khối .modal-panel trong app.css"
    assert any(
        _normalize_css_value(props.get("max-width", "")) == "520px"
        for props in modal_blocks
    ), ".modal-panel trong app.css chưa đặt max-width: 520px"

    decor_text = _DECOR_CSS.read_text(encoding="utf-8")
    decor_selectors = {
        _normalize_css_value(sel) for sel, _ in _parse_css_blocks(decor_text)
    }
    assert '[data-theme="dark"].modal-panel' in decor_selectors, (
        "decor.css thiếu luật [data-theme=\"dark\"] .modal-panel"
    )


def test_settings_js_motion_switch_class_and_no_inline_style() -> None:
    settings_text = _SETTINGS_JS.read_text(encoding="utf-8")
    # 8b.9a: công tắc Hiệu ứng chuyển động dùng thành phần _uiRenderSwitch (id settings-motion-switch)
    assert 'motionBtn.id = "settings-motion-switch"' in settings_text
    assert "_uiRenderSwitch(" in settings_text
    assert '_cdFieldName(motionLabel, "cd_motion", motionBtn.id)' in settings_text, (
        "Tên công tắc Hiệu ứng chuyển động phải gắn với công tắc"
    )
    assert "motionRow.style" not in settings_text, (
        "settings.js vẫn còn gán kiểu trực tiếp qua motionRow.style"
    )
    assert ".style." not in settings_text, (
        "settings.js không được gán kiểu trực tiếp qua .style."
    )


def test_app_css_html_body_overflow_clip_for_sticky_nav() -> None:
    app_css_text = _APP_CSS.read_text(encoding="utf-8")
    blocks = _parse_css_blocks(app_css_text)

    has_clip = False
    for selector, props in blocks:
        parts = [part.strip() for part in selector.rsplit("{", 1)[-1].split(",")]
        if {"html", "body"}.issubset(parts) and _normalize_css_value(
            props.get("overflow-x", "")
        ) == "clip":
            has_clip = True
        if any(part in {"html", "body"} for part in parts):
            assert _normalize_css_value(props.get("overflow-x", "")) != "hidden", (
                f"Luật '{selector}' trong app.css vẫn đặt overflow-x: hidden"
            )

    assert has_clip, "app.css thiếu luật html, body đặt overflow-x: clip"


def test_shelf_js_has_no_hex_colors_or_old_covers() -> None:
    shelf_text = _SHELF_JS.read_text(encoding="utf-8")
    hex_matches = re.findall(r"#[0-9a-fA-F]{3,8}\b", shelf_text)
    assert not hex_matches, f"shelf.js vẫn còn mã màu hex viết thẳng: {hex_matches}"
    assert "--cover-" not in shelf_text, "Tủ sách không còn bìa sách, mỗi cuốn là một hòn núi (GĐ8c 8c.3)"
    assert "_BOOK_COVER_MOONS" not in shelf_text, "shelf.js không còn dùng bảng vầng trăng (đã chuyển bìa trơn 8b.9c)"
    assert "book-cover-stamp" not in shelf_text, "shelf.js không còn dùng triện chữ đầu trên bìa (8b.9c)"


def test_shelf_and_book_single_primary_button() -> None:
    shelf_text = _SHELF_JS.read_text(encoding="utf-8")
    assert "_uiRenderNextBar(" in shelf_text, (
        "shelf.js phải dùng _uiRenderNextBar cho đúng 1 nút chính trên màn Tủ sách"
    )
    # Tủ sách trống thì dòng Việc tiếp theo không có nút, nút chính nằm ở thẻ Tạo sách cùng AI (GĐ8d 8d.1).
    ways = shelf_text[shelf_text.index("function _shBuildWays") : shelf_text.index("function _shBuildPeak")]
    assert shelf_text.count("btn-primary") == ways.count("btn-primary") == 1, (
        "shelf.js không được hardcode btn-primary ngoài _uiRenderNextBar, hộp thoại _uiOpenDialog và thẻ khi tủ trống"
    )

    book_text = _BOOK_JS.read_text(encoding="utf-8")
    assert "_uiRenderNextBar(" in book_text, (
        "book.js phải dùng _uiRenderNextBar cho đúng 1 nút chính trên màn Tổng quan"
    )
    assert "btn-primary" not in book_text, (
        "book.js không được hardcode btn-primary ngoài _uiRenderNextBar và hộp thoại _uiOpenDialog"
    )


def _find_unbound_label_vars(js_text: str) -> list[str]:
    """Trả về tên biến <label> tạo bằng createElement nhưng chưa gắn htmlFor/for."""
    label_vars = re.findall(
        r'(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*document\.createElement\(\s*["\']label["\']\s*\)',
        js_text,
    )
    unbound: list[str] = []
    for var_name in label_vars:
        escaped = re.escape(var_name)
        has_html_for = re.search(rf"\b{escaped}\.htmlFor\s*=", js_text) is not None
        has_set_attr = (
            re.search(rf'\b{escaped}\.setAttribute\(\s*["\']for["\']\s*,', js_text)
            is not None
        )
        if not (has_html_for or has_set_attr):
            unbound.append(var_name)
    return unbound


def test_login_js_label_for_and_no_inline_width() -> None:
    login_text = _LOGIN_JS.read_text(encoding="utf-8")
    assert "style.width" not in login_text, "login.js vẫn còn gán style.width trực tiếp"

    label_vars = re.findall(
        r'document\.createElement\(\s*["\']label["\']\s*\)',
        login_text,
    )
    assert len(label_vars) >= 3, "login.js thiếu nhãn <label> tạo cho các ô mật khẩu"

    unbound = _find_unbound_label_vars(login_text)
    assert not unbound, f"Các nhãn trong login.js chưa gắn for/htmlFor: {unbound}"

    for expected_id in ("login-password", "login-password-new", "login-password-confirm"):
        assert expected_id in login_text, f"login.js thiếu id '{expected_id}'"

    # Ca thử âm tính
    assert _find_unbound_label_vars('const lbl = document.createElement("label");') == ["lbl"]


def _find_js_literal_colors(js_text: str) -> list[str]:
    """Tìm mã màu hex hoặc rgb()/rgba() viết thẳng trong mã JS."""
    return re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)|rgba?\(", js_text)


def _find_disallowed_inline_style_uses(js_text: str) -> list[str]:
    """Tìm mọi lần gán .style. ngoại trừ style.setProperty(\"--tree-level\", ...)."""
    disallowed: list[str] = []
    for line_no, line in enumerate(js_text.splitlines(), start=1):
        for match in re.finditer(r"\.style\.", line):
            tail = line[match.start() :]
            if not tail.startswith('.style.setProperty("--tree-level"'):
                disallowed.append(f"dòng {line_no}: {line.strip()}")
    return disallowed


def _find_colored_thick_left_borders(css_text: str) -> list[str]:
    """Tìm luật CSS đặt border-left dày >= 2px kèm biến màu nhấn/cảnh báo/triện."""
    findings: list[str] = []
    color_var_re = re.compile(r"var\(\s*--(?:danger|accent|seal)\b")
    width_re = re.compile(r"(\d+(?:\.\d+)?)\s*px\b", flags=re.I)
    for selector, props in _parse_css_blocks(css_text):
        border_left = props.get("border-left", "")
        if not border_left or not color_var_re.search(border_left):
            continue
        widths = [float(val) for val in width_re.findall(border_left)]
        if any(width >= 2.0 for width in widths):
            findings.append(f"{selector} -> border-left: {border_left}")
    return findings


def test_v4_js_files_have_no_literal_colors() -> None:
    for filename in _V4_JS_FILENAMES:
        js_text = (_WEB_JS_DIR / filename).read_text(encoding="utf-8")
        colors = _find_js_literal_colors(js_text)
        assert not colors, f"{filename} vẫn còn mã màu viết thẳng: {colors}"


def test_v4_js_files_have_no_disallowed_inline_styles() -> None:
    for filename in _V4_JS_FILENAMES:
        js_text = (_WEB_JS_DIR / filename).read_text(encoding="utf-8")
        disallowed = _find_disallowed_inline_style_uses(js_text)
        assert not disallowed, (
            f"{filename} vẫn còn .style. ngoài --tree-level:\n"
            + "\n".join(disallowed)
        )
        tree_level_count = js_text.count('style.setProperty("--tree-level"')
        expected_count = 1 if filename == "plot_threads.js" else 0
        assert tree_level_count == expected_count, (
            f"{filename} có {tree_level_count} chỗ --tree-level, mong đợi {expected_count}"
        )

    # Ca thử âm tính
    assert _find_disallowed_inline_style_uses('x.style.marginTop = "0";')


def test_v4_app_css_has_no_colored_left_border_on_cards() -> None:
    app_css_text = _APP_CSS.read_text(encoding="utf-8")
    findings = _find_colored_thick_left_borders(app_css_text)
    assert not findings, (
        "app.css còn luật viền trái màu dày >= 2px:\n" + "\n".join(findings)
    )

    # Ca thử âm tính
    assert _find_colored_thick_left_borders(
        ".fake-card { border-left: 3px solid var(--danger); }"
    )
    assert _find_colored_thick_left_borders(
        ".fake-card { border-left: 2px solid var(--accent); }"
    )
    assert _find_colored_thick_left_borders(
        ".fake-card { border-left: 4px solid var(--seal); }"
    )


def test_v4_world_danger_buttons_have_trash_icon_and_settings_has_none() -> None:
    world_js_text = (_WEB_JS_DIR / "world.js").read_text(encoding="utf-8")
    for path_str in (
        "M3 6h18",
        "M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2",
        "M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6",
    ):
        assert path_str in world_js_text, f"world.js thiếu nét thùng rác '{path_str}'"

    for filename in _V4_WORLD_JS_FILENAMES:
        js_text = (_WEB_JS_DIR / filename).read_text(encoding="utf-8")
        if filename == "lore_entries.js":
            # 8b.8a: lore_entries.js dùng hộp thoại _uiConfirm(danger: true, dangerIcon: "i-trash")
            assert 'dangerIcon: "i-trash"' in js_text, "lore_entries.js thiếu dangerIcon i-trash"
            continue
        if filename == "plot_threads.js":
            # 8b.8b: plot_threads.js dùng btn btn-sm btn-danger kèm _ptIcon("i-trash", ...)
            assert '"btn btn-sm btn-danger"' in js_text, "plot_threads.js thiếu nút btn-danger"
            assert '_ptIcon("i-trash"' in js_text, "plot_threads.js nút nguy hiểm thiếu biểu tượng i-trash"
            continue
        if filename in ("foreshadows.js", "story_events.js"):
            # 8b.8c: nút nguy hiểm nằm ở menu, ở hộp hỏi lại và ở nhóm thùng rác; cái nào cũng kèm i-trash
            js_lines = js_text.splitlines()
            danger_rows = [
                idx for idx, line in enumerate(js_lines)
                if "danger: true" in line or "btn-danger" in line
            ]
            assert danger_rows, f"{filename} phải có ít nhất 1 nút nguy hiểm"
            for idx in danger_rows:
                assert "i-trash" in "\n".join(js_lines[max(0, idx - 1): idx + 2]), (
                    f"{filename}:{idx + 1} nút nguy hiểm thiếu biểu tượng i-trash"
                )
            continue
        # 8c.8, 8c.10: ba file này không tự dựng nút nguy hiểm, chỉ mở hộp hỏi lại hay menu dùng chung
        assert "btn-danger" not in js_text, f"{filename} không tự dựng nút btn-danger"
        assert re.search(r"danger:\s*true", js_text), f"{filename} phải có ít nhất 1 việc nguy hiểm"

    # Nút Xóa hẳn ở Thùng rác nhân vật
    for filename in ("character_presence.js",):
        js_text = (_WEB_JS_DIR / filename).read_text(encoding="utf-8")
        danger_count = len(re.findall(r'"btn btn-danger btn-sm"', js_text))
        # Chỉ đếm lời gọi gắn biểu tượng thùng rác, không tính dòng khai báo hằng
        icon_call_count = js_text.count("_createWorldSvgIcon(_WORLD_TRASH_ICON_PATHS)")
        assert danger_count >= 1, f"{filename} phải có ít nhất 1 nút btn-danger"
        assert danger_count <= icon_call_count, (
            f"{filename}: số nút btn-danger ({danger_count}) vượt quá số lần gắn "
            f"_WORLD_TRASH_ICON_PATHS ({icon_call_count})"
        )

    settings_text = _SETTINGS_JS.read_text(encoding="utf-8")
    # 8b.9a: nút Bỏ nhà cung cấp theo trang mẫu dùng btn-danger; nút Đăng xuất giữ btn thường
    assert 'logoutBtn.className = "btn"' in settings_text, (
        "settings.js nút Đăng xuất phải dùng btn"
    )


def test_v4_editor_structure_and_primary_count() -> None:
    editor_text = _EDITOR_JS.read_text(encoding="utf-8")
    # 8c.5: dấu lưu chỉ còn một, do _uiUpdateSaveMark ở app.js vẽ
    for token in ("_uiUpdateSaveMark", "editor-chapter-number", "editor-drawer-scrim"):
        assert token in editor_text, f"editor.js thiếu '{token}'"

    primary_count = len(re.findall(r"btn-primary", editor_text))
    assert editor_text.count('"btn btn-primary"') == 2 and primary_count == 3, (
        f"editor.js chỉ được có đúng 3 chỗ btn-primary (Lưu, Khôi phục bản này, Lưu vào sách), hiện có {primary_count}"
    )



def test_v4_settings_has_no_primary_and_uses_theme_choice() -> None:
    settings_text = _SETTINGS_JS.read_text(encoding="utf-8")
    assert "btn-primary" not in settings_text, (
        "settings.js không được còn btn-primary"
    )
    assert "theme-choice" in settings_text, (
        "settings.js chưa dùng lớp theme-choice cho nhóm chọn phông"
    )


def _split_css_top_level(text: str, delimiter: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    quote_char: str | None = None
    paren_depth = 0
    bracket_depth = 0
    escaped = False

    for ch in text:
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if quote_char is not None:
            buf.append(ch)
            if ch == "\\":
                escaped = True
            elif ch == quote_char:
                quote_char = None
            continue
        if ch in ('"', "'"):
            quote_char = ch
            buf.append(ch)
        elif ch == "(":
            paren_depth += 1
            buf.append(ch)
        elif ch == ")":
            paren_depth = max(0, paren_depth - 1)
            buf.append(ch)
        elif ch == "[":
            bracket_depth += 1
            buf.append(ch)
        elif ch == "]":
            bracket_depth = max(0, bracket_depth - 1)
            buf.append(ch)
        elif ch == delimiter and paren_depth == 0 and bracket_depth == 0:
            part = "".join(buf).strip()
            if part:
                parts.append(part)
            buf.clear()
        else:
            buf.append(ch)

    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _parse_css_declarations(body: str) -> dict[str, str]:
    decls: dict[str, str] = {}
    for item in _split_css_top_level(body, ";"):
        if ":" not in item:
            continue
        prop, val = item.split(":", 1)
        decls[prop.strip().lower()] = val.strip()
    return decls


def _iter_css_rule_contexts(
    css_text: str,
) -> list[tuple[tuple[str, ...], str, dict[str, str]]]:
    """Tách mọi khối khai báo CSS kèm chuỗi @media/@keyframes bao ngoài."""
    clean = _strip_css_comments(css_text)
    results: list[tuple[tuple[str, ...], str, dict[str, str]]] = []
    block_stack: list[tuple[str, bool, tuple[str, ...]]] = []
    buf: list[str] = []
    quote_char: str | None = None
    escaped = False

    for ch in clean:
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if quote_char is not None:
            buf.append(ch)
            if ch == "\\":
                escaped = True
            elif ch == quote_char:
                quote_char = None
            continue
        if ch in ('"', "'"):
            quote_char = ch
            buf.append(ch)
            continue

        if ch == "{":
            header = "".join(buf).strip()
            buf.clear()
            outer_ats = tuple(h for h, is_at, _ in block_stack if is_at)
            is_at = header.startswith("@")
            block_stack.append((header, is_at, outer_ats))
        elif ch == "}":
            body = "".join(buf).strip()
            buf.clear()
            if block_stack:
                header, is_at, outer_ats = block_stack.pop()
                if not is_at:
                    results.append((outer_ats, header, _parse_css_declarations(body)))
        else:
            buf.append(ch)

    return results


def _find_global_motion_kill_rules(css_text: str) -> list[str]:
    violations: list[str] = []
    star_selectors = {"*", "*::before", "*::after", "*:before", "*:after"}
    for _at_rules, selector, decls in _iter_css_rule_contexts(css_text):
        branches = [
            re.sub(r"\s+", "", branch)
            for branch in _split_css_top_level(selector, ",")
        ]
        if not any(b in star_selectors for b in branches):
            continue
        for prop in ("transition", "animation"):
            val = re.sub(r"\s+", "", decls.get(prop, "")).lower()
            if val in {"none", "none!important"}:
                violations.append(f"{selector} -> {prop}: {decls[prop]}")
    return violations


def _find_unconditional_motion_rules(css_text: str) -> list[str]:
    motion_props_re = re.compile(
        r"\b(translate|scale|rotate|filter|clip-path|transform|all)\b",
        re.IGNORECASE,
    )
    violations: list[str] = []
    for at_rules, selector, decls in _iter_css_rule_contexts(css_text):
        if any(ar.lstrip().lower().startswith("@keyframes") for ar in at_rules):
            continue

        needs_guard = False
        for anim_prop in ("animation", "animation-name"):
            if anim_prop in decls:
                norm = re.sub(r"!important", "", decls[anim_prop], flags=re.IGNORECASE)
                if norm.strip().lower() not in {"", "none"}:
                    needs_guard = True

        for trans_prop in ("transition", "transition-property"):
            if trans_prop in decls and motion_props_re.search(decls[trans_prop]):
                needs_guard = True

        if not needs_guard:
            continue

        in_no_pref_media = any(
            "prefers-reduced-motion:no-preference" in re.sub(r"\s+", "", ar).lower()
            for ar in at_rules
        )
        if not in_no_pref_media:
            violations.append(f"Thiếu @media no-preference: {selector}")
            continue

        branches = _split_css_top_level(selector, ",")
        for branch in branches:
            compact = re.sub(r"\s+", "", branch)
            if '[data-motion="on"]' not in compact and "[data-motion='on']" not in compact:
                violations.append(f'Nhánh thiếu [data-motion="on"]: {branch}')
    return violations


def test_v5_no_global_star_transition_or_animation_kill() -> None:
    app_violations = _find_global_motion_kill_rules(_APP_CSS.read_text(encoding="utf-8"))
    decor_violations = _find_global_motion_kill_rules(_DECOR_CSS.read_text(encoding="utf-8"))
    assert not app_violations, f"app.css còn luật ép tắt * toàn trang: {app_violations}"
    assert not decor_violations, f"decor.css còn luật ép tắt * toàn trang: {decor_violations}"

    # Ca âm tính và ca ngoại lệ view-transition
    assert _find_global_motion_kill_rules(
        "@media (prefers-reduced-motion: reduce) { *, *::before, *::after { transition: none !important; animation: none !important; } }"
    )
    assert not _find_global_motion_kill_rules(
        "@media (prefers-reduced-motion: reduce) { ::view-transition-group(*) { animation: none !important; } }"
    )


def test_v5_all_animations_and_motion_transitions_are_conditional() -> None:
    app_violations = _find_unconditional_motion_rules(_APP_CSS.read_text(encoding="utf-8"))
    decor_violations = _find_unconditional_motion_rules(_DECOR_CSS.read_text(encoding="utf-8"))
    assert not app_violations, f"app.css có chuyển động ngoài điều kiện: {app_violations}"
    assert not decor_violations, f"decor.css có chuyển động ngoài điều kiện: {decor_violations}"

    # Ca âm tính bắt buộc phát hiện được vi phạm
    assert _find_unconditional_motion_rules(".x { animation: sweep 1s; }")
    assert _find_unconditional_motion_rules(
        "@media (prefers-reduced-motion: no-preference) { .x { animation: sweep 1s; } }"
    )
    assert _find_unconditional_motion_rules(
        '[data-motion="on"] .x { transition: translate .2s; }'
    )
    assert _find_unconditional_motion_rules(
        '@media (prefers-reduced-motion: no-preference) { [data-motion="on"] .a, .b { transition: scale .2s; } }'
    )


def _find_infinite_animation_violations(css_text: str) -> tuple[list[str], int]:
    """Kiểm tra `infinite` chỉ xuất hiện trên .run-pill.is-running hoặc .draft-caret trong no-preference kèm [data-motion="on"]."""
    violations: list[str] = []
    valid_count = 0
    for at_rules, selector, decls in _iter_css_rule_contexts(css_text):
        has_infinite = any(
            re.search(r"\binfinite\b", val, re.IGNORECASE)
            for val in decls.values()
        )
        if not has_infinite:
            continue

        in_no_pref_media = any(
            "prefers-reduced-motion:no-preference" in re.sub(r"\s+", "", ar).lower()
            for ar in at_rules
        )
        if not in_no_pref_media:
            violations.append(f"Chuyển động infinite ngoài @media no-preference: {selector}")
            continue

        for branch in _split_css_top_level(selector, ","):
            compact = re.sub(r"\s+", "", branch)
            has_motion = '[data-motion="on"]' in compact or "[data-motion='on']" in compact
            has_allowed = (
                ".run-pill.is-running" in compact or ".draft-caret" in compact
            )
            if not has_motion or not has_allowed:
                violations.append(
                    f"Chuyển động infinite không đúng bộ chọn cho phép: {branch}"
                )
            else:
                valid_count += 1
    return violations, valid_count


def test_v5_no_infinite_animation_in_css() -> None:
    app_clean = _strip_css_comments(_APP_CSS.read_text(encoding="utf-8"))
    app_violations, app_valid = _find_infinite_animation_violations(app_clean)
    assert not app_violations and app_valid == 0, (
        f"app.css không được chứa infinite: {app_violations}"
    )
    assert not re.search(r"\binfinite\b", app_clean, re.IGNORECASE), (
        "app.css không được chứa infinite"
    )

    decor_clean = _strip_css_comments(_DECOR_CSS.read_text(encoding="utf-8"))
    decor_violations, decor_valid = _find_infinite_animation_violations(decor_clean)
    assert not decor_violations, (
        f"decor.css có chuyển động infinite sai quy tắc: {decor_violations}"
    )
    assert decor_valid == 3, (
        f"decor.css phải có đúng 3 luật infinite (.run-pill.is-running và .draft-caret), hiện có {decor_valid}"
    )
    assert len(re.findall(r"\binfinite\b", decor_clean, re.IGNORECASE)) == 3, (
        "decor.css phải có đúng 3 từ khóa infinite"
    )

    # Các ca âm tính bắt buộc bị báo
    assert _find_infinite_animation_violations(".x{animation:spin 1s infinite}")[0]
    assert _find_infinite_animation_violations(
        '[data-motion="on"] .run-pill.is-running{animation:spin 6s linear infinite}'
    )[0]
    assert _find_infinite_animation_violations(
        "@media (prefers-reduced-motion: no-preference) { .run-pill.is-running { animation: spin 6s linear infinite; } }"
    )[0]
    assert _find_infinite_animation_violations(
        '[data-motion="on"] .draft-caret{animation:pulse 1.1s ease-in-out infinite}'
    )[0]
    assert _find_infinite_animation_violations(
        "@media (prefers-reduced-motion: no-preference) { .draft-caret { animation: pulse 1.1s ease-in-out infinite; } }"
    )[0]


def test_v5_decor_css_has_exact_keyframes() -> None:
    clean_decor = _strip_css_comments(_DECOR_CSS.read_text(encoding="utf-8"))
    assert re.search(r"@property\s+--spin\b", clean_decor) is not None, (
        "decor.css thiếu khai báo @property --spin"
    )
    found = set(re.findall(r"@keyframes\s+([A-Za-z0-9_-]+)", clean_decor))
    expected = {
        "spin",
        "ink-out",
        "bloom",
        "pulse",
    }
    assert expected.issubset(found), f"decor.css thiếu keyframes: {sorted(expected - found)}"


def _extract_js_function_body(js_text: str, fn_name: str) -> str:
    """Cắt thân hàm JS theo cặp ngoặc nhọn khớp nhau, bỏ qua chuỗi và chú thích."""
    match = re.search(
        rf"(?:async\s+)?function\s+{re.escape(fn_name)}\s*\([^)]*\)\s*\{{",
        js_text,
    )
    assert match is not None, f"Không tìm thấy hàm {fn_name}"

    start_idx = match.end()
    depth = 1
    idx = start_idx
    length = len(js_text)
    quote_char: str | None = None
    in_line_comment = False
    in_block_comment = False
    escaped = False

    while idx < length:
        ch = js_text[idx]
        nxt = js_text[idx + 1] if idx + 1 < length else ""

        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
            idx += 1
            continue

        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                idx += 2
                continue
            idx += 1
            continue

        if quote_char is not None:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote_char:
                quote_char = None
            idx += 1
            continue

        if ch == "/" and nxt == "/":
            in_line_comment = True
            idx += 2
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            idx += 2
            continue
        if ch in ('"', "'", "`"):
            quote_char = ch
            idx += 1
            continue

        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return js_text[start_idx:idx]
        idx += 1

    raise AssertionError(f"Hàm {fn_name} không có dấu '}}' đóng khớp")


def test_v5_app_js_guards_view_transition_and_reduced_motion() -> None:
    app_js_text = _APP_JS.read_text(encoding="utf-8")
    route_body = _extract_js_function_body(app_js_text, "handleRouteChange")
    # Đổi màn chạy trên tranh (8c.2), không chụp ảnh trang nên màn mới bấm được ngay
    assert "startViewTransition" not in route_body

    assert "prefers-reduced-motion" in app_js_text, (
        "app.js phải kiểm tra prefers-reduced-motion"
    )

    for required_token in (
        "theme-switching",
        "--vx",
        "--vy",
        'setAttribute("tabindex", "-1")',
        "preventScroll: true",
        ".ready",
        ".finished",
    ):
        assert required_token in app_js_text, f"app.js thiếu '{required_token}'"


def test_shelf_js_places_mountains_without_random() -> None:
    """Bụi vàng của bìa sách đã bỏ (GĐ8c 8c.3); hòn núi của mỗi cuốn phải giống hệt nhau ở mọi lần mở."""
    shelf_text = _SHELF_JS.read_text(encoding="utf-8")
    assert "Math.random" not in shelf_text, "shelf.js không được dùng Math.random"
    assert "shelf-dust" not in shelf_text, "shelf.js không còn bụi vàng của bìa sách"
    assert "LandscapeMountain.mountainOf(" in shelf_text


def _extract_top_level_css_headers(css_text: str) -> list[str]:
    """Lấy danh sách header các khối ở tầng ngoài cùng của CSS (bỏ chú thích)."""
    clean = _strip_css_comments(css_text)
    headers: list[str] = []
    buf: list[str] = []
    depth = 0
    quote_char: str | None = None
    escaped = False

    for ch in clean:
        if escaped:
            if depth == 0:
                buf.append(ch)
            escaped = False
            continue
        if quote_char is not None:
            if depth == 0:
                buf.append(ch)
            if ch == "\\":
                escaped = True
            elif ch == quote_char:
                quote_char = None
            continue
        if ch in ('"', "'"):
            quote_char = ch
            if depth == 0:
                buf.append(ch)
            continue

        if ch == "{":
            if depth == 0:
                headers.append("".join(buf).strip())
                buf.clear()
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        elif depth == 0:
            buf.append(ch)

    return headers


def _validate_forced_colors_css(css_text: str) -> list[str]:
    """Kiểm tra khối @media (forced-colors: active) phải ở cuối file và đủ bộ chọn chính xác."""
    errors: list[str] = []
    contexts = _iter_css_rule_contexts(css_text)
    is_fc = lambda at_rules: any(
        "forced-colors:active" in re.sub(r"\s+", "", ar).lower() for ar in at_rules
    )
    fc_indices = [idx for idx, (at_rules, _sel, _decls) in enumerate(contexts) if is_fc(at_rules)]
    if not fc_indices:
        errors.append("Thiếu khối @media (forced-colors: active)")
        return errors

    top_headers = _extract_top_level_css_headers(css_text)
    if not top_headers or "forced-colors:active" not in re.sub(r"\s+", "", top_headers[-1]).lower():
        errors.append("Khối @media (forced-colors: active) phải là khối cuối cùng của file")
    elif fc_indices != list(range(fc_indices[0], len(contexts))):
        errors.append("Còn luật CSS nằm sau khối @media (forced-colors: active)")

    forced_rules = [(contexts[idx][1], contexts[idx][2]) for idx in fc_indices]
    exact_selectors: set[str] = set()
    for selector, _decls in forced_rules:
        for branch in _split_css_top_level(selector, ","):
            compact = re.sub(r"\s+", "", branch)
            if compact:
                exact_selectors.add(compact)

    required_selectors = (
        ".settings-card",
        ".modal-panel",
        ".history-drawer",
        ".drawer",
        ".run-pill",
        "mark.flagged",
        "mark.hit",
        '.nav-item[aria-current="page"]',
        '.kt-ch[aria-current="true"]',
        ".save-mark",
        ".seal",
        ".btn-primary",
    )
    for required_sel in required_selectors:
        if required_sel not in exact_selectors:
            errors.append(f"@media (forced-colors: active) thiếu đúng bộ chọn {required_sel}")

    all_values_text = " ".join(
        val for _sel, decls in forced_rules for val in decls.values()
    )
    if "CanvasText" not in all_values_text:
        errors.append("Khối forced-colors thiếu CanvasText")
    if "Highlight" not in all_values_text:
        errors.append("Khối forced-colors thiếu Highlight")
    return errors


def test_v5_app_css_has_forced_colors_active_block_last() -> None:
    decor_text = _DECOR_CSS.read_text(encoding="utf-8")
    assert "forced-colors" not in decor_text.lower(), (
        "decor.css không được còn @media (forced-colors: active)"
    )

    app_css_text = _APP_CSS.read_text(encoding="utf-8")
    errors = _validate_forced_colors_css(app_css_text)
    assert not errors, "\n".join(errors)

    # Ca âm tính: khối giả thiếu .run-pill phải bị báo lỗi
    fake_css = """
    .run-pill { border: 0; }
    @media (forced-colors: active) {
      .run-pill-note,
      .settings-card,
      .modal-panel,
      .history-drawer { border: 1px solid CanvasText; }
      .nav-item[aria-current="page"],
      .kt-ch[aria-current="true"] { outline: 2px solid Highlight; }
      .save-mark, .seal, .btn-primary { border: 1px solid CanvasText; }
    }
    """
    fake_errors = _validate_forced_colors_css(fake_css)
    assert any(err.endswith(" .run-pill") for err in fake_errors), (
        f"Ca âm tính .run-pill-note không báo thiếu .run-pill: {fake_errors}"
    )


def _count_render_matched_route_calls(app_js_text: str) -> int:
    """Đếm số lời gọi _renderMatchedRoute( trong app.js, bỏ dòng khai báo hàm."""
    total = len(re.findall(r"\b_renderMatchedRoute\s*\(", app_js_text))
    defs = len(re.findall(r"\bfunction\s+_renderMatchedRoute\s*\(", app_js_text))
    return total - defs


def test_app_js_single_route_render_and_finally_cleanup() -> None:
    app_js_text = _APP_JS.read_text(encoding="utf-8")
    call_count = _count_render_matched_route_calls(app_js_text)
    assert call_count == 1, (
        f"app.js phải có đúng 1 lời gọi _renderMatchedRoute(, hiện có {call_count}"
    )

    route_body = _extract_js_function_body(app_js_text, "handleRouteChange")
    assert re.search(r"\btry\s*\{", route_body) is not None, (
        "Thân handleRouteChange thiếu khối try"
    )
    finally_bodies = re.findall(r"\bfinally\s*\{([^}]*)\}", route_body, flags=re.S)
    assert finally_bodies, (
        "Thân handleRouteChange thiếu khối finally gỡ trạng thái đang dựng"
    )
    assert any("_isRenderingRoute = false" in body for body in finally_bodies), (
        "Khối finally trong handleRouteChange phải đặt lại _isRenderingRoute = false"
    )

    # Ca âm tính
    assert _count_render_matched_route_calls(
        "async function _renderMatchedRoute(r, h) {}\n_renderMatchedRoute(a, b);\n_renderMatchedRoute(c, d);"
    ) == 2


def _check_available_preset_switches_match(js_text: str) -> list[str]:
    """Kiểm các công tắc màn Bộ quy tắc vẽ ra (buildSwitchRow) khớp AVAILABLE_SWITCHES ở máy chủ."""
    from app.preset.preset import AVAILABLE_SWITCHES

    items = re.findall(r'buildSwitchRow\("(\w+)"', js_text)
    expected = sorted(AVAILABLE_SWITCHES)
    if sorted(items) != expected:
        return [
            f"Công tắc trên màn lệch máy chủ: {sorted(items)} != {expected}"
        ]
    return []


def _check_preset_role_labels(
    js_text: str,
    const_name: str = "_PRESET_ROLE_LABELS",
) -> list[str]:
    """Kiểm tra bảng nhãn vai khớp VALID_WRITING_STEP_ROLES và đúng chữ tiếng Việt."""
    from app.preset.preset import VALID_WRITING_STEP_ROLES

    match = re.search(
        rf"const\s+{re.escape(const_name)}\s*=\s*\{{(.*?)\}}\s*;",
        js_text,
        flags=re.S,
    )
    if match is None:
        return [f"Thiếu hằng {const_name}"]

    pairs = re.findall(r'([A-Za-z_][A-Za-z0-9_]*)\s*:\s*"([^"]+)"', match.group(1))
    actual = dict(pairs)
    expected = {
        "outline": "Lập dàn ý",
        "brief": "Chuẩn bị cảnh",
        "draft": "Viết chương",
        "hint_select": "Gợi ý",
        "refine": "Sửa văn",
        "summarize": "Biên niên",
        "update_state": "Cập nhật sổ truyện",
        "consolidate": "Gộp hồi",
        "plan_unit": "Chia chặng",
        "quick_chat": "Hỏi nhanh",
        "card_suggest": "Thiết kế nhân vật",
        "story_questions": "Hỏi ý tác giả",
        "story_directions": "Đưa hướng truyện",
        "setting_suggest": "Gợi ý bối cảnh",
    }
    errors: list[str] = []
    if set(actual.keys()) != VALID_WRITING_STEP_ROLES:
        missing = sorted(VALID_WRITING_STEP_ROLES - set(actual.keys()))
        extra = sorted(set(actual.keys()) - VALID_WRITING_STEP_ROLES)
        errors.append(
            f"{const_name} lệch tập vai (thiếu={missing}, thừa={extra})"
        )
    if actual != expected:
        errors.append(f"{const_name} sai nhãn: {actual} != {expected}")
    return errors


def _find_disallowed_preset_css_classes(css_text: str) -> list[str]:
    """Tìm mọi lớp .preset-... trong CSS không thuộc 4 lớp được phép ở mục 4b."""
    allowed = {
        "preset-scope-row",
        "preset-field-head",
        "preset-advanced",
        "preset-role-row",
    }
    clean = _strip_css_comments(css_text)
    found = set(re.findall(r"\.(preset-[A-Za-z0-9_-]+)", clean))
    return sorted(found - allowed)


def test_presets_js_safety_primary_and_constants() -> None:
    presets_text = _PRESETS_JS.read_text(encoding="utf-8")

    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML"):
        assert forbidden not in presets_text, f"presets.js không được dùng {forbidden}"

    colors = _find_js_literal_colors(presets_text)
    assert not colors, f"presets.js không được có mã màu viết thẳng: {colors}"

    assert ".style." not in presets_text, "presets.js không được dùng .style."

    primary_count = len(re.findall(r"btn-primary", presets_text))
    assert (
        presets_text.count('"btn btn-primary"') == 1 and primary_count == 1
    ), f'presets.js phải có đúng 1 lần "btn btn-primary", hiện có {primary_count}'

    switch_errors = _check_available_preset_switches_match(presets_text)
    assert not switch_errors, "\n".join(switch_errors)
    # Ca âm tính công tắc
    assert _check_available_preset_switches_match(
        'buildSwitchRow("lexicon_idiom_enabled", "tl-idiom", "Thành ngữ", "tl_idiom"),'
    ), "Hàm kiểm công tắc không báo lệch khi có phần tử thừa"

    role_errors = _check_preset_role_labels(presets_text)
    assert not role_errors, "\n".join(role_errors)
    # Ca âm tính thiếu vai quick_chat
    assert _check_preset_role_labels(
        'const _PRESET_ROLE_LABELS = { outline: "Dàn ý", draft: "Nội dung" };'
    ), "Hàm kiểm vai không báo thiếu khi thiếu quick_chat"

    active_roles = re.findall(r'\{ key: "(\w+)", desc: "[^\n]*", fallback: true \}', presets_text)
    assert active_roles == [
        "outline",
        "brief",
        "draft",
        "refine",
        "summarize",
        "update_state",
    ], (
        f"Vai dùng được model dự phòng phải là sáu bước của lượt viết, hiện là {active_roles}"
    )

    unbound = _find_unbound_label_vars(presets_text)
    assert not unbound, f"Các <label> trong presets.js chưa gắn for: {unbound}"


def test_presets_routing_script_order_and_css_classes() -> None:
    app_js_text = _APP_JS.read_text(encoding="utf-8")
    route_fn_body = _extract_js_function_body(app_js_text, "_renderMatchedRoute")
    assert "renderPresetsScreen(" in route_fn_body, (
        "_renderMatchedRoute trong app.js phải gọi renderPresetsScreen("
    )

    html_text = _INDEX_HTML.read_text(encoding="utf-8")
    presets_pos = html_text.find("js/presets.js")
    app_pos = html_text.find("js/app.js")
    assert presets_pos != -1 and app_pos != -1 and presets_pos < app_pos, (
        "index.html phải nạp js/presets.js trước js/app.js"
    )

    app_css_text = _APP_CSS.read_text(encoding="utf-8")
    bad_classes = _find_disallowed_preset_css_classes(app_css_text)
    assert not bad_classes, (
        f"app.css có lớp .preset-* ngoài danh sách mục 4b: {bad_classes}"
    )
    # Ca âm tính lớp CSS .preset-foo
    assert _find_disallowed_preset_css_classes(".preset-foo { color: red; }") == [
        "preset-foo"
    ]


def _find_pending_route_same_hash_break(route_body: str) -> list[str]:
    """Kiểm tra thân handleRouteChange không bỏ qua đường dẫn đang chờ khi trùng _currentHash."""
    issues: list[str] = []
    if "normalizedNext" in route_body:
        issues.append(
            "Thân handleRouteChange vẫn còn biến normalizedNext để bỏ qua trùng hash"
        )
    for pattern in (
        r"\bif\s*\([^)]*===\s*_currentHash\b[^)]*\)\s*\{[^}]*\bbreak\b",
        r"\bif\s*\([^)]*\b_currentHash\s*===[^)]*\)\s*\{[^}]*\bbreak\b",
    ):
        if re.search(pattern, route_body, flags=re.S):
            issues.append(
                "Thân handleRouteChange còn nhánh break khi đường dẫn đang chờ trùng _currentHash"
            )
            break
    return issues


def test_app_js_rerenders_pending_route_even_when_same_as_current_hash() -> None:
    app_js_text = _APP_JS.read_text(encoding="utf-8")
    route_body = _extract_js_function_body(app_js_text, "handleRouteChange")
    issues = _find_pending_route_same_hash_break(route_body)
    assert not issues, "\n".join(issues)

    # Ca âm tính trên văn bản giả có nhánh break khi trùng _currentHash
    assert _find_pending_route_same_hash_break(
        "if (normalizedNext === _currentHash) { break; }"
    )
    assert _find_pending_route_same_hash_break(
        "if (nextRaw === _currentHash) { break; }"
    )
    assert _find_pending_route_same_hash_break(
        "if (_currentHash === nextRaw) { break; }"
    )


def _check_writing_run_steps(js_text: str) -> list[str]:
    """Kiểm tra _WRITING_RUN_STEPS khớp tập trạng thái máy chủ và đúng bảng chữ 5.1."""
    from app.pipeline.writing_run import VALID_WRITING_RUN_STATUSES

    match = re.search(
        r"const\s+_WRITING_RUN_STEPS\s*=\s*\[(.*?)\]\s*;",
        js_text,
        flags=re.S,
    )
    if match is None:
        return ["Thiếu hằng _WRITING_RUN_STEPS trong writing_runs.js"]

    entries: list[tuple[str, str, str]] = []
    for obj_match in re.finditer(r"\{([^{}]+)\}", match.group(1)):
        body = obj_match.group(1)
        status_m = re.search(r'status\s*:\s*"([^"]+)"', body)
        label_m = re.search(r'label\s*:\s*"([^"]+)"', body)
        running_m = re.search(r'runningLabel\s*:\s*"([^"]+)"', body)
        if not (status_m and label_m and running_m):
            return [f"Mục _WRITING_RUN_STEPS thiếu trường: {body.strip()}"]
        entries.append((status_m.group(1), label_m.group(1), running_m.group(1)))

    expected_order = [
        "outlining",
        "awaiting_outline_approval",
        "briefing",
        "drafting",
        "refining",
        "summarizing",
        "updating_state",
    ]
    expected_entries = [
        ("outlining", "Lập dàn ý", "Đang lập dàn ý"),
        ("awaiting_outline_approval", "Bạn duyệt dàn ý", "Chờ bạn duyệt dàn ý"),
        ("briefing", "Chuẩn bị cảnh", "Đang chuẩn bị cảnh"),
        ("drafting", "Viết chương", "Đang viết chương"),
        ("refining", "Sửa văn", "Đang sửa văn"),
        ("summarizing", "Biên niên", "Đang ghi biên niên"),
        ("updating_state", "Cập nhật sổ truyện", "Đang cập nhật sổ truyện"),
    ]
    errors: list[str] = []
    actual_statuses = [item[0] for item in entries]
    expected_status_set = VALID_WRITING_RUN_STATUSES - {"done", "error"}
    if set(actual_statuses) != expected_status_set:
        errors.append(
            f"_WRITING_RUN_STEPS lệch tập trạng thái: {set(actual_statuses)} != {expected_status_set}"
        )
    if actual_statuses != expected_order:
        errors.append(
            f"_WRITING_RUN_STEPS sai thứ tự: {actual_statuses} != {expected_order}"
        )
    if entries != expected_entries:
        errors.append(
            f"_WRITING_RUN_STEPS sai nhãn bảng 5.1: {entries} != {expected_entries}"
        )
    return errors


def _find_disallowed_run_style_uses(js_text: str) -> list[str]:
    """Chỉ cho phép .style.setProperty("--run-progress", ...) trong hai file JS mới."""
    disallowed: list[str] = []
    for line_no, line in enumerate(js_text.splitlines(), start=1):
        for match in re.finditer(r"\.style\.", line):
            tail = line[match.start() :]
            if not tail.startswith('.style.setProperty("--run-progress"'):
                disallowed.append(f"dòng {line_no}: {line.strip()}")
    return disallowed


def test_writing_runs_and_steps_constants_and_safety() -> None:
    runs_text = _WRITING_RUNS_JS.read_text(encoding="utf-8")
    steps_text = _WRITING_STEPS_JS.read_text(encoding="utf-8")
    presets_text = _PRESETS_JS.read_text(encoding="utf-8")

    step_errors = _check_writing_run_steps(runs_text)
    assert not step_errors, "\n".join(step_errors)
    # Ca âm tính thiếu summarizing
    assert _check_writing_run_steps(
        'const _WRITING_RUN_STEPS = [{ status: "outlining", label: "Lập dàn ý", runningLabel: "Đang lập dàn ý" }];'
    ), "Hàm kiểm _WRITING_RUN_STEPS không báo lỗi khi thiếu summarizing"

    from app.preset.preset import VALID_WRITING_STEP_ROLES

    expected_call_role_labels = {
        "outline": "Lập dàn ý",
        "brief": "Chuẩn bị cảnh",
        "draft": "Viết chương",
        "hint_select": "Gợi ý",
        "refine": "Sửa văn",
        "summarize": "Biên niên",
        "update_state": "Cập nhật sổ truyện",
        "consolidate": "Gộp hồi",
        "plan_unit": "Chia chặng",
        "quick_chat": "Hỏi nhanh",
        "card_suggest": "Thiết kế nhân vật",
        "story_questions": "Hỏi ý tác giả",
        "story_directions": "Đưa hướng truyện",
        "setting_suggest": "Gợi ý bối cảnh",
        "one_pass": "Viết một lần",
    }
    assert not _check_preset_role_labels(presets_text, "_PRESET_ROLE_LABELS")
    labels = re.search(r"const _AI_CALL_ROLE_LABELS = Object\.freeze\(\{(.*?)\}\);", steps_text, flags=re.S)
    assert labels is not None, "writing_steps.js thiếu _AI_CALL_ROLE_LABELS"
    assert dict(re.findall(r'(\w+): "([^"]+)"', labels.group(1))) == expected_call_role_labels
    assert VALID_WRITING_STEP_ROLES <= set(expected_call_role_labels)

    for filename, js_text in (
        ("writing_runs.js", runs_text),
        ("writing_steps.js", steps_text),
    ):
        for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML"):
            assert forbidden not in js_text, f"{filename} không được dùng {forbidden}"
        colors = _find_js_literal_colors(js_text)
        assert not colors, f"{filename} không được có mã màu viết thẳng: {colors}"
        disallowed_styles = _find_disallowed_run_style_uses(js_text)
        assert not disallowed_styles, (
            f"{filename} dùng .style. ngoài --run-progress:\n"
            + "\n".join(disallowed_styles)
        )
        # Khung Lỗi chưa xử lý của Lần gọi AI có một nút chính, thay nút ở dòng Việc tiếp theo (8c.7)
        assert js_text.count('"btn btn-primary"') == (filename == "writing_steps.js"), (
            f'{filename} dùng thừa "btn btn-primary"'
        )
        unbound = _find_unbound_label_vars(js_text)
        assert not unbound, f"Các <label> trong {filename} chưa gắn for: {unbound}"


def _check_editor_run_box_order(editor_fn_body: str) -> list[str]:
    """Kiểm tra trong renderEditorScreen, renderWritingRunBox( được gọi sau container.appendChild(shell)."""
    append_pos = editor_fn_body.find("container.appendChild(shell)")
    call_pos = editor_fn_body.find("renderWritingRunBox(")
    if append_pos == -1:
        return ["Thân renderEditorScreen thiếu container.appendChild(shell)"]
    if call_pos == -1:
        return ["Thân renderEditorScreen thiếu lời gọi renderWritingRunBox("]
    if call_pos <= append_pos:
        return [
            "renderWritingRunBox( phải được gọi sau container.appendChild(shell) để ô đã gắn vào trang"
        ]
    return []


def test_writing_runs_and_steps_wiring_and_polling() -> None:
    runs_text = _WRITING_RUNS_JS.read_text(encoding="utf-8")
    for required in ("isConnected", "setTimeout", "clearTimeout", "3000", "1000"):
        assert required in runs_text, f"writing_runs.js thiếu '{required}'"

    editor_text = _EDITOR_JS.read_text(encoding="utf-8")
    cleanup_body = _extract_js_function_body(editor_text, "_cleanupEditorListeners")
    assert "stopWritingRunPolling" in cleanup_body, (
        "editor.js thiếu stopWritingRunPolling trong thân _cleanupEditorListeners"
    )
    editor_screen_body = _extract_js_function_body(editor_text, "renderEditorScreen")
    order_errors = _check_editor_run_box_order(editor_screen_body)
    assert not order_errors, "\n".join(order_errors)
    # Ca âm tính: gọi renderWritingRunBox( trước container.appendChild(shell)
    assert _check_editor_run_box_order(
        "renderWritingRunBox(runBox, chapterId);\ncontainer.appendChild(shell);"
    ), "Hàm kiểm không báo lỗi khi gọi renderWritingRunBox( trước container.appendChild(shell)"

    tools_text = _TOOLS_JS.read_text(encoding="utf-8")
    # 8b.9a (5.7.3): thay phần Nhật ký gọi AI cũ bằng bảng Lần gọi AI của mọi sách
    assert "_TOOLS_COMING_SOON" not in tools_text and "Lần gọi AI của mọi sách" in tools_text, (
        "tools.js phải bỏ _TOOLS_COMING_SOON và có mục Lần gọi AI của mọi sách"
    )
    assert "/api/token_usage?days=30" in tools_text, (
        "tools.js phải gọi GET /api/token_usage?days=30"
    )

    html_text = _INDEX_HTML.read_text(encoding="utf-8")
    runs_pos = html_text.find("js/writing_runs.js")
    editor_pos = html_text.find("js/editor.js")
    steps_pos = html_text.find("js/writing_steps.js")
    tools_pos = html_text.find("js/tools.js")
    assert runs_pos != -1 and editor_pos != -1 and runs_pos < editor_pos, (
        "index.html phải nạp js/writing_runs.js trước js/editor.js"
    )
    assert steps_pos != -1 and tools_pos != -1 and steps_pos < tools_pos, (
        "index.html phải nạp js/writing_steps.js trước js/tools.js"
    )


def _check_editor_outline_review_order(editor_fn_body: str) -> list[str]:
    """Kiểm tra trong renderEditorScreen, renderOutlineReview( được gọi sau container.appendChild(shell) và sau renderWritingRunBox(."""
    append_pos = editor_fn_body.find("container.appendChild(shell)")
    run_pos = editor_fn_body.find("renderWritingRunBox(")
    outline_pos = editor_fn_body.find("renderOutlineReview(")
    if append_pos == -1:
        return ["Thân renderEditorScreen thiếu container.appendChild(shell)"]
    if run_pos == -1:
        return ["Thân renderEditorScreen thiếu lời gọi renderWritingRunBox("]
    if outline_pos == -1:
        return ["Thân renderEditorScreen thiếu lời gọi renderOutlineReview("]
    if outline_pos <= append_pos:
        return ["renderOutlineReview( phải được gọi sau container.appendChild(shell)"]
    if outline_pos <= run_pos:
        return ["renderOutlineReview( phải được gọi sau renderWritingRunBox("]
    return []


def test_outline_review_safety_strings_css_and_wiring() -> None:
    outline_text = _OUTLINE_REVIEW_JS.read_text(encoding="utf-8")
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", ".style."):
        assert forbidden not in outline_text, f"outline_review.js không được dùng {forbidden}"

    colors = _find_js_literal_colors(outline_text)
    assert not colors, f"outline_review.js không được có mã màu viết thẳng: {colors}"

    unbound = _find_unbound_label_vars(outline_text)
    assert not unbound, f"Các <label> trong outline_review.js chưa gắn for: {unbound}"

    required_strings = (
        "Lập dàn ý",
        "Duyệt và viết",
        "Dàn ý chờ duyệt",
        "Định hướng cho chương",
        "ol_lvl_block",
        "Người mới",
        "Cách nhận",
        "Lượt viết đang chạy. Theo dõi ở ô phía trên.",
        "Dàn ý còn chỗ chưa sửa. Vẫn duyệt và viết?",
    )
    for text in required_strings:
        assert text in outline_text, f"outline_review.js thiếu chuỗi bắt buộc: {text!r}"

    editor_text = _EDITOR_JS.read_text(encoding="utf-8")
    editor_screen_body = _extract_js_function_body(editor_text, "renderEditorScreen")
    order_errors = _check_editor_outline_review_order(editor_screen_body)
    assert not order_errors, "\n".join(order_errors)

    # Ca âm tính trên văn bản giả
    assert _check_editor_outline_review_order(
        "renderOutlineReview(outlineBox, chapterId, runBox);\ncontainer.appendChild(shell);\nrenderWritingRunBox(runBox, chapterId);"
    ), "Hàm kiểm không báo lỗi khi renderOutlineReview đặt trước container.appendChild(shell)"
    assert _check_editor_outline_review_order(
        "container.appendChild(shell);\nrenderOutlineReview(outlineBox, chapterId, runBox);\nrenderWritingRunBox(runBox, chapterId);"
    ), "Hàm kiểm không báo lỗi khi renderOutlineReview đặt trước renderWritingRunBox"

    assert "_EDITOR_AI_CARDS" not in editor_text, (
        "editor.js phải bỏ _EDITOR_AI_CARDS (các thẻ 'Sắp có') theo GĐ8b-NV03"
    )
    assert "Sắp có" not in editor_text, (
        "editor.js không được còn chữ 'Sắp có' theo GĐ8b-NV03"
    )

    html_text = _INDEX_HTML.read_text(encoding="utf-8")
    runs_pos = html_text.find("js/writing_runs.js")
    outline_pos = html_text.find("js/outline_review.js")
    editor_pos = html_text.find("js/editor.js")
    assert runs_pos != -1 and outline_pos != -1 and editor_pos != -1
    assert runs_pos < outline_pos < editor_pos

    app_css = _APP_CSS.read_text(encoding="utf-8")
    css_blocks = dict(_parse_css_blocks(app_css))
    for selector in (".outline-review",):
        assert selector in css_blocks, f"app.css thiếu lớp {selector}"
        props = css_blocks[selector]
        assert not re.search(
            r"#[0-9a-fA-F]{3,8}\b|rgba?\(",
            " ".join(props.values()),
        ), f"{selector} chứa mã màu viết thẳng"
        assert all("var(" in v for k, v in props.items() if k in ("gap", "padding", "border", "border-radius", "background", "background-color")), (
            f"{selector} phải dùng biến CSS cho các thuộc tính kích thước/màu"
        )


def test_draft_stream_and_author_only_ui_safety() -> None:
    """Kiểm tĩnh P7/P8.9: stream bản thảo, ô Bí mật của tác giả, không innerHTML/.style./mã màu cứng."""
    editor_text = _EDITOR_JS.read_text(encoding="utf-8")
    outline_text = _OUTLINE_REVIEW_JS.read_text(encoding="utf-8")
    world_text = (_WEB_JS_DIR / "world.js").read_text(encoding="utf-8")
    lore_text = (_WEB_JS_DIR / "lore_entries.js").read_text(encoding="utf-8")

    for name, src in (
        ("editor.js", editor_text),
        ("outline_review.js", outline_text),
        ("world.js", world_text),
    ):
        for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", ".style."):
            assert forbidden not in src, f"{name} không được dùng {forbidden}"
        colors = _find_js_literal_colors(src)
        assert not colors, f"{name} không được chứa mã màu viết thẳng: {colors}"
        unbound = _find_unbound_label_vars(src)
        assert not unbound, f"{name} có <label> chưa gắn for: {unbound}"

    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML"):
        assert forbidden not in lore_text, f"lore_entries.js không được dùng {forbidden}"
    assert len(re.findall(r"\.style\.", lore_text)) <= 1, (
        "lore_entries.js không được thêm .style. mới"
    )
    assert not _find_unbound_label_vars(lore_text), "lore_entries.js có <label> chưa gắn for"

    for fn_name in ("isEditorDirty", "showDraftStream"):
        assert f"function {fn_name}(" in editor_text, f"editor.js thiếu hàm {fn_name}"

    assert (
        "Bản AI viết sẽ thành phiên bản mới; chữ chưa lưu sẽ mất."
        in outline_text
    )
    assert not re.search(r"\b(?:showDraftStream|openWritingLive)\s*\(", outline_text), (
        "Khối dàn ý không được tự mở cảnh AI viết khi duyệt hoặc vào trang"
    )
    assert len(re.findall(r"showDraftStream\([^,]+,\s*\{\s*userTriggered: true", editor_text)) == 2

    assert "cn_secret_switch" in world_text, "world.js thiếu khóa cn_secret_switch"
    assert '"Bí mật"' in world_text, "world.js thiếu nhãn badge 'Bí mật'"
    assert "Bí mật của tác giả" in lore_text, "lore_entries.js thiếu nhãn 'Bí mật của tác giả'"
    assert '"lr_filter_secret"' in lore_text, "lore_entries.js thiếu khóa lr_filter_secret"

    app_css = _APP_CSS.read_text(encoding="utf-8")
    css_blocks = dict(_parse_css_blocks(app_css))
    for selector in (".draft-caret",):
        assert selector in css_blocks, f"app.css thiếu lớp {selector}"
        props = css_blocks[selector]
        assert not re.search(
            r"#[0-9a-fA-F]{3,8}\b|rgba?\(",
            " ".join(props.values()),
        ), f"{selector} chứa mã màu viết thẳng"
    assert "var(--seal)" in css_blocks[".draft-caret"].get("background", "")


def test_outline_review_address_term_warnings_and_editor_roles() -> None:
    """P5e & P2: outline_review.js báo cặp chưa có xưng hô bằng lvl-observe, không chạm nút duyệt; editor.js đủ 5 vai."""
    outline_text = _OUTLINE_REVIEW_JS.read_text(encoding="utf-8")
    assert "/address_terms" in outline_text
    assert "chưa có xưng hô — điền ở mục Xưng hô" in outline_text
    assert "–" in outline_text
    assert "ol_issue_address" in outline_text
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", ".style."):
        assert forbidden not in outline_text

    approve_btn_match = re.search(
        r'approveBtn\.textContent\s*=\s*"Duyệt và viết"[\s\S]{0,600}',
        outline_text,
    )
    assert approve_btn_match is not None
    assert "address_terms" not in approve_btn_match.group(0)

    editor_text = _EDITOR_JS.read_text(encoding="utf-8")
    for role_val, role_label in (
        ("outline", "Bước dàn ý"),
        ("brief", "Bước chuẩn bị"),
        ("draft", "Bước viết"),
        ("summarize", "Bước biên niên"),
        ("update_state", "Bước cập nhật sổ"),
    ):
        assert role_val in editor_text
        assert role_label in editor_text

    positions = [
        editor_text.index(label)
        for label in (
            "Bước dàn ý",
            "Bước chuẩn bị",
            "Bước viết",
            "Bước biên niên",
            "Bước cập nhật sổ",
        )
    ]
    assert positions == sorted(positions)






