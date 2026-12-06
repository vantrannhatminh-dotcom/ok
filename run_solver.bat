@echo off
cd /d "%~dp0"

if "%GEMINI_API_KEY%"=="" (
    echo [!] Chua tim thay bien moi truong GEMINI_API_KEY.
    set /p GEMINI_API_KEY="Dan GEMINI_API_KEY cua ban vao day roi nhan Enter: "
    if not "%GEMINI_API_KEY%"=="" (
        setx GEMINI_API_KEY "%GEMINI_API_KEY%" >nul
        echo [OK] Da luu GEMINI_API_KEY vinh vien cho cac lan sau.
    )
)

python main_app.py
if errorlevel 1 (
    echo.
    echo Chuong trinh da dung do co loi.
    pause
)
