"""Lệnh dựng bản xem thử trên web: trang tĩnh, chỉ xem, không máy chủ, không gọi AI.

Nạp truyện mẫu vào cơ sở dữ liệu tạm, hỏi app thật từng đường dẫn đọc rồi cất câu trả lời thành một file.
Giao diện được chép nguyên từ `web/`, chỉ thêm `demo_site/demo.js` để trả lời thay máy chủ.
Không đọc `data/`. Không chụp lời dặn, lời gửi AI, lịch sử gọi AI, cài đặt và sao lưu.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import secrets
import shutil
import sys
import tempfile
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.ai_gateway import call_log
from app.auth import set_password
from app.main import create_app
from app.storage import open_database
from experiments.seed_book import _ensure_utf8_stdio, seed_book

_REPO_DIR = Path(__file__).resolve().parent.parent
_DEMO_DIR = Path(__file__).resolve().parent / "demo_site"
_DEFAULT_SEED = _REPO_DIR / "experiments" / "seed" / "sample_story.json"

# Lời dặn, lời gửi AI, lịch sử gọi, cài đặt, sao lưu và luồng chạy trực tiếp: không đưa ra ngoài.
_SKIPPED_PATH_RE = re.compile(r"/(context_pack|role_prompts|writing_steps|backups|stream|address_suggestions|export)\b")
_ID_TABLES = {
    "book_id": "book",
    "chapter_id": "chapter",
    "chapter_version_id": "chapter_version",
    "character_id": "character",
    "character_pair_id": "character_pair",
    "foreshadow_id": "foreshadow",
    "plot_unit_id": "plot_unit",
    "story_fact_id": "story_fact",
    "writing_run_id": "writing_run",
}
# Câu hỏi có tham số mà giao diện dùng khi mở màn.
_QUERY_VARIANTS = {
    "/api/books/{book_id}/characters": ["include_deleted=true"],
    "/api/books/{book_id}/chapters": ["include_deleted=true"],
    "/api/books/{book_id}/fixed_facts": ["include_deleted=true"],
    "/api/books/{book_id}/foreshadows": ["include_deleted=true"],
    "/api/books/{book_id}/lore_entries": ["include_deleted=true"],
    "/api/books/{book_id}/plot_threads": ["include_deleted=true"],
    "/api/books/{book_id}/story_events": ["include_deleted=true"],
    "/api/books/{book_id}/story_facts": ["include_deleted=true"],
    "/api/chapters/{chapter_id}/findings": ["status=open"],
    "/api/chapters/{chapter_id}/refine_view": ["since_refine=true"],
    "/api/characters/{character_id}/state_rows": ["open_only=false"],
    "/api/presets": ["book_id={book_id}"],
    "/api/token_usage": ["days=30"],
}
_EXPORT_URL_RE = re.compile(r"/api/(book|chapter)s/(\$\{[^}]+\})/export\?export_format=(\$\{format\}|txt|md)")


def _capture_answers(client: TestClient, route_paths: list[str], ids: dict[str, list[int]]) -> dict[str, Any]:
    """Hỏi app mọi đường dẫn đọc với mọi id có thật; trả về {đường dẫn: câu trả lời}."""
    answers: dict[str, Any] = {}
    for route_path in sorted(route_paths):
        if _SKIPPED_PATH_RE.search(route_path):
            continue
        for template in [route_path, *(f"{route_path}?{query}" for query in _QUERY_VARIANTS.get(route_path, []))]:
            urls = [template]
            for key in re.findall(r"{(\w+)}", template):
                urls = [url.replace(f"{{{key}}}", str(row_id)) for url in urls for row_id in ids[key]]
            for url in urls:
                response = client.get(url)
                if response.status_code == 200:
                    answers[url] = response.json()
    return answers


def _write_exports(client: TestClient, ids: dict[str, list[int]], files_dir: Path) -> None:
    """Ghi sẵn bản tải về TXT, Markdown của sách và từng chương."""
    files_dir.mkdir()
    for kind in ("book", "chapter"):
        for row_id in ids[f"{kind}_id"]:
            for export_format in ("txt", "md"):
                response = client.get(f"/api/{kind}s/{row_id}/export?export_format={export_format}")
                response.raise_for_status()
                (files_dir / f"{kind}_{row_id}.{export_format}").write_bytes(response.content)


def _copy_web(output_dir: Path) -> None:
    """Chép giao diện, đổi địa chỉ tải về sang file ghi sẵn và gắn phần trả lời thay máy chủ."""
    shutil.copytree(_REPO_DIR / "web", output_dir, dirs_exist_ok=True)
    for script_path in (output_dir / "js").glob("*.js"):
        text = script_path.read_text(encoding="utf-8")
        new_text = _EXPORT_URL_RE.sub(r"demo_files/\1_\2.\3", text)
        new_text = re.sub(r"window\.location\.href = (`demo_files/[^`]+`);", r"downloadDemoFile(\1);", new_text)
        if "/export?" in new_text:
            raise RuntimeError(f"{script_path.name}: còn địa chỉ tải về chưa đổi được.")
        if new_text != text:
            script_path.write_bytes(new_text.encode("utf-8"))

    for name in ("demo.js", "demo.css"):
        shutil.copyfile(_DEMO_DIR / name, output_dir / name)
    index_path = output_dir / "index.html"
    html = index_path.read_text(encoding="utf-8")
    first_script = '  <script src="js/ui_text.js'
    if html.count(first_script) != 1:
        raise RuntimeError("index.html: không thấy chỗ gắn demo.js.")
    tags = '  <link rel="stylesheet" href="demo.css">\n  <script src="demo.js" defer></script>\n'
    index_path.write_bytes(html.replace(first_script, tags + first_script).encode("utf-8"))


def build_demo_site(output_dir: Path | str, seed_path: Path | str = _DEFAULT_SEED) -> dict[str, int]:
    """Dựng trang xem thử vào thư mục chưa có hoặc rỗng; trả về số câu trả lời và số chương."""
    output_dir = Path(output_dir)
    if output_dir.exists() and any(output_dir.iterdir()):
        raise ValueError(f"Thư mục đích đang có file: {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_name:
        database_path = Path(temp_name) / "demo.db"
        seed_book(seed_path, database_path)
        password = secrets.token_urlsafe(24)
        connection = open_database(database_path)
        try:
            set_password(connection, password)
            ids = {
                key: [row[0] for row in connection.execute(f"SELECT id FROM {table} ORDER BY id")]
                for key, table in _ID_TABLES.items()
            }
        finally:
            connection.close()

        # File cấu hình không có thật: app coi như chưa nối AI, không đọc khóa trong data/.
        # App mở là tạo và dọn file nhật ký, nên chuyển thư mục nhật ký sang chỗ tạm.
        with patch.object(call_log, "_default_log_dir", lambda: Path(temp_name) / "logs"):
            app = create_app(database_path=database_path, config_path=Path(temp_name) / "config.toml")
        route_paths = [path for path, methods in app.openapi()["paths"].items() if "get" in methods]
        with TestClient(app) as client:
            client.post("/api/auth/login", json={"password": password}).raise_for_status()
            answers = _capture_answers(client, route_paths, ids)
            _write_exports(client, ids, output_dir / "demo_files")

    _copy_web(output_dir)
    (output_dir / "demo_data.json").write_text(
        json.dumps(answers, ensure_ascii=False, separators=(",", ":")), encoding="utf-8", newline="\n"
    )
    return {"answers": len(answers), "chapters": len(ids["chapter_id"])}


def main(argv: list[str] | None = None) -> int:
    """Chạy lệnh dựng bản xem thử."""
    _ensure_utf8_stdio()
    parser = argparse.ArgumentParser(
        prog="python -m experiments.build_demo_site",
        description="Dựng bản xem thử trên web từ truyện mẫu.",
    )
    parser.add_argument("output_dir", help="Thư mục đích, chưa có hoặc rỗng.")
    args = parser.parse_args(argv)
    try:
        counts = build_demo_site(args.output_dir)
    except ValueError as exc:
        print(f"Lỗi: {exc}", file=sys.stderr)
        return 1
    print(f"Đã dựng bản xem thử: {counts['chapters']} chương, {counts['answers']} câu trả lời.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
