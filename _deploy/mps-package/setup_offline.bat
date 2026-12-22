@echo off
chcp 65001 >nul
cd /d %~dp0
echo ============================================================
echo  市场部项目信息管理系统 - 离线安装
echo ============================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
  echo [错误] 未找到 Python。
  echo 请先安装运行环境，例如 python-3.9.13-amd64.exe 并勾选
  echo "Add Python to PATH" 选项后重新运行。
  pause
  exit /b 1
)
echo [ok] python: & python --version

echo.
if not exist "backend\app\cli.py" (
  echo [错误] 未找到后端文件，请确认在项目根目录运行本脚本。
  pause
  exit /b 1
)

echo [1/4] 安装后端依赖（优先使用本地 wheelhouse 离线包）...
if exist "wheelhouse" (
  python -m pip install --no-index --find-links wheelhouse -r backend\requirements.txt
) else (
  python -m pip install -r backend\requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
)
if errorlevel 1 (
  echo [错误] 后端依赖安装失败，请检查 wheelhouse 目录。
  pause
  exit /b 1
)

echo.
if exist "frontend\dist\index.html" (
  echo [2/4] 前端已预构建，跳过 npm install / build。
) else (
  echo [2/4] 构建前端（需要联网下载 npm 包）...
  where npm >nul 2>nul
  if errorlevel 1 (
    echo [错误] 未找到 npm，请先安装 Node.js 运行环境。
    echo 例如 node-v24.13.0-x64.msi，安装后重新运行。
    pause
    exit /b 1
  )
  pushd frontend
  if not exist node_modules (
    call npm install --registry=https://registry.npmmirror.com
    if errorlevel 1 ( popd & echo [错误] npm install 失败 & pause & exit /b 1 )
  )
  call npm run build
  if errorlevel 1 ( popd & echo [错误] npm run build 失败 & pause & exit /b 1 )
  popd
)

echo.
echo [3/4] 初始化数据库（自动创建管理员 admin / Admin@123456）...
set "SRC_FILE="
if exist "源数据" (
  for %%f in ("源数据\*.xlsx") do (
    if not defined SRC_FILE set "SRC_FILE=%%~ff"
  )
)
if defined SRC_FILE (
  echo [提示] 检测到源数据文件: %SRC_FILE%
) else (
  echo [提示] 未在"源数据"目录下找到 Excel 源文件，将仅初始化空数据库。
  echo        后续可在系统内通过 Excel 导入功能，从原始项目统计总表导入数据。
)

set "IMPORT_ARG="
if defined SRC_FILE set IMPORT_ARG=--import-source "%SRC_FILE%"

set "PYTHONPATH=%cd%\backend"
pushd backend
python -m app.cli bootstrap %IMPORT_ARG%
set "INIT_RESULT=%errorlevel%"
popd
if not "%INIT_RESULT%"=="0" (
  echo [错误] 数据库初始化失败，请查看上面的错误信息。
  pause
  exit /b 1
)

echo.
echo ============================================================
echo  安装完成
echo  1. 双击 start.bat 启动系统
echo  2. 浏览器访问 http://本机IP:8000
echo  3. 默认管理员 admin / Admin@123456 首次登录后修改密码
echo  4. 请确保防火墙放行 Windows 入站规则中的 TCP 8000 端口
echo ============================================================
pause
exit /b 0
