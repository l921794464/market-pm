@echo off
chcp 65001 >nul
cd /d %~dp0
echo ============================================================
echo  市场部项目信息管理系统 - 安装
echo ============================================================

where python >nul 2>nul
if errorlevel 1 (
  echo [错误] 未找到 python，请安装 Python 3.9 或更高版本，并加入 PATH
  goto fail
)
where npm >nul 2>nul
if errorlevel 1 (
  echo [错误] 未找到 npm，请安装 Node.js 18 或更高版本
  goto fail
)

echo.
echo [1/4] 安装后端依赖...
python -m pip install -r backend\requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
if errorlevel 1 goto fail

echo.
echo [2/4] 安装前端依赖...
pushd frontend
if not exist node_modules (
  call npm install --registry=https://registry.npmmirror.com
  if errorlevel 1 ( popd & goto fail )
)

echo.
echo [3/4] 构建前端...
call npm run build
if errorlevel 1 ( popd & goto fail )
popd

echo.
echo [4/4] 初始化数据库（自动创建管理员 admin / Admin@123456，首次运行时显示）...
set "PYTHONPATH=%cd%\backend"
pushd backend
python -m app.cli bootstrap
set INIT_RESULT=%errorlevel%
popd
if not "%INIT_RESULT%"=="0" goto fail

echo.
echo ============================================================
echo  安装完成
echo  1. 双击 start.bat 启动系统
echo  2. 浏览器访问 http://本机IP:8000
echo  3. 可参考原始 Excel 数据导入功能，直接从项目统计总表导入
echo  4. 请确保防火墙放行 Windows 入站规则中的 TCP 8000 端口
echo ============================================================
pause
exit /b 0

:fail
echo.
echo [失败] 安装未完成，请根据上面提示修改后重试。
pause
exit /b 1
