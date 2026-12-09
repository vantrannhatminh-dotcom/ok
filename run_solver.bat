@echo off
chcp 65001 >nul
set "PYTHONUTF8=1"
cd /d "%~dp0"

if "%GEMINI_API_KEY%"=="" if "%GEMINI_API_KEYS%"=="" if "%OPENROUTER_API_KEY%"=="" if "%GROQ_API_KEY%"=="" (
    echo [!] Chua tim thay GEMINI_API_KEY / GEMINI_API_KEYS / OPENROUTER_API_KEY / GROQ_API_KEY.
    set /p GEMINI_API_KEY="Dan GEMINI_API_KEY (hoac nhieu key cach nhau boi dau phay) roi nhan Enter: "
    if not "%GEMINI_API_KEY%"=="" (
        setx GEMINI_API_KEYS "%GEMINI_API_KEY%" >nul
        set "GEMINI_API_KEYS=%GEMINI_API_KEY%"
        echo [OK] Da luu GEMINI_API_KEYS vinh vien cho cac lan sau.
    )
)

python main_app.py
if errorlevel 1 (
    echo.
    echo Chuong trinh da dung do co loi.
    pause
)
