"""Kiểm tra mọi tên công khai trong mã nguồn đều có trong NAMING.md."""

import ast
import os
from pathlib import Path
import re
import tomllib

import pytest

from tests.test_naming import _extract_sql_names, _extract_toml_keys


def _load_banned_set(banned_path: Path | None = None) -> set[str]:
    """Đọc toàn bộ tên trong naming_banned.txt (chữ thường)."""
    if banned_path is None:
        banned_path = Path(__file__).resolve().parent / "naming_banned.txt"
    banned: set[str] = set()
    with open(banned_path, "r", encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            banned.add(s.lower())
    return banned


def _load_known_names(
    naming_path: Path | None = None,
    banned_path: Path | None = None,
) -> set[str]:
    """Trích xuất tập tên đã biết từ NAMING.md (trước mục ## 5.)."""
    root_dir = Path(__file__).resolve().parent.parent
    if naming_path is None:
        naming_path = root_dir / "NAMING.md"
    if banned_path is None:
        banned_path = root_dir / "tests" / "naming_banned.txt"

    raw_text = naming_path.read_text(encoding="utf-8")
    before_sec5 = re.split(r"^##\s+5\.", raw_text, maxsplit=1, flags=re.MULTILINE)[0]

    in_table = False
    skip_cols: set[int] = set()
    kept_parts: list[str] = []

    for line in before_sec5.splitlines():
        s = line.strip()
        if s.startswith("|") and s.endswith("|"):
            cells = [c.strip() for c in re.split(r"(?<!\\)\|", s.strip("|"))]
            if not in_table:
                in_table = True
                skip_cols = {
                    idx for idx, col_title in enumerate(cells)
                    if col_title.startswith("Tên cũ")
                }
            for idx, cell in enumerate(cells):
                if idx not in skip_cols:
                    kept_parts.append(cell)
        else:
            in_table = False
            skip_cols = set()
            kept_parts.append(line)

    filtered_text = "\n".join(kept_parts)
    known: set[str] = set()
    for code_span in re.findall(r"`([^`]+)`", filtered_text):
        for ident in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", code_span):
            known.add(ident)

    banned_lower = _load_banned_set(banned_path)
    return {name for name in known if name.lower() not in banned_lower}


def _format_problem(name: str, file_path: str) -> str:
    return (
        f"tên công khai chưa có trong NAMING.md: {name} ({file_path}) "
        f"— có thể trùng khái niệm với tên đã có"
    )


def _extract_api_segments(api_path: str) -> list[str]:
    """Tách đường dẫn /api/... thành các đoạn định danh."""
    path_only = api_path.split("?", 1)[0]
    segments: list[str] = []
    for seg in path_only.split("/"):
        cleaned = seg.replace("{", "").replace("}", "").strip()
        if cleaned:
            segments.append(cleaned)
    return segments


def _find_unknown_public_names(
    source_text: str,
    kind: str = "python",
    file_path: str = "<memory>",
    known_names: set[str] | None = None,
    check_api_strings: bool = False,
) -> list[str]:
    """Kiểm tra chuỗi nguồn và trả về danh sách thông báo lỗi cho tên công khai lạ."""
    if known_names is None:
        known_names = _load_known_names()

    unknowns: list[str] = []

    def _check_ident(ident: str):
        if ident not in known_names:
            unknowns.append(_format_problem(ident, file_path))

    if kind == "python":
        tree = ast.parse(source_text, filename=file_path)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if not node.name.startswith("_"):
                    _check_ident(node.name)
            elif isinstance(node, ast.ClassDef):
                if not node.name.startswith("_"):
                    _check_ident(node.name)
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        if not item.name.startswith("_"):
                            _check_ident(item.name)

        if check_api_strings:
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    if node.value.startswith("/api/"):
                        for seg in _extract_api_segments(node.value):
                            _check_ident(seg)

    elif kind == "toml":
        data = tomllib.loads(source_text)
        for key in _extract_toml_keys(data):
            if re.fullmatch(r"-?[0-9]+", key):
                continue
            _check_ident(key)

    elif kind == "sql":
        for sql_name in _extract_sql_names(source_text):
            _check_ident(sql_name)

    elif kind == "api":
        stripped = source_text.strip()
        if stripped.startswith("/api/"):
            for seg in _extract_api_segments(stripped):
                _check_ident(seg)
        else:
            tree = ast.parse(source_text, filename=file_path)
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    if node.value.startswith("/api/"):
                        for seg in _extract_api_segments(node.value):
                            _check_ident(seg)

    elif kind == "filename":
        _check_ident(source_text)

    return unknowns


def _scan_repo_public_names(root_dir: Path | None = None) -> list[str]:
    """Quét toàn bộ repo để kiểm tra mọi tên công khai đều có trong NAMING.md."""
    if root_dir is None:
        root_dir = Path(__file__).resolve().parent.parent
    else:
        root_dir = Path(root_dir).resolve()

    known_names = _load_known_names(
        root_dir / "NAMING.md",
        root_dir / "tests" / "naming_banned.txt",
    )
    problems: list[str] = []

    # (a), (b), (c), (d), (e) trên các thư mục app/, experiments/, web/
    for top_name in ("app", "experiments", "web"):
        top_dir = root_dir / top_name
        if not top_dir.exists():
            continue

        for dirpath, dirnames, filenames in os.walk(top_dir):
            current_dir = Path(dirpath)
            rel_dir = current_dir.relative_to(root_dir)
            rel_parts = rel_dir.parts

            # Bỏ qua __pycache__, experiments/results/, experiments/character_rework/, experiments/seed_private/ và web/fonts/
            filtered_dirs: list[str] = []
            for d in dirnames:
                if d == "__pycache__" or d.startswith("."):
                    continue
                if rel_parts == ("experiments",) and d in (
                    "results",
                    "character_rework",
                    "seed_private",
                ):
                    continue
                if rel_parts == ("web",) and d == "fonts":
                    continue
                filtered_dirs.append(d)
            dirnames[:] = filtered_dirs

            # (a) Kiểm tên thư mục
            dir_name = current_dir.name
            if dir_name not in ("__pycache__",):
                if dir_name not in known_names:
                    problems.append(_format_problem(dir_name, str(rel_dir)))

            in_scenarios = len(rel_parts) >= 2 and rel_parts[:2] == ("experiments", "scenarios")
            in_migrations = len(rel_parts) >= 3 and rel_parts[:3] == ("app", "storage", "migrations")
            in_api = len(rel_parts) >= 2 and rel_parts[:2] == ("app", "api")

            for filename in sorted(filenames):
                if filename.startswith("."):
                    continue
                file_path = current_dir / filename
                rel_file = str(file_path.relative_to(root_dir))
                stem = file_path.stem

                # (a) Kiểm tên file (bỏ đuôi)
                if stem not in ("__init__", "__main__") and not in_scenarios and not in_migrations:
                    if stem not in known_names:
                        problems.append(_format_problem(stem, rel_file))

                # (b) & (e) File Python trong app/, experiments/
                if filename.endswith(".py") and top_name in ("app", "experiments"):
                    content = file_path.read_text(encoding="utf-8")
                    problems.extend(
                        _find_unknown_public_names(
                            content,
                            kind="python",
                            file_path=rel_file,
                            known_names=known_names,
                            check_api_strings=in_api,
                        )
                    )

                # (c) Khóa TOML trong app/**/*.toml, experiments/**/*.toml (trừ results/)
                elif filename.endswith(".toml") and top_name in ("app", "experiments"):
                    content = file_path.read_text(encoding="utf-8")
                    problems.extend(
                        _find_unknown_public_names(
                            content,
                            kind="toml",
                            file_path=rel_file,
                            known_names=known_names,
                        )
                    )

                # (d) Tên bảng và cột trong app/storage/schema.sql và app/storage/migrations/*.sql
                elif filename.endswith(".sql"):
                    if rel_parts[:2] == ("app", "storage") and (
                        filename == "schema.sql" or in_migrations
                    ):
                        content = file_path.read_text(encoding="utf-8")
                        problems.extend(
                            _find_unknown_public_names(
                                content,
                                kind="sql",
                                file_path=rel_file,
                                known_names=known_names,
                            )
                        )

    # (c) config.example.toml ở gốc repo
    config_example = root_dir / "config.example.toml"
    if config_example.exists():
        content = config_example.read_text(encoding="utf-8")
        problems.extend(
            _find_unknown_public_names(
                content,
                kind="toml",
                file_path="config.example.toml",
                known_names=known_names,
            )
        )

    return problems


def test_public_names_in_repo():
    """Mọi tên công khai trong repo đều phải có trong NAMING.md."""
    problems = _scan_repo_public_names()
    if problems:
        pytest.fail("\n".join(problems))


def test_selfcheck_public_names_sql():
    """Tự kiểm SQL: cột lạ run_step_id bị bắt, cột đã biết chapter_id không bị bắt."""
    bad_problems = _find_unknown_public_names(
        "CREATE TABLE chapter (run_step_id INTEGER)",
        kind="sql",
    )
    assert len(bad_problems) == 1
    assert "run_step_id" in bad_problems[0]
    assert "tên công khai chưa có trong NAMING.md:" in bad_problems[0]

    good_problems = _find_unknown_public_names(
        "CREATE TABLE chapter (chapter_id INTEGER)",
        kind="sql",
    )
    assert len(good_problems) == 0


def test_selfcheck_public_names_old_column_excluded():
    """Tự kiểm: tên chỉ có ở cột 'Tên cũ' (luat) không được tính là tên đã biết."""
    fn_name = "lu" + "at"
    problems = _find_unknown_public_names(f"def {fn_name}(): pass", kind="python")
    assert len(problems) == 1
    assert fn_name in problems[0]


def test_selfcheck_public_names_banned_excluded():
    """Tự kiểm: tên cấm (cau_hinh) không được tính là tên đã biết."""
    fn_name = "cau_" + "hinh"
    problems = _find_unknown_public_names(f"def {fn_name}(): pass", kind="python")
    assert len(problems) == 1
    assert fn_name in problems[0]


def test_selfcheck_public_names_api_paths():
    """Tự kiểm đường dẫn API: /api/run_steps bị bắt, /api/books/{book_id}/chapters hợp lệ."""
    bad_api = _find_unknown_public_names("/api/run_steps", kind="api")
    assert len(bad_api) == 1
    assert "run_steps" in bad_api[0]

    good_api = _find_unknown_public_names("/api/books/{book_id}/chapters", kind="api")
    assert len(good_api) == 0
