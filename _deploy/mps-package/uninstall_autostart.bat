@echo off
chcp 65001 >nul
cd /d %~dp0
echo ============================================================
echo  市场部项目信息管理系统 - 取消开机自启动
echo ============================================================
echo.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$p=[Environment]::GetFolderPath('Startup')+'\MPS-Server.lnk'; if (Test-Path $p) { Remove-Item $p -Force; Write-Output '已删除开机自启动快捷方式' } else { Write-Output '未找到开机自启动快捷方式，可能已取消' }"
echo.
pause
exit /b 0
