"""Kiểm tra quy ước đặt tên trong toàn bộ codebase theo NAMING.md."""

import ast
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import tomllib
from typing import Any

import pytest


@dataclass
class BannedData:
    vietnamese_multi_part: set[str] = field(default_factory=set)
    vietnamese_single_part: set[str] = field(default_factory=set)
    deprecated_english: set[str] = field(default_factory=set)


@dataclass
class NamingProblem:
    file_path: str
    line: int | None
    name: str
    reason: str

    def __str__(self) -> str:
        loc = f"{self.file_path}:{self.line}" if self.line else self.file_path
        return f"{loc} - tên '{self.name}': {self.reason}"


def load_banned_data(file_path: Path | str | None = None) -> BannedData:
    """Nạp danh sách tên cấm từ tests/naming_banned.txt."""
    if file_path is None:
        file_path = Path(__file__).parent / "naming_banned.txt"
    else:
        file_path = Path(file_path)

    data = BannedData()
    current_section = "vietnamese"

    with open(file_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            if line.startswith("#"):
                line_lower = line.lower()
                if "tiếng anh" in line_lower or "english" in line_lower or "đã bỏ" in line_lower:
                    current_section = "deprecated_english"
                else:
                    current_section = "vietnamese"
                continue

            name = line.lower()
            if current_section == "deprecated_english":
                data.deprecated_english.add(name)
            else:
                if "_" in name:
                    data.vietnamese_multi_part.add(name)
                else:
                    data.vietnamese_single_part.add(name)

    return data


def split_identifier(name: str) -> list[str]:
    """Tách định danh theo snake_case và PascalCase thành danh sách token chữ thường."""
    s = re.sub(r"([A-Z]+)", r"_\1", name)
    return [p.lower() for p in s.split("_") if p]


def check_name(name: str, banned_data: BannedData) -> str | None:
    """Kiểm tra một định danh có hợp lệ không.

    Trả về lý do lỗi nếu vi phạm, hoặc None nếu hợp lệ.
    """
    if not name.isascii():
        return "không phải ASCII"

    name_lower = name.lower()

    # 1. Tên tiếng Anh đã bỏ: chỉ bắt khi trùng nguyên
    if name_lower in banned_data.deprecated_english:
        return f"tên cấm (tiếng Anh đã bỏ): '{name}'"

    # 2. Tên Việt đơn phần: chỉ bắt khi trùng nguyên
    if name_lower in banned_data.vietnamese_single_part:
        return f"tên cấm: '{name}'"

    # 3. Tên Việt nhiều phần (có dấu _): bắt khi trùng nguyên hoặc chứa làm một đoạn liền
    if name_lower in banned_data.vietnamese_multi_part:
        return f"tên cấm: '{name}'"

    name_parts = split_identifier(name)
    for banned in banned_data.vietnamese_multi_part:
        b_parts = banned.split("_")
        b_len = len(b_parts)
        for i in range(len(name_parts) - b_len + 1):
            if name_parts[i : i + b_len] == b_parts:
                return f"tên cấm: chứa '{banned}'"

    return None


class PythonNamingVisitor(ast.NodeVisitor):
    """AST visitor để thu thập và kiểm tra định danh Python."""

    def __init__(self, file_path: str, banned_data: BannedData):
        self.file_path = file_path
        self.banned_data = banned_data
        self.problems: list[NamingProblem] = []

    def _check(self, name: str, lineno: int | None):
        if not name:
            return
        reason = check_name(name, self.banned_data)
        if reason:
            self.problems.append(NamingProblem(self.file_path, lineno, name, reason))

    def _extract_targets(self, target_node: ast.AST) -> list[tuple[str, int]]:
        results: list[tuple[str, int]] = []
        lineno = getattr(target_node, "lineno", 1)
        if isinstance(target_node, ast.Name):
            results.append((target_node.id, lineno))
        elif isinstance(target_node, ast.Attribute):
            results.append((target_node.attr, lineno))
        elif isinstance(target_node, (ast.Tuple, ast.List)):
            for elt in target_node.elts:
                results.extend(self._extract_targets(elt))
        elif isinstance(target_node, ast.Starred):
            results.extend(self._extract_targets(target_node.value))
        return results

    def visit_ClassDef(self, node: ast.ClassDef):
        self._check(node.name, node.lineno)
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef):
        self._check(node.name, node.lineno)
        self._check_args(node.args, node.lineno)
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef):
        self._check(node.name, node.lineno)
        self._check_args(node.args, node.lineno)
        self.generic_visit(node)

    def _check_args(self, args_node: ast.arguments, default_lineno: int):
        all_args = args_node.posonlyargs + args_node.args + args_node.kwonlyargs
        for arg in all_args:
            self._check(arg.arg, getattr(arg, "lineno", default_lineno))
        if args_node.vararg:
            self._check(args_node.vararg.arg, getattr(args_node.vararg, "lineno", default_lineno))
        if args_node.kwarg:
            self._check(args_node.kwarg.arg, getattr(args_node.kwarg, "lineno", default_lineno))

    def visit_Import(self, node: ast.Import):
        for alias in node.names:
            for part in alias.name.split("."):
                self._check(part, node.lineno)
            if alias.asname:
                self._check(alias.asname, node.lineno)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom):
        if node.module:
            for part in node.module.split("."):
                self._check(part, node.lineno)
        for alias in node.names:
            self._check(alias.name, node.lineno)
            if alias.asname:
                self._check(alias.asname, node.lineno)
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign):
        for target in node.targets:
            for name, lineno in self._extract_targets(target):
                self._check(name, lineno)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign):
        for name, lineno in self._extract_targets(node.target):
            self._check(name, lineno)
        self.generic_visit(node)

    def visit_AugAssign(self, node: ast.AugAssign):
        for name, lineno in self._extract_targets(node.target):
            self._check(name, lineno)
        self.generic_visit(node)

    def visit_For(self, node: ast.For):
        for name, lineno in self._extract_targets(node.target):
            self._check(name, lineno)
        self.generic_visit(node)

    def visit_AsyncFor(self, node: ast.AsyncFor):
        for name, lineno in self._extract_targets(node.target):
            self._check(name, lineno)
        self.generic_visit(node)

    def visit_With(self, node: ast.With):
        for item in node.items:
            if item.optional_vars:
                for name, lineno in self._extract_targets(item.optional_vars):
                    self._check(name, lineno)
        self.generic_visit(node)

    def visit_AsyncWith(self, node: ast.AsyncWith):
        for item in node.items:
            if item.optional_vars:
                for name, lineno in self._extract_targets(item.optional_vars):
                    self._check(name, lineno)
        self.generic_visit(node)

    def visit_NamedExpr(self, node: ast.NamedExpr):
        for name, lineno in self._extract_targets(node.target):
            self._check(name, lineno)
        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler):
        if node.name:
            self._check(node.name, getattr(node, "lineno", 1))
        self.generic_visit(node)

    def visit_Global(self, node: ast.Global):
        for name in node.names:
            self._check(name, getattr(node, "lineno", 1))

    def visit_Nonlocal(self, node: ast.Nonlocal):
        for name in node.names:
            self._check(name, getattr(node, "lineno", 1))

    def visit_Lambda(self, node: ast.Lambda):
        self._check_args(node.args, getattr(node, "lineno", 1))
        self.generic_visit(node)

    def visit_comprehension(self, node: ast.comprehension):
        for name, lineno in self._extract_targets(node.target):
            self._check(name, lineno)
        self.generic_visit(node)


_SQL_CONSTRAINT_KEYWORDS = {"PRIMARY", "FOREIGN", "UNIQUE", "CHECK", "CONSTRAINT"}


def _extract_sql_names(source_text: str) -> list[str]:
    """Tách tên bảng và cột từ câu lệnh CREATE TABLE và ALTER TABLE ADD COLUMN."""
    clean_sql = re.sub(r"--[^\n]*", "", source_text)
    names: list[str] = []

    create_pattern = re.compile(
        r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)\s*\(",
        re.IGNORECASE,
    )
    for match in create_pattern.finditer(clean_sql):
        table_name = match.group(1)
        names.append(table_name)

        start_idx = match.end()
        depth = 1
        in_single_quote = False
        in_double_quote = False
        current_item: list[str] = []
        items: list[str] = []

        idx = start_idx
        while idx < len(clean_sql) and depth > 0:
            ch = clean_sql[idx]
            if ch == "'" and not in_double_quote:
                in_single_quote = not in_single_quote
                current_item.append(ch)
            elif ch == '"' and not in_single_quote:
                in_double_quote = not in_double_quote
                current_item.append(ch)
            elif not in_single_quote and not in_double_quote:
                if ch == "(":
                    depth += 1
                    current_item.append(ch)
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        items.append("".join(current_item))
                    else:
                        current_item.append(ch)
                elif ch == "," and depth == 1:
                    items.append("".join(current_item))
                    current_item = []
                else:
                    current_item.append(ch)
            else:
                current_item.append(ch)
            idx += 1

        for raw_item in items:
            stripped = raw_item.strip()
            if not stripped:
                continue
            first_word_match = re.match(r'^["`\[\]]*(\w+)', stripped)
            if not first_word_match:
                continue
            first_word = first_word_match.group(1)
            if first_word.upper() in _SQL_CONSTRAINT_KEYWORDS:
                continue
            names.append(first_word)

    alter_pattern = re.compile(
        r"ALTER\s+TABLE\s+(\w+)\s+ADD\s+(?:COLUMN\s+)?(\w+)",
        re.IGNORECASE,
    )
    for match in alter_pattern.finditer(clean_sql):
        names.append(match.group(1))
        names.append(match.group(2))

    return names


def _extract_toml_keys(data: Any) -> list[str]:
    keys = []
    if isinstance(data, dict):
        for k, v in data.items():
            keys.append(str(k))
            keys.extend(_extract_toml_keys(v))
    elif isinstance(data, list):
        for item in data:
            keys.extend(_extract_toml_keys(item))
    return keys


def find_naming_problems(
    source_text: str,
    kind: str = "python",
    file_path: str = "<memory>",
    banned_data: BannedData | None = None,
) -> list[NamingProblem]:
    """Tìm các vấn đề về quy ước đặt tên trong một chuỗi mã nguồn."""
    if banned_data is None:
        banned_data = load_banned_data()

    problems: list[NamingProblem] = []

    if kind == "python":
        try:
            tree = ast.parse(source_text, filename=file_path)
        except SyntaxError as e:
            return [NamingProblem(file_path, e.lineno, "<syntax>", f"Lỗi cú pháp Python: {e}")]
        visitor = PythonNamingVisitor(file_path, banned_data)
        visitor.visit(tree)
        problems.extend(visitor.problems)

    elif kind == "toml":
        try:
            data = tomllib.loads(source_text)
        except Exception as e:
            return [NamingProblem(file_path, None, "<syntax>", f"Lỗi cú pháp TOML: {e}")]
        for key in _extract_toml_keys(data):
            reason = check_name(key, banned_data)
            if reason:
                problems.append(NamingProblem(file_path, None, key, reason))

    elif kind == "sql":
        for sql_name in _extract_sql_names(source_text):
            reason = check_name(sql_name, banned_data)
            if reason:
                problems.append(NamingProblem(file_path, None, sql_name, reason))

    elif kind == "filename":
        reason = check_name(source_text, banned_data)
        if reason:
            problems.append(NamingProblem(file_path, None, source_text, reason))

    return problems


IGNORED_DIRS = {".venv", ".git", "data", "reference", "tasks", "__pycache__", ".pytest_cache"}
IGNORED_ROOT_FILES = {
    "LICENSE",
    "README.md",
    "NOTICE.md",
    "AGENTS.md",
    "NAMING.md",
    "BAN_DO_CODE.md",
    "requirements.txt",
    ".gitignore",
}


def scan_repo(root_dir: Path | str | None = None) -> list[NamingProblem]:
    """Quét toàn bộ codebase trong repo để tìm vi phạm đặt tên."""
    if root_dir is None:
        root_dir = Path(__file__).resolve().parent.parent
    else:
        root_dir = Path(root_dir).resolve()

    banned_data = load_banned_data(root_dir / "tests" / "naming_banned.txt")
    problems: list[NamingProblem] = []

    for dirpath, dirnames, filenames in os.walk(root_dir):
        # Bỏ qua các thư mục không thuộc phạm vi quét
        dirnames[:] = [
            d for d in dirnames
            if d not in IGNORED_DIRS and not d.startswith(".pytest_cache") and not d.startswith("__pycache__")
        ]

        current_path = Path(dirpath)
        rel_dir = current_path.relative_to(root_dir)

        # Kiểm tra tên thư mục
        if rel_dir != Path("."):
            dir_name = current_path.name
            reason = check_name(dir_name, banned_data)
            if reason:
                problems.append(NamingProblem(str(rel_dir), None, dir_name, reason))

        # Kiểm tra các file
        for filename in filenames:
            if filename.endswith(".md"):
                continue
            if rel_dir == Path(".") and filename in IGNORED_ROOT_FILES:
                continue

            file_path = current_path / filename
            rel_file = file_path.relative_to(root_dir)
            stem = file_path.stem

            # Kiểm tra tên file (stem)
            reason = check_name(stem, banned_data)
            if reason:
                problems.append(NamingProblem(str(rel_file), None, stem, reason))

            # Quét nội dung theo định dạng file
            if filename.endswith(".py"):
                try:
                    content = file_path.read_text(encoding="utf-8")
                    file_problems = find_naming_problems(
                        content, kind="python", file_path=str(rel_file), banned_data=banned_data
                    )
                    problems.extend(file_problems)
                except Exception as e:
                    problems.append(NamingProblem(str(rel_file), None, filename, f"Lỗi đọc file: {e}"))
            elif filename.endswith(".toml"):
                try:
                    content = file_path.read_text(encoding="utf-8")
                    file_problems = find_naming_problems(
                        content, kind="toml", file_path=str(rel_file), banned_data=banned_data
                    )
                    problems.extend(file_problems)
                except Exception as e:
                    problems.append(NamingProblem(str(rel_file), None, filename, f"Lỗi đọc file: {e}"))
            elif filename.endswith(".sql"):
                try:
                    content = file_path.read_text(encoding="utf-8")
                    file_problems = find_naming_problems(
                        content, kind="sql", file_path=str(rel_file), banned_data=banned_data
                    )
                    problems.extend(file_problems)
                except Exception as e:
                    problems.append(NamingProblem(str(rel_file), None, filename, f"Lỗi đọc file: {e}"))

    return problems


def test_naming_conventions():
    """Kiểm tra toàn bộ repo tuân thủ quy ước đặt tên tiếng Anh theo NAMING.md."""
    problems = scan_repo()
    if problems:
        messages = [str(p) for p in problems]
        summary = "\n".join(messages)
        pytest.fail(f"Phát hiện {len(problems)} vi phạm quy ước đặt tên:\n{summary}")
