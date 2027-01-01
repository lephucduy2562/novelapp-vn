"""Kiểm thử lệnh dựng bản xem thử trên web (experiments/build_demo_site.py)."""

import hashlib
import json
from pathlib import Path
import re

import pytest

from app import config as app_config
from app.ai_gateway import call_log
from experiments.build_demo_site import build_demo_site, main

_REPO_DIR = Path(__file__).resolve().parent.parent


def _hash_web() -> str:
    digest = hashlib.sha256()
    for path in sorted((_REPO_DIR / "web").rglob("*")):
        if path.is_file():
            digest.update(path.read_bytes())
    return digest.hexdigest()


def _fail_reading_real_config():
    raise AssertionError("Lệnh dựng không được đọc cấu hình thật của app")


@pytest.fixture(scope="module")
def demo_site(tmp_path_factory):
    web_hash = _hash_web()
    output_dir = tmp_path_factory.mktemp("demo") / "site"
    log_dir = tmp_path_factory.mktemp("logs") / "app_logs"
    with pytest.MonkeyPatch.context() as patcher:
        patcher.setattr(call_log, "_default_log_dir", lambda: log_dir)
        patcher.setattr(app_config, "_default_config_path", _fail_reading_real_config)
        counts = build_demo_site(output_dir)
    assert not log_dir.exists(), "Lệnh dựng không được ghi vào thư mục nhật ký của app"
    assert _hash_web() == web_hash, "Lệnh dựng không được sửa web/"
    return output_dir, counts


@pytest.fixture(scope="module")
def answers(demo_site):
    return json.loads((demo_site[0] / "demo_data.json").read_text(encoding="utf-8"))


def test_answers_cover_main_screens(demo_site, answers):
    assert demo_site[1] == {"answers": len(answers), "chapters": 5}
    assert answers["/api/auth/status"] == {"password_set": True, "logged_in": True}
    for path in (
        "/api/shelf",
        "/api/style_rules",
        "/api/books/1/overview",
        "/api/books/1/characters?include_deleted=true",
        "/api/books/1/story_events?include_deleted=true",
        "/api/characters/1/state_rows?open_only=false",
        "/api/presets?book_id=1",
    ):
        assert path in answers
    for chapter_id in range(1, 6):
        assert answers[f"/api/chapters/{chapter_id}/text_parts"]
        assert f"/api/chapters/{chapter_id}/findings?status=open" in answers


def test_no_ai_prompts_settings_or_secrets(demo_site, answers):
    skipped = re.compile(r"context_pack|role_prompts|writing_steps|backups|/stream")
    assert [path for path in answers if skipped.search(path)] == []
    assert answers["/api/providers"] == {"configured": False}
    raw = (demo_site[0] / "demo_data.json").read_text(encoding="utf-8")
    for word in ("api_key", "base_url", "input_messages", "password_hash", str(_REPO_DIR), _REPO_DIR.as_posix()):
        assert word not in raw


def test_export_links_point_to_files(demo_site):
    output_dir = demo_site[0]
    scripts = "".join(path.read_text(encoding="utf-8") for path in (output_dir / "js").glob("*.js"))
    assert "/export?" not in scripts
    assert "window.location.href = `demo_files" not in scripts
    names = {path.name for path in (output_dir / "demo_files").iterdir()}
    chapters = {f"chapter_{chapter_id}.{ext}" for chapter_id in range(1, 6) for ext in ("txt", "md")}
    assert names == chapters | {"book_1.txt", "book_1.md"}
    assert "Cẩm" in (output_dir / "demo_files" / "chapter_1.txt").read_text(encoding="utf-8")


def test_demo_script_loads_before_app(demo_site):
    html = (demo_site[0] / "index.html").read_text(encoding="utf-8")
    assert html.index('src="demo.js"') < html.index('src="js/ui_text.js')
    assert re.findall(r'(?:src|href)="/[^"]*"', html) == []
    assert (demo_site[0] / "demo.css").is_file()


def test_refuses_non_empty_folder(tmp_path, capsys):
    (tmp_path / "ghi_chu.txt").write_text("giữ lại", encoding="utf-8")
    assert main([str(tmp_path)]) == 1
    assert "đang có file" in capsys.readouterr().err
    assert [path.name for path in tmp_path.iterdir()] == ["ghi_chu.txt"]
