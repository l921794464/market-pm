@echo off
chcp 65001 >nul
cd /d %~dp0
echo ============================================================
echo  市场部项目信息管理系统 - 设置开机自启动
echo ============================================================
echo.

if not exist "start_hidden.vbs" (
  echo [错误] 未找到 start_hidden.vbs，请在项目根目录运行本脚本。
  pause
  exit /b 1
)
if not exist "backend\run.py" (
  echo [错误] 未找到 backend\run.py，请在项目根目录运行本脚本。
  pause
  exit /b 1
)

echo 正在创建开机自启动快捷方式...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; try { $b='%~dp0'.TrimEnd('\'); $w=New-Object -ComObject WScript.Shell; $l=$w.CreateShortcut([Environment]::GetFolderPath('Startup')+'\MPS-Server.lnk'); $l.TargetPath='wscript.exe'; $l.Arguments=[char]34+$b+'\start_hidden.vbs'+[char]34; $l.WorkingDirectory=$b; $l.Description='市场部项目信息管理系统'; $l.Save(); Write-Output ('已创建: '+$l.FullName); exit 0 } catch { Write-Output ('失败: '+$_.Exception.Message); exit 1 }"
if errorlevel 1 (
  echo [错误] 创建快捷方式失败
  pause
  exit /b 1
)

echo.
echo 设置完成。系统开机后将自动在后台运行。
echo   日志文件: backend\data\server.log
echo.
echo 说明:
echo   1. 该快捷方式位于 Windows 启动文件夹，开机即自动运行。
echo   2. 服务器在后台隐藏运行，无需手动启动。如需手动管理请用 Python 直接运行。
echo   3. 如需取消自启动，请运行 uninstall_autostart.bat
echo.
pause
exit /b 0
