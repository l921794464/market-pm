@echo off
chcp 65001 >nul
cd /d %~dp0
echo ============================================================
echo  市场部项目信息管理系统 - 停止服务
echo ============================================================
echo.

set "FOUND="
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":8000" ^| findstr "LISTENING"') do (
  if not defined FOUND set "FOUND=%%p"
)

if not defined FOUND (
  echo 未发现 8000 端口正在监听，服务可能已停止。
  echo.
  pause
  exit /b 0
)

echo 即将结束服务进程，PID=%FOUND%
if /i "%~1"=="/y" goto kill

set /p "ans=确认停止服务吗?(Y/N): "
if /i not "%ans%"=="Y" (
  echo 已取消停止操作，服务继续运行。
  pause
  exit /b 0
)

:kill
echo.
taskkill /PID %FOUND% /F
if errorlevel 1 (
  echo [错误] 进程结束失败，请检查权限或任务管理器。
) else (
  echo 服务已停止。
)
echo.
pause
exit /b 0
