"""Kiểm thử cho module cấu hình app/config.py."""

import copy
from pathlib import Path
import pytest

import app.config
from app.config import (
    ConfigError,
    ConfigMissingError,
    load_config,
    mask_api_key,
    save_config,
    set_chat_provider,
)


def test_01_load_example_config(tmp_path: Path):
    """Test 1: Đọc config.example.toml (chép vào thư mục tạm của pytest, điền tên model giả) -> đọc được."""
    example_path = Path("config.example.toml")
    assert example_path.is_file(), "File config.example.toml phải tồn tại ở gốc repo"

    content = example_path.read_text(encoding="utf-8")
    # Điền model giả vào cấu hình mẫu
    edited_content = (
        content.replace('chat_model = ""', 'chat_model = "model-gia-1"')
        .replace('embedding_model = ""', 'embedding_model = "model-gia-emb"')
        .replace('name = ""', 'name = "model-gia-1"')
    )
    # Thêm model embedding vào danh sách model để hợp lệ
    edited_content += '\n[[model]]\nname = "model-gia-emb"\nprovider = "gemini"\nmax_output_tokens = 2048\n'

    temp_file = tmp_path / "config_test.toml"
    temp_file.write_text(edited_content, encoding="utf-8")

    data = load_config(temp_file)
    assert isinstance(data, dict)
    assert data["connection"]["first_token_timeout_s"] == 120
    assert data["defaults"]["chat_model"] == "model-gia-1"
    assert data["defaults"]["embedding_model"] == "model-gia-emb"
    assert len(data["model"]) >= 2


def test_02_missing_file_raises_config_missing_error(tmp_path: Path):
    """Test 2: File cấu hình không tồn tại -> ConfigMissingError."""
    missing_path = tmp_path / "khong_co_file_nay.toml"
    with pytest.raises(ConfigMissingError, match="Chưa có cấu hình khóa"):
        load_config(missing_path)


def test_config_missing_required_key(tmp_path: Path):
    """Kiểm tra khi thiếu ô bắt buộc hoặc chat_model trỏ model không tồn tại."""
    bad_content = """
[connection]
first_token_timeout_s = 100

[defaults]
chat_model = "model-khong-ton-tai"
"""
    temp_file = tmp_path / "bad.toml"
    temp_file.write_text(bad_content, encoding="utf-8")

    with pytest.raises(ConfigError):
        load_config(temp_file)


def test_q68_load_config_uses_repo_root_regardless_of_cwd(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    """Q68: load_config() mặc định tìm theo _REPO_ROOT/data/config.toml dù đứng ở thư mục khác."""
    expected_root = Path(__file__).resolve().parent.parent
    assert app.config._REPO_ROOT == expected_root

    fake_repo = tmp_path / "repo_gia"
    fake_data = fake_repo / "data"
    fake_data.mkdir(parents=True)
    other_cwd = tmp_path / "noi_khac"
    other_cwd.mkdir(parents=True)

    cfg = set_chat_provider(
        None,
        name="gemini",
        base_url="https://api.example.com/v1",
        api_key="khoa-gia-12345678",
        chat_model="gemini-2.5-flash",
        max_output_tokens=4096,
    )
    save_config(cfg, fake_data / "config.toml")

    monkeypatch.setattr(app.config, "_REPO_ROOT", fake_repo)
    monkeypatch.setattr(
        app.config,
        "_default_config_path",
        lambda: app.config._REPO_ROOT / "data" / "config.toml",
    )
    monkeypatch.chdir(other_cwd)

    loaded = load_config()
    assert loaded["defaults"]["chat_model"] == "gemini-2.5-flash"
    assert loaded["provider"][0]["api_key"] == "khoa-gia-12345678"


def test_save_config_roundtrip_and_atomic_on_error(tmp_path: Path):
    """save_config -> load_config khớp (có chữ Việt, dấu ngoặc kép, gạch chéo ngược); lỗi thì file cũ nguyên vẹn."""
    cfg_path = tmp_path / "sub" / "config.toml"
    valid_cfg = {
        "connection": {
            "first_token_timeout_s": 90,
            "stream_gap_timeout_s": 45,
            "retry_count": 2,
        },
        "defaults": {
            "chat_model": "model-tiếng-việt-\"thử\"-\\nhánh",
            "fallback_model": "",
            "embedding_model": "",
        },
        "lexicon": {
            "path": "data\\lexicon_v63\\\"bản_thử\"",
        },
        "provider": [
            {
                "name": "gemini",
                "kind": "openai_compatible",
                "base_url": "https://example.com/v1",
                "api_key": "khoa-\"dac-biet\"-\\1234",
            }
        ],
        "model": [
            {
                "name": "model-tiếng-việt-\"thử\"-\\nhánh",
                "provider": "gemini",
                "max_output_tokens": 8192,
            }
        ],
    }

    save_config(valid_cfg, cfg_path)
    loaded = load_config(cfg_path)
    assert loaded == valid_cfg

    original_bytes = cfg_path.read_bytes()

    # Cấu hình sai (thiếu [connection]) -> ném ConfigError và giữ nguyên byte file cũ
    bad_cfg = copy.deepcopy(valid_cfg)
    del bad_cfg["connection"]

    with pytest.raises(ConfigError):
        save_config(bad_cfg, cfg_path)

    assert cfg_path.read_bytes() == original_bytes


def test_mask_api_key_variants():
    """mask_api_key: rỗng -> '', >=8 -> '••••' + 4 ký tự cuối, <8 -> '••••'."""
    assert mask_api_key("") == ""
    assert mask_api_key("khoa-gia-12345678") == "••••5678"
    assert mask_api_key("12345678") == "••••5678"
    assert mask_api_key("abc") == "••••"
    assert mask_api_key("1234567") == "••••"


def test_set_chat_provider_create_update_preserve_and_validate(tmp_path: Path):
    """set_chat_provider: tạo mới, giữ khóa cũ khi api_key='', giữ provider phụ và [lexicon], kiểm tra đầu vào."""
    cfg1 = set_chat_provider(
        None,
        name="gemini",
        base_url="https://api.example.com/v1",
        api_key="khoa-gia-12345678",
        chat_model="model-1",
        max_output_tokens=4096,
    )
    cfg_file = tmp_path / "config.toml"
    save_config(cfg1, cfg_file)
    read1 = load_config(cfg_file)
    assert read1["defaults"]["chat_model"] == "model-1"
    assert read1["provider"][0]["api_key"] == "khoa-gia-12345678"

    # Thêm provider thứ hai và bảng [lexicon]
    read1["lexicon"] = {"path": "data/lexicon_v63"}
    read1["provider"].append(
        {
            "name": "other_prov",
            "kind": "openai_compatible",
            "base_url": "https://other.example.com/v1",
            "api_key": "khoa-phu-99999999",
        }
    )
    read1["model"].append(
        {
            "name": "model-phu",
            "provider": "other_prov",
            "max_output_tokens": 2048,
        }
    )
    snapshot_before = copy.deepcopy(read1)

    # Cập nhật với api_key="" -> giữ khóa cũ, không sửa dict đầu vào
    cfg2 = set_chat_provider(
        read1,
        name="gemini",
        base_url="https://new.example.com/v1",
        api_key="",
        chat_model="model-1",
        max_output_tokens=16384,
    )
    assert read1 == snapshot_before
    assert cfg2["lexicon"] == {"path": "data/lexicon_v63"}
    assert len(cfg2["provider"]) == 2

    gemini_prov = next(p for p in cfg2["provider"] if p["name"] == "gemini")
    other_prov = next(p for p in cfg2["provider"] if p["name"] == "other_prov")
    assert gemini_prov["api_key"] == "khoa-gia-12345678"
    assert gemini_prov["base_url"] == "https://new.example.com/v1"
    assert other_prov["api_key"] == "khoa-phu-99999999"

    model1 = next(m for m in cfg2["model"] if m["name"] == "model-1")
    assert model1["max_output_tokens"] == 16384

    # Kiểm lỗi đầu vào
    with pytest.raises(ValueError):
        set_chat_provider(None, "gemini", "ftp://x", "k", "m")
    with pytest.raises(ValueError):
        set_chat_provider(None, "Tên Có Dấu!", "https://x", "k", "m")
    with pytest.raises(ValueError):
        set_chat_provider(None, "gemini", "https://x", "k", "   ")
    with pytest.raises(ValueError):
        set_chat_provider(None, "gemini", "https://x", "k", "m", max_output_tokens=100)
