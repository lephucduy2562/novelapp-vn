"""Công cụ dòng lệnh đặt lại mật khẩu và xóa mọi phiên đăng nhập cũ."""

import getpass
import sqlite3
import sys

from app.auth.login import delete_all_login_sessions, set_password
from app.storage import open_database


def reset_password(connection: sqlite3.Connection, new_password: str) -> None:
    """Đặt mật khẩu mới và xóa toàn bộ phiên đăng nhập hiện có."""
    set_password(connection, new_password)
    delete_all_login_sessions(connection)


def main() -> None:
    """Hỏi mật khẩu mới hai lần từ bàn phím và cập nhật vào cơ sở dữ liệu mặc định."""
    connection = open_database()
    try:
        first_pw = getpass.getpass("Nhập mật khẩu mới: ")
        second_pw = getpass.getpass("Nhập lại mật khẩu mới: ")

        if first_pw != second_pw:
            print("Hai lần nhập mật khẩu không khớp.")
            sys.exit(1)

        try:
            reset_password(connection, first_pw)
        except ValueError as err:
            print(str(err))
            sys.exit(1)
    finally:
        connection.close()

    print("Đã đặt lại mật khẩu. Mọi phiên đăng nhập cũ đã bị xóa.")
    sys.exit(0)


if __name__ == "__main__":
    main()
