"""Kiểm thử tự kiểm (selfcheck) cho module test_naming.py."""

from pathlib import Path
import re

from tests.test_naming import find_naming_problems, load_banned_data
from tests.test_public_names import _find_unknown_public_names


def test_selfcheck_banned_vietnamese_function():
    """Hàm dùng tên tiếng Việt cấm -> bị bắt."""
    banned_func = "goi_" + "chat"
    code = f"def {banned_func}(): pass"
    problems = find_naming_problems(code, kind="python")
    assert len(problems) == 1
    assert problems[0].name == banned_func
    assert "tên cấm" in problems[0].reason


def test_selfcheck_non_ascii_variable():
    """Biến chứa ký tự không phải ASCII -> bị bắt."""
    code = "nhân_vật = 1"
    problems = find_naming_problems(code, kind="python")
    assert len(problems) == 1
    assert problems[0].name == "nhân_vật"
    assert "không phải ASCII" in problems[0].reason


def test_selfcheck_multi_part_banned_contained():
    """Tên chứa đoạn cấm nhiều phần -> bị bắt."""
    banned_part = "cau_" + "hinh"
    func_name = f"old_{banned_part}"
    code = f"def {func_name}(): pass"
    problems = find_naming_problems(code, kind="python")
    assert len(problems) == 1
    assert problems[0].name == func_name
    assert banned_part in problems[0].reason


def test_selfcheck_deprecated_english_exact_match():
    """Tên tiếng Anh đã bỏ -> bị bắt."""
    code = "run_id = 1"
    problems = find_naming_problems(code, kind="python")
    assert len(problems) == 1
    assert problems[0].name == "run_id"
    assert "tiếng Anh đã bỏ" in problems[0].reason


def test_selfcheck_valid_code_allowed():
    """Mã tiếng Anh hợp lệ -> không bị bắt."""
    code = """
def call_chat():
    pass

ten = 10
van = "x"
"""
    problems = find_naming_problems(code, kind="python")
    assert len(problems) == 0


def test_selfcheck_vietnamese_in_strings_allowed():
    """Tiếng Việt trong chuỗi -> không bị bắt."""
    code = 'msg = "Chưa có cấu hình"'
    problems = find_naming_problems(code, kind="python")
    assert len(problems) == 0


def test_selfcheck_toml_banned_and_valid():
    """Khóa TOML tiếng Việt -> bị bắt; tiếng Anh -> không."""
    banned_key = "ket_" + "noi"
    toml_bad = f"""
[{banned_key}]
first_token_timeout_s = 120
"""
    problems_bad = find_naming_problems(toml_bad, kind="toml")
    assert len(problems_bad) == 1
    assert problems_bad[0].name == banned_key
    assert "tên cấm" in problems_bad[0].reason

    toml_good = """
[connection]
first_token_timeout_s = 120
"""
    problems_good = find_naming_problems(toml_good, kind="toml")
    assert len(problems_good) == 0


def test_selfcheck_banned_list_matches_naming_md():
    """Mọi tên trong ba khối của NAMING.md §5 đều có trong naming_banned.txt."""
    root_dir = Path(__file__).resolve().parent.parent
    naming_text = (root_dir / "NAMING.md").read_text(encoding="utf-8")
    sec5 = re.split(r"^##\s+5\.", naming_text, maxsplit=1, flags=re.MULTILINE)[1]

    prefixes = (
        "**Phần tên thường gặp:**",
        "**Tên cũ trong bảng §2–§3**",
        "**Tên tiếng Anh đã bỏ**",
    )
    extracted_blocks: list[list[str]] = []

    for line in sec5.splitlines():
        stripped = line.strip()
        if any(stripped.startswith(p) for p in prefixes):
            spans = re.findall(r"`([^`]+)`", stripped)
            comma_spans = [sp for sp in spans if "," in sp]
            assert comma_spans, f"Không tìm thấy chuỗi có dấu phẩy trong dòng: {stripped}"
            names = [item.strip() for item in comma_spans[0].split(",") if item.strip()]
            extracted_blocks.append(names)

    assert len(extracted_blocks) == 3
    assert len(extracted_blocks[0]) == 61
    assert len(extracted_blocks[1]) == 114
    assert len(extracted_blocks[2]) == 14

    banned_data = load_banned_data(root_dir / "tests" / "naming_banned.txt")
    loaded_all = (
        banned_data.vietnamese_multi_part
        | banned_data.vietnamese_single_part
        | banned_data.deprecated_english
    )

    for block in extracted_blocks:
        for name in block:
            assert name.lower() in loaded_all, f"Thiếu tên cấm '{name}' trong naming_banned.txt"

    # Kiểm tên mới đồng bộ trong khối §2–§3 thực sự bị nhận diện là tên cấm
    synced_old_name = "ban_ghi_" + "sua_tay"
    synced_problems = find_naming_problems(f"def {synced_old_name}(): pass", kind="python")
    assert len(synced_problems) == 1
    assert synced_problems[0].name == synced_old_name
    assert "tên cấm" in synced_problems[0].reason


def test_selfcheck_old_table_banned_function():
    """Hàm tên trang_thai (thuộc khối Tên cũ §2–§3) -> bị bắt."""
    banned_func = "trang_" + "thai"
    code = f"def {banned_func}(): pass"
    problems = find_naming_problems(code, kind="python")
    assert len(problems) == 1
    assert problems[0].name == banned_func
    assert "tên cấm" in problems[0].reason


def test_selfcheck_sql_column_names():
    """Kiểm tên cột SQL trong CREATE TABLE và ALTER TABLE ADD COLUMN."""
    bad_col = "nhan_" + "vat"
    sql_bad = f"CREATE TABLE chapter ({bad_col} TEXT)"
    problems_bad = find_naming_problems(sql_bad, kind="sql")
    assert len(problems_bad) == 1
    assert problems_bad[0].name == bad_col

    sql_good = (
        "CREATE TABLE chapter (\n"
        "    -- chú thích cột\n"
        "    id INTEGER PRIMARY KEY,\n"
        "    title TEXT NOT NULL,\n"
        "    CHECK (title <> ''),\n"
        "    PRIMARY KEY (id)\n"
        ")"
    )
    problems_good = find_naming_problems(sql_good, kind="sql")
    assert len(problems_good) == 0

    sql_alter_bad = f"ALTER TABLE chapter ADD COLUMN {bad_col} TEXT"
    problems_alter = find_naming_problems(sql_alter_bad, kind="sql")
    assert len(problems_alter) == 1
    assert problems_alter[0].name == bad_col


def test_selfcheck_lambda_and_comprehension():
    """Quét tham số lambda và biến trong comprehension."""
    bad_arg = "khoa_" + "api"
    code_lambda = f"f = lambda {bad_arg}: 1"
    problems_lambda = find_naming_problems(code_lambda, kind="python")
    assert len(problems_lambda) == 1
    assert problems_lambda[0].name == bad_arg

    bad_var = "nhan_" + "vat"
    code_comp = f"x = [1 for {bad_var} in range(3)]"
    problems_comp = find_naming_problems(code_comp, kind="python")
    assert len(problems_comp) == 1
    assert problems_comp[0].name == bad_var


def test_selfcheck_public_names_cases():
    """Các ca tự kiểm cho test_public_names theo mục 5.1.4."""
    bad_sql = _find_unknown_public_names("CREATE TABLE chapter (run_step_id INTEGER)", kind="sql")
    assert len(bad_sql) == 1
    assert "run_step_id" in bad_sql[0]

    good_sql = _find_unknown_public_names("CREATE TABLE chapter (chapter_id INTEGER)", kind="sql")
    assert len(good_sql) == 0

    fn_old = "lu" + "at"
    bad_old = _find_unknown_public_names(f"def {fn_old}(): pass", kind="python")
    assert len(bad_old) == 1
    assert fn_old in bad_old[0]

    fn_banned = "cau_" + "hinh"
    bad_banned = _find_unknown_public_names(f"def {fn_banned}(): pass", kind="python")
    assert len(bad_banned) == 1
    assert fn_banned in bad_banned[0]

    bad_api = _find_unknown_public_names("/api/run_steps", kind="api")
    assert len(bad_api) == 1
    assert "run_steps" in bad_api[0]

    good_api = _find_unknown_public_names("/api/books/{book_id}/chapters", kind="api")
    assert len(good_api) == 0


