@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Đang tạo môi trường ảo Python ^(.venv^)...
    py -3.12 -m venv .venv 2>nul
    if not exist ".venv\Scripts\python.exe" (
        python -m venv .venv 2>nul
    )
    if not exist ".venv\Scripts\python.exe" (
        echo Cần cài Python 3.12 trở lên ^(từ python.org, tích chọn Add python.exe to PATH^) rồi chạy lại.
        pause
        exit /b 1
    )
)

.venv\Scripts\python.exe -m pip install -r requirements.txt -q
if errorlevel 1 (
    echo Không thể cài đặt các gói thư viện từ requirements.txt. Vui lòng kiểm tra kết nối mạng.
    pause
    exit /b 1
)

echo Đang chạy NovelApp tại http://127.0.0.1:8899 — đóng cửa sổ này để tắt.
start "" cmd /c "timeout /t 2 >nul & start "" http://127.0.0.1:8899"
.venv\Scripts\python.exe -m app
