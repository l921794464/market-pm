﻿﻿﻿﻿﻿﻿﻿﻿﻿﻿﻿﻿﻿﻿﻿# 市场部项目信息管理系统 · 打包脚本
# 用法：在项目根目录执行 powershell -ExecutionPolicy Bypass -File build_package.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$pkgName = "mps-package"
$pkgDir = Join-Path $root "_deploy\$pkgName"
$zipPath = Join-Path $root "_deploy\$pkgName-$stamp.zip"
$whlDir = Join-Path $root "_deploy\wheelhouse"
$envDir = Join-Path $root "_deploy\env"

Write-Host "=== 市场部项目信息管理系统 打包 ===" -ForegroundColor Cyan
Write-Host "  工作目录: $root"
Write-Host "  目标目录: $pkgDir"
Write-Host "  输出文件: $zipPath"
Write-Host ""

if (!(Test-Path $whlDir) -or (Get-ChildItem $whlDir -File).Count -eq 0) {
  throw "wheelhouse 目录为空，请先运行 pip wheel 生成离线依赖"
}

# 1) 清理并重建目标目录
Write-Host "[1/5] 清理并重建目录..." -ForegroundColor Yellow
if (Test-Path $pkgDir) { Remove-Item -Recurse -Force $pkgDir }
New-Item -ItemType Directory -Path $pkgDir | Out-Null
$dirs = @(
  "$pkgDir\backend\app",
  "$pkgDir\backend\app\routers",
  "$pkgDir\backend\app\routers\__pycache__",
  "$pkgDir\backend\templates",
  "$pkgDir\frontend\dist\assets",
  "$pkgDir\wheelhouse",
  "$pkgDir\环境安装"
)
foreach ($d in $dirs) { New-Item -ItemType Directory -Force -Path $d | Out-Null }

# 2) 复制后端代码（排除 __pycache__ / data / tests）
Write-Host "[2/5] 复制后端代码..." -ForegroundColor Yellow
$srcBack = Join-Path $root "backend"
$backendFiles = @(
  "run.py", "requirements.txt",
  "app\__init__.py", "app\audit.py", "app\backups.py", "app\bootstrap.py",
  "app\cli.py", "app\config.py", "app\db.py", "app\derived.py",
  "app\excel_export.py", "app\excel_import.py", "app\folder.py",
  "app\main.py", "app\meta.py", "app\models.py", "app\schemas.py",
  "app\security.py", "app\template_builder.py",
  "app\routers\__init__.py", "app\routers\admin.py", "app\routers\audit.py",
  "app\routers\auth.py", "app\routers\excel.py", "app\routers\records.py",
  "app\routers\stats.py", "app\routers\users.py"
)
foreach ($f in $backendFiles) {
  $s = Join-Path $srcBack $f
  if (Test-Path $s) {
    Copy-Item $s (Join-Path $pkgDir "backend\$f") -Force
  } else { Write-Warning "缺失后端文件: backend\$f" }
}
# 模板（export_template.xlsx, source_original.xlsx）
Copy-Item (Join-Path $srcBack "templates\*.xlsx") (Join-Path $pkgDir "backend\templates\") -Force

# 3) 复制前端 dist（只保留最终构建产物）
Write-Host "[3/5] 复制前端构建产物..." -ForegroundColor Yellow
$dist = Join-Path $root "frontend\dist"
if (!(Test-Path (Join-Path $dist "index.html"))) {
  throw "frontend\dist\index.html 不存在，请先在开发机运行 npm run build"
}
Copy-Item (Join-Path $dist "index.html") (Join-Path $pkgDir "frontend\dist\") -Force
Copy-Item (Join-Path $dist "assets\*") (Join-Path $pkgDir "frontend\dist\assets\") -Force
# 清掉未被 index.html 引用的历史构建产物
$idxHtml = Get-Content (Join-Path $pkgDir "frontend\dist\index.html") -Raw
$keep = [regex]::Matches($idxHtml, 'assets/[\w\-\.]+') | ForEach-Object { Split-Path $_.Value -Leaf }
Get-ChildItem (Join-Path $pkgDir "frontend\dist\assets") -File | Where-Object { $keep -notcontains $_.Name } | ForEach-Object {
  Remove-Item $_.FullName -Force
  Write-Host ("   清理过期产物: " + $_.Name) -ForegroundColor DarkYellow
}

# 4) 复制运行时依赖
Write-Host "[4/5] 复制 wheelhouse 与环境安装包..." -ForegroundColor Yellow
Copy-Item (Join-Path $whlDir "*.whl") (Join-Path $pkgDir "wheelhouse\") -Force
Copy-Item (Join-Path $whlDir "*.txt") (Join-Path $pkgDir "wheelhouse\") -Force
if (Test-Path $envDir) {
  Get-ChildItem $envDir -File | ForEach-Object {
    Copy-Item $_.FullName (Join-Path $pkgDir "环境安装\") -Force
    Write-Host ("   环境包: " + $_.Name + " (" + [math]::Round($_.Length/1MB,1) + " MB)")
  }
} else {
  Write-Warning "未找到 env 目录，跳过环境安装包（用户可自行从 python.org / nodejs.org 下载）"
}

# 源数据目录：部署时 setup_offline.bat 自动识别并导入其中的 Excel
$srcData = Join-Path $root "源数据"
$dstData = Join-Path $pkgDir "源数据"
New-Item -ItemType Directory -Force -Path $dstData | Out-Null
if (Test-Path $srcData) {
  Copy-Item (Join-Path $srcData "*") $dstData -Force -Recurse -ErrorAction SilentlyContinue
}
$xlsxCount = (Get-ChildItem $dstData -Filter "*.xlsx" -File -ErrorAction SilentlyContinue | Measure-Object).Count
if ($xlsxCount -gt 0) {
  Write-Host ("   源数据: " + $xlsxCount + " 个 Excel，部署时自动导入")
} else {
  Write-Host "   源数据: 无 Excel，部署时使用包内预置模板数据" -ForegroundColor DarkYellow
}

# 5) 复制脚本与文档，转成 GBK 编码
Write-Host "[5/5] 复制脚本与文档..." -ForegroundColor Yellow
$gbk = [System.Text.Encoding]::GetEncoding(936)
$utf8 = New-Object System.Text.UTF8Encoding($false)
$scripts = @("start.bat", "stop.bat", "setup_offline.bat", "install_autostart.bat", "uninstall_autostart.bat", "start_hidden.vbs")
foreach ($s in $scripts) {
  $srcFile = Join-Path $root $s
  if (!(Test-Path $srcFile)) { continue }
  $text = [IO.File]::ReadAllText($srcFile, $gbk)
  # 确保 CRLF
  $text = $text -replace "`r`n", "`n"
  $text = $text -replace "`n", "`r`n"
  [IO.File]::WriteAllText((Join-Path $pkgDir $s), $text, $gbk)
  Write-Host ("   脚本: " + $s + " (GBK+CRLF)")
}
# 复制 start.bat（改名）
if (Test-Path (Join-Path $root "start.bat")) {
  Copy-Item (Join-Path $root "start.bat") (Join-Path $pkgDir "start.bat") -Force
}

# 部署说明
$readmePath = Join-Path $pkgDir "部署说明.txt"
$readme = @"
市场部项目信息管理系统 · 部署说明
====================================

一、系统要求
  - Windows 10 / 11 / Server 2016+
  - Python 3.9.x 64 位（安装时必须勾选 "Add Python to PATH"）
  - Node.js 18+ 64 位（仅在需要重新构建前端时才需要；本包已包含前端构建产物，可跳过）

二、首次安装
  1. 解压到英文或中文路径皆可（推荐非系统盘）
  2. 打开「环境安装」文件夹，双击 python-3.9.13-amd64.exe 安装
     安装过程中务必勾选 Add Python to PATH，其他默认即可
  3. 双击 setup_offline.bat
     - 后端依赖从 wheelhouse 离线安装（无需联网）
     - 前端已预构建，跳过 npm install / build
     - 自动初始化数据库，创建管理员 admin / Admin@123456
     - 若「源数据」目录中放有 Excel，会自动导入该文件作为初始数据
  4. 如需局域网访问，在管理员 PowerShell 执行：
     netsh advfirewall firewall add rule name="MPS-8000" dir=in action=allow protocol=TCP localport=8000

三、启动
  双击 start.bat
    - 服务在后台静默运行，不会弹出黑色命令行窗口
    - 若服务尚未启动会自动拉起，就绪后自动打开浏览器
    - 日志写入 backend\data\server.log
  本机访问：http://127.0.0.1:8000
  局域网访问：http://<服务器IP>:8000

  如需开机自动启动：双击 install_autostart.bat（当前用户登录后自动后台运行，
  日志写入 backend\data\server.log）；取消则双击 uninstall_autostart.bat。
  注意：它跟随 Windows 账号登录启动，适合服务器设置了自动登录的场景。

四、默认账号
  管理员：admin / Admin@123456（首次登录强制修改密码）

五、升级与数据备份
  - 升级前请先在系统设置页手动创建一次备份
  - 升级包解压后，保留 backend\data\ 目录即可保留历史数据
  - 定时备份可在「系统设置 → 备份管理」页配置

六、目录结构
  backend\        后端代码与模板
  backend\data\   SQLite 数据库、备份、导出、日志（运行时生成）
  frontend\dist\  前端构建产物
  wheelhouse\     后端离线依赖（pip --no-index --find-links wheelhouse）
  源数据\         放置最新 Excel（部署时自动导入，仅首次部署生效）
  环境安装\       Python / Node.js 安装包
  setup_offline.bat  离线安装脚本
  start.bat         启动脚本

七、常见问题
  Q: 登录时显示「跨站请求已拒绝」？
  A: 浏览器缓存，Ctrl+F5 强制刷新即可；若仍不行，确认用同一 Host 访问（不要一会儿 localhost 一会儿 127.0.0.1）

  Q: 浏览器打开显示「无法访问此页面」？
  A: 后端服务没运行，双击 start.bat 启动；如果 start.bat 提示「服务已在运行」但仍打不开，请检查防火墙 8000 端口

  Q: 前端需要重新构建？
  A: 通常不需要；若升级了前端源码，在开发机执行 npm install && npm run build 后把 frontend\dist\ 覆盖到部署机即可

"@
[IO.File]::WriteAllText($readmePath, $readme, $utf8)
Write-Host "   部署说明.txt（UTF-8）"

# 压缩
Write-Host ""
Write-Host "[打包] 正在压缩为 zip..." -ForegroundColor Yellow
if (Test-Path $zipPath) { Remove-Item $zipPath -Force }
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory($pkgDir, $zipPath)

$zipMB = [math]::Round((Get-Item $zipPath).Length / 1MB, 2)
Write-Host ""
Write-Host "=== 打包完成 ===" -ForegroundColor Green
Write-Host "  输出文件: $zipPath"
Write-Host "  文件大小: $zipMB MB"
Write-Host "  目录总览:"
Get-ChildItem $pkgDir | ForEach-Object {
  if ($_.PSIsContainer) {
    $subCount = (Get-ChildItem $_.FullName -Recurse -File | Measure-Object).Count
    $subSize = [math]::Round((Get-ChildItem $_.FullName -Recurse -File | Measure-Object Length -Sum).Sum / 1MB, 1)
    Write-Host ("    {0,-22}  {1,5} 文件  {2,6} MB" -f $_.Name, $subCount, $subSize)
  } else {
    Write-Host ("    {0,-22}  {1,6} KB" -f $_.Name, [math]::Round($_.Length/1KB,1))
  }
}
