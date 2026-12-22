import io
import os
import re
import socket
import zipfile
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import quote

from .derived import folder_path_value
from .models import get_settings


def _norm(p: str) -> str:
    return os.path.normpath(p).rstrip("\\/").lower()


def _space_key(text: str) -> str:
    """空白归一化：连续空白压成一个空格并去首尾，用于忽略空格数量差异做比对。"""
    return re.sub(r"\s+", " ", text).strip().lower()


def _nospace_key(text: str) -> str:
    """去掉全部空白并小写，用于「无空格/单空格/双空格」这类更宽松的比对。"""
    return re.sub(r"\s+", "", text).lower()


def resolve_folder(path: str) -> str:
    """把路径解析成磁盘上真实存在的目录名。

    Windows 不认近似路径：项目编号与项目名称之间少一个空格就打不开。
    这里在同级目录中按空白归一化（必要时退化为完全去掉空白）匹配真实名称，
    匹配成功返回真实大小写与空格的完整路径，失败则原样返回。
    """
    if not path:
        return path
    if os.path.isdir(path):
        return path
    trimmed = path.rstrip("\\/")
    parent, leaf = os.path.split(trimmed)
    if not parent or not leaf or not os.path.isdir(parent):
        return path
    try:
        entries = os.listdir(parent)
    except OSError:
        return path
    key = _space_key(leaf)
    for entry in entries:
        if _space_key(entry) == key:
            return os.path.join(parent, entry)
    flat = _nospace_key(leaf)
    for entry in entries:
        if _nospace_key(entry) == flat:
            return os.path.join(parent, entry)
    return path


def fix_unc_root(path: str, unc_root: str) -> str:
    """若 path 是 UNC 且根与 settings.unc_root 不同，替换根为 unc_root。非 UNC 原样返回。

    UNC 格式 \\server\share[\\sub...]：本函数把旧 path 的 server+share 前缀替换成 unc_root 的 server+share 前缀，
    path 中原有的更深子路径完整保留。已匹配则直接 normpath，不重复替换。
    """
    if not path or not path.startswith("\\\\") or not unc_root:
        return path
    unc_root = unc_root.rstrip("\\/")
    path = path.rstrip("\\/")
    npath = _norm(path)
    nroot = _norm(unc_root)
    # 已匹配直接返回
    if npath == nroot or npath.startswith(nroot + "\\"):
        return os.path.normpath(path)

    # 解析 UNC
    old_parts = path.split("\\")  # ['', '', old_server, old_share, ...]
    new_parts = unc_root.split("\\")
    if len(old_parts) < 4 or len(new_parts) < 4:
        # 不符合 UNC server+share 结构，原样返回
        return os.path.normpath(path)

    # 取 unc_root 的 server + share 作为新根前缀
    new_server_share = "\\".join(new_parts[2:4])  # 例如 "192.168.1.24\1、市场部共享"
    old_server_share = "\\".join(old_parts[2:4])

    # 如果 server+share 本身就是新的，但更深一级才不同，也直接返回
    if _norm(old_server_share) == _norm(new_server_share):
        return os.path.normpath(path)

    # 在旧路径里找到 old_server_share 的起始位置，把它换成 new_server_share
    # 然后 unc_root 里可能还带了更深一级（比如 \\X\Y\2、项目资料），也要一并替换
    # 所以更稳的方法：取 unc_root 中 server+share 之后的部分（如果有），和旧路径对比，
    # 把旧路径里能匹配 unc_root 后半段的部分也替换掉

    # unc_root 里 server+share 之后可能有更深路径（比如 \\server\share\2、项目资料）
    new_deeper = "\\".join(new_parts[4:])  # 可能是 "2、项目资料" 或空
    old_parts_after_share = old_parts[4:]  # 旧路径 share 之后的所有段

    # 把旧路径里 能和 unc_root 后半段开头匹配 的部分替换掉
    idx = 0
    if new_deeper:
        new_deeper_parts = new_deeper.split("\\")
        while idx < len(old_parts_after_share) and idx < len(new_deeper_parts) \
                and _norm(old_parts_after_share[idx]) == _norm(new_deeper_parts[idx]):
            idx += 1

    # 替换后：\\new_server_share\...（unc_root 里 server+share+更深部分） + 旧路径剩余未匹配部分
    remaining = "\\".join(old_parts_after_share[idx:])
    fixed = unc_root + ("\\" + remaining if remaining else "")
    return os.path.normpath(fixed)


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
    """项目资料路径：优先使用「打开项目资料」字段（自动修正 UNC 根），留空则按 根目录+年份+编号(8位)+两个空格+名称 组合。

    返回值会按磁盘真实目录名做空白归一化校正，兼容编号与名称间 1 个或多个空格的差异。
    """
    explicit = str(row.get("c_i") or "").strip()
    unc_root = (settings.get("unc_root") or "").rstrip("\\/")
    if explicit:
        fixed = fix_unc_root(explicit, unc_root) if unc_root else os.path.normpath(explicit)
        return resolve_folder(fixed)
    return resolve_folder(folder_path_value(row.get("c_a"), row.get("c_d"), settings))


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
Dim url, p, root, shell, fso, parent, idx, parentOk, real
If WScript.Arguments.Count < 1 Then WScript.Quit
url = WScript.Arguments(0)
p = url
If InStr(p, "path=") > 0 Then p = Mid(p, InStr(p, "path=") + 5)
p = UrlDecode(p)
On Error Resume Next
Set shell = CreateObject("WScript.Shell")
root = shell.RegRead("HKCU\Software\MarketProjectSystem\AllowedRoot")
On Error GoTo 0
If root = "" Then
  MsgBox "请先在系统页面下载并安装「打开助手」，否则无法验证路径。" & vbCrLf & vbCrLf & _
        "当前要打开的路径：" & vbCrLf & p, 16, "项目资料"
  WScript.Quit
End If
If LCase(Left(p, Len(root))) <> LCase(root) Then
  MsgBox "路径不在允许范围内：" & vbCrLf & p, 16, "项目资料"
  WScript.Quit
End If
Set fso = CreateObject("Scripting.FileSystemObject")
' 编号与名称之间的空格数量可能不一致，先按空白归一化找真实目录名
If Not fso.FolderExists(p) Then
  real = ResolveFolder(p)
  If real <> "" Then p = real
End If
If Not fso.FolderExists(p) Then
  ' 尝试访问上级目录，如果上级也访问不到 → 网络/凭据问题
  parent = p
  idx = InStrRev(parent, "\")
  If idx > 3 Then parent = Left(parent, idx - 1)
  On Error Resume Next
  parentOk = fso.FolderExists(parent)
  On Error GoTo 0
  If Not parentOk Then
    MsgBox "无法访问共享盘，请检查：" & vbCrLf & vbCrLf & _
           "1. 确认当前电脑与服务器（" & root & "）在同一局域网" & vbCrLf & _
           "2. 在资源管理器地址栏手动输入以下路径按回车：" & vbCrLf & _
           "   " & root & vbCrLf & _
           "3. 如弹出账号密码框，请输入共享盘权限账号并勾选「记住我的凭据」" & vbCrLf & _
           "4. 成功访问一次后再回到系统页面点击「资料」" & vbCrLf & vbCrLf & _
           "当前要打开的完整路径：" & vbCrLf & p, 48, "项目资料"
  Else
    MsgBox "目标文件夹不存在：" & vbCrLf & p & vbCrLf & vbCrLf & _
           "共享盘可访问，但该项目资料文件夹尚未创建或名称不符。" & vbCrLf & _
           "请确认项目编号和名称是否正确。", 48, "项目资料"
  End If
  WScript.Quit
End If
Set shell = CreateObject("Shell.Application")
shell.Explore p

Function SpaceKey(s)
  ' 连续空白压成一个空格、去首尾、转小写，用于忽略空格数量差异
  Dim i, ch, out, prev
  out = ""
  prev = False
  For i = 1 To Len(s)
    ch = Mid(s, i, 1)
    If ch = " " Or ch = vbTab Then
      If Not prev Then out = out & " "
      prev = True
    Else
      out = out & LCase(ch)
      prev = False
    End If
  Next
  SpaceKey = Trim(out)
End Function

Function FlatKey(s)
  ' 去掉全部空白并小写，最宽松的比对
  Dim i, ch, out
  out = ""
  For i = 1 To Len(s)
    ch = Mid(s, i, 1)
    If ch <> " " And ch <> vbTab Then out = out & LCase(ch)
  Next
  FlatKey = out
End Function

Function ResolveFolder(p)
  ' 在上级目录中按空白归一化匹配真实子目录名，返回完整路径；找不到返回空串
  Dim idx, parent, leaf, f, sub_
  ResolveFolder = ""
  idx = InStrRev(p, "\")
  If idx <= 3 Then Exit Function
  parent = Left(p, idx - 1)
  leaf = Mid(p, idx + 1)
  On Error Resume Next
  Set f = fso.GetFolder(parent)
  If Err.Number <> 0 Then Err.Clear : Exit Function
  For Each sub_ In f.SubFolders
    If SpaceKey(sub_.Name) = SpaceKey(leaf) Then
      ResolveFolder = parent & "\" & sub_.Name
      Err.Clear
      Exit Function
    End If
  Next
  For Each sub_ In f.SubFolders
    If FlatKey(sub_.Name) = FlatKey(leaf) Then
      ResolveFolder = parent & "\" & sub_.Name
      Err.Clear
      Exit Function
    End If
  Next
  Err.Clear
End Function

Function UrlDecode(s)
  ' 纯 VBScript 的 UTF-8 百分号解码，不依赖 ADODB.Stream
  Dim i, ch, n, b, out, cp, b1, b2, b3
  Dim bytes()
  ReDim bytes(Len(s))
  n = 0
  i = 1
  Do While i <= Len(s)
    ch = Mid(s, i, 1)
    If ch = "%" And i + 2 <= Len(s) Then
      On Error Resume Next
      b = CByte("&H" & Mid(s, i + 1, 2))
      If Err.Number <> 0 Then b = 0 : Err.Clear
      On Error GoTo 0
      bytes(n) = b
      n = n + 1
      i = i + 3
    ElseIf ch = "+" Then
      bytes(n) = 32
      n = n + 1
      i = i + 1
    Else
      bytes(n) = AscW(ch) And &HFF
      n = n + 1
      i = i + 1
    End If
  Loop
  out = ""
  i = 0
  Do While i < n
    b = bytes(i)
    If b < &H80 Then
      out = out & ChrW(b)
      i = i + 1
    ElseIf (b And &HE0) = &HC0 And i + 1 < n Then
      out = out & ChrW(((b And &H1F) * 64) + (bytes(i + 1) And &H3F))
      i = i + 2
    ElseIf (b And &HF0) = &HE0 And i + 2 < n Then
      out = out & ChrW(((b And &HF) * 4096) + ((bytes(i + 1) And &H3F) * 64) + (bytes(i + 2) And &H3F))
      i = i + 3
    ElseIf (b And &HF8) = &HF0 And i + 3 < n Then
      cp = ((b And &H7) * 262144) + ((bytes(i + 1) And &H3F) * 4096) + ((bytes(i + 2) And &H3F) * 64) + (bytes(i + 3) And &H3F)
      cp = cp - 65536
      out = out & ChrW(&HD800 + Int(cp / 1024)) & ChrW(&HDC00 + (cp Mod 1024))
      i = i + 4
    Else
      i = i + 1
    End If
  Loop
  UrlDecode = out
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
