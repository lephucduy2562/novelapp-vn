"""Cấu hình dùng chung cho pytest: chặn đọc data/config.toml và data/novelapp.db thật trong mọi test."""

from pathlib import Path

import pytest

import app.ai_gateway.call_log
import app.config
import app.storage.database


@pytest.fixture(scope="session", autouse=True)
def _block_real_data_paths_session(tmp_path_factory: pytest.TempPathFactory) -> None:
    """Chặn ghi/đọc thư mục data/ thật ở mức phiên (kể cả trong fixture module/session)."""
    session_dir = tmp_path_factory.mktemp("session_data")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            app.config,
            "_default_config_path",
            lambda: session_dir / "khong_co_cau_hinh.toml",
        )
        mp.setattr(
            app.storage.database,
            "_default_db_path",
            lambda: session_dir / "default_novelapp.db",
        )
        mp.setattr(
            app.ai_gateway.call_log,
            "_default_log_dir",
            lambda: session_dir / "logs",
        )
        yield


@pytest.fixture(autouse=True)
def _block_real_config_path(tmp_path: Path) -> None:
    """Đặt đường dẫn cấu hình mặc định trỏ vào file không tồn tại trong tmp_path."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            app.config,
            "_default_config_path",
            lambda: tmp_path / "khong_co_cau_hinh.toml",
        )
        yield


@pytest.fixture(autouse=True)
def _block_real_db_path(tmp_path: Path) -> None:
    """Đặt đường dẫn cơ sở dữ liệu mặc định trỏ vào file tạm trong tmp_path."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            app.storage.database,
            "_default_db_path",
            lambda: tmp_path / "default_novelapp.db",
        )
        yield


@pytest.fixture(autouse=True)
def _block_real_log_dir(tmp_path: Path) -> None:
    """Đặt thư mục nhật ký gọi AI mặc định trỏ vào tmp_path/logs và reset phiên."""
    app.ai_gateway.call_log._reset_call_log_session()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            app.ai_gateway.call_log,
            "_default_log_dir",
            lambda: tmp_path / "logs",
        )
        yield
    app.ai_gateway.call_log._reset_call_log_session()
