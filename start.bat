@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title api-drift-check v0.2

set "PY="
if exist "%~dp0.venv\Scripts\python.exe" set "PY="%~dp0.venv\Scripts\python.exe""
if not defined PY (
  where py >nul 2>nul && set "PY=py -3"
)
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY goto nopython
%PY% --version >nul 2>nul
if errorlevel 1 goto nopython
set "OPEN_FLAG=--open"
if defined APIDRIFT_NO_OPEN set "OPEN_FLAG="

:menu
echo.
echo  ============================================================
echo    api-drift-check v0.2  -  本地 API 体检
echo  ============================================================
echo.
echo    [1] 看正常演示（模拟一个配合的站点，应无异常）
echo    [2] 看掺假演示（模拟一个作弊的站点，应发现 3 项异常）
echo    [3] 检测真实接口（会产生少量真实调用费用）
echo    [0] 退出
echo.
set "PICK="
set /p "PICK=输入数字后回车: "
if not defined PICK goto done
if "%PICK%"=="1" goto demo_clean
if "%PICK%"=="2" goto demo_faulty
if "%PICK%"=="3" goto real
if "%PICK%"=="0" goto done
echo 没有这个选项。
pause
goto menu

:demo_clean
echo.
%PY% check.py --demo clean %OPEN_FLAG%
echo.
pause
goto menu

:demo_faulty
echo.
%PY% check.py --demo faulty %OPEN_FLAG%
echo.
pause
goto menu

:real
echo.
echo 一次检测大约发 8 到 10 次很小的对话请求，费用以站点实际计费为准。
echo 建议先用便宜的小模型试。API Key 输入时不显示，也不会写进报告。
echo.
set "BASE="
set /p "BASE=接口 Base URL（例如 https://站点/v1）: "
if not defined BASE goto menu
set "MODEL="
set /p "MODEL=模型名（例如 gpt-4o-mini）: "
if not defined MODEL goto menu
set "SAMPLES=3"
set /p "SAMPLES=每项重复次数（回车默认 3）: "
if not defined SAMPLES set "SAMPLES=3"
%PY% check.py --base-url "%BASE%" --model "%MODEL%" --samples "%SAMPLES%" %OPEN_FLAG%
echo.
pause
goto menu

:nopython
echo.
echo 没有找到可用的 Python 3。
echo 请先安装 Python 3.10 或更高版本，安装时勾选 "Add python.exe to PATH"：
echo https://www.python.org/downloads/
echo.
pause
exit /b 1

:done
endlocal
exit /b 0
