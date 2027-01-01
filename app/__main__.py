"""Điểm chạy máy chủ web cục bộ bằng lệnh `python -m app`."""

import uvicorn

from app.main import create_app

SERVER_HOST = "127.0.0.1"
SERVER_PORT = 8899


def main() -> None:
    """Khởi chạy máy chủ FastAPI chỉ lắng nghe trên địa chỉ cục bộ 127.0.0.1:8899."""
    uvicorn.run(create_app(), host=SERVER_HOST, port=SERVER_PORT)


if __name__ == "__main__":
    main()
