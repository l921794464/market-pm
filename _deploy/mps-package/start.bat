@echo off
chcp 65001 >nul
rem 市场部项目信息管理系统 - 启动（后台隐藏运行，不显示命令行窗口）
cd /d "%~dp0"
start "" wscript.exe "%~dp0start_hidden.vbs" open
exit /b 0
