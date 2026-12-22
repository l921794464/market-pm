import io
import os
import socket
import zipfile
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import quote

from .models import get_settings


def _norm(p: str) -> str:
    return os.path.normpath(p).rstrip("\\/").lower()


def allowed_roots(settings: Dict[str, str]):
    raw = settings.get("allowed_roots") or settings.get("unc_root") or ""
    return [r.strip() for r in raw.replace(";", "\n").splitlines() if r.strip()]


def is_allowed(path: str, settings: Dict[str, str]) -> bool:
    target = _norm(path)
    for root in allowed_roots(settings):
        r = _norm(root)
        if target == r or target.startswith(r + "\\"):
            return True
    return False


def project_folder(row: Dict[str, Any], settings: Dict[str, str]) -> str:
    override = row.get("folder_path")
    if override:
        return os.path.normpath(override)
    code = str(row.get("c_a") or "")
    name = str(row.get("c_d") or "")
    year = code[4:8] if len(code) >= 8 else ""
    short = code[4:12] if len(code) >= 12 else code[4:]
    rel = f"{year}年项目资料\\{short}  {name}"
    root = (settings.get("unc_root") or "").rstrip("\\/")
    return os.path.normpath(root + "\\" + rel)


def open_in_explorer(path: str):
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    os.startfile(path)  # noqa: S606 - Windows only


def server_addresses():
    """本机的回环地址与网卡地址，用于判断请求是否来自服务器本机。"""
    addrs = {"127.0.0.1", "::1", "localhost"}
    try:
        for item in socket.getaddrinfo(socket.gethostname(), None):
            addrs.add(str(item[4][0]).lower())
    except Exception:
        pass
    return addrs


def shortcut_bytes(path: str) -> bytes:
    url = "file:///" + path.replace("\\", "/")
    content = "[InternetShortcut]\r\nURL=" + url + "\r\nIconFile=%SystemRoot%\\explorer.exe\r\nIconIndex=0\r\n"
    return content.encode("utf-8-sig")


def protocol_url(path: str) -> str:
    return "projectfolder://open?path=" + quote(path, safe="")


VBS = r'''Option Explicit
Dim url, p, root, shell, fso
If WScript.Arguments.Count < 1 Then WScript.Quit
url = WScript.Arguments(0)
p = url
If InStr(p, "path=") > 0 Then p = Mid(p, InStr(p, "path=") + 5)
p = UrlDecode(p)
On Error Resume Next
Set shell = CreateObject("WScript.Shell")
root = shell.RegRead("HKCU\Software\MarketProjectSystem\AllowedRoot")
On Error GoTo 0
If root = "" Then root = "\\User-20200904ic\1、市场部共享\2、项目资料"
If LCase(Left(p, Len(root))) <> LCase(root) Then
  MsgBox "路径不在允许范围内：" & vbCrLf & p, 16, "项目资料"
  WScript.Quit
End If
Set fso = CreateObject("Scripting.FileSystemObject")
If Not fso.FolderExists(p) Then
  MsgBox "文件夹不存在：" & vbCrLf & p, 48, "项目资料"
  WScript.Quit
End If
Set shell = CreateObject("Shell.Application")
shell.Explore p

Function UrlDecode(s)
  Dim i, ch, n, bytes, st, result
  i = 1
  n = 0
  ReDim bytes(Len(s))
  Do While i <= Len(s)
    ch = Mid(s, i, 1)
    If ch = "%" And i + 2 <= Len(s) Then
      bytes(n) = CByte("&H" & Mid(s, i + 1, 2))
      n = n + 1
      i = i + 3
    Else
      bytes(n) = AscB(ch)
      n = n + 1
      i = i + 1
    End If
  Loop
  UrlDecode = ""
  If n = 0 Then Exit Function
  ReDim Preserve bytes(n - 1)
  On Error Resume Next
  Set st = CreateObject("ADODB.Stream")
  If Err.Number <> 0 Then Exit Function
  st.Type = 1
  st.Open
  st.Write bytes
  st.Position = 0
  st.Type = 2
  st.Charset = "utf-8"
  result = st.ReadText
  st.Close
  If Err.Number = 0 Then UrlDecode = result
  On Error GoTo 0
End Function
'''


def assistant_zip(settings: Dict[str, str]) -> bytes:
    root = (settings.get("unc_root") or "").rstrip("\\/")
    cmd = f'''@echo off
setlocal
set APP=%LOCALAPPDATA%\\MarketProjectSystem
if not exist "%APP%" mkdir "%APP%"
copy /Y "%~dp0open_folder.vbs" "%APP%\\open_folder.vbs" >nul
reg add "HKCU\\Software\\Classes\\projectfolder" /ve /d "URL:Project Folder Protocol" /f >nul
reg add "HKCU\\Software\\Classes\\projectfolder" /v "URL Protocol" /d "" /f >nul
reg add "HKCU\\Software\\Classes\\projectfolder\\DefaultIcon" /ve /d "%SystemRoot%\\explorer.exe" /f >nul
reg add "HKCU\\Software\\Classes\\projectfolder\\shell\\open\\command" /ve /d "wscript.exe \\"%APP%\\open_folder.vbs\\" \\"%%1\\"" /f >nul
reg add "HKCU\\Software\\MarketProjectSystem" /v "AllowedRoot" /d "{root}" /f >nul
echo.
echo 安装完成。回到系统页面点击“资料”即可直接打开文件夹。
pause
'''
    readme = (
        "项目资料一键打开助手\r\n\r\n"
        "1. 双击 install.cmd 完成安装（仅当前用户，无需管理员权限）。\r\n"
        "2. 回到系统页面，点击“资料”，浏览器首次会询问是否打开 ProjectFolder，勾选记住即可。\r\n"
        f"3. 允许打开的根目录：{root}\r\n"
        "4. 如需卸载：删除注册表 HKCU\\Software\\Classes\\projectfolder 与 HKCU\\Software\\MarketProjectSystem。\r\n"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        # bat 用 GBK + CRLF，vbs 用 UTF-16 BOM（Windows 脚本宿主不支持 UTF-8）
        z.writestr("install.cmd", cmd.replace("\r\n", "\n").replace("\n", "\r\n").encode("gbk"))
        z.writestr("open_folder.vbs", VBS.encode("utf-16"))
        z.writestr("使用说明.txt", readme.encode("gbk"))
    return buf.getvalue()
