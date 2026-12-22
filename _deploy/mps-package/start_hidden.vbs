' 市场部项目信息管理系统 - 后台启动服务（隐藏命令行窗口）
' 由 start.bat 以 "open" 参数调用；开机自启动以无参数调用（不自动打开浏览器）
Option Explicit

Dim fso, sh, base, openBrowser, i, ready
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
base = fso.GetParentFolderName(WScript.ScriptFullName)

openBrowser = False
If WScript.Arguments.Count > 0 Then
  If LCase(WScript.Arguments(0)) = "open" Then openBrowser = True
End If

ready = PortListening()
If Not ready Then
  If Not fso.FolderExists(base & "\backend\data") Then fso.CreateFolder base & "\backend\data"
  sh.CurrentDirectory = base & "\backend"
  sh.Run "cmd /c python run.py >> ""data\server.log"" 2>&1", 0, False
  For i = 1 To 120
    WScript.Sleep 500
    If PortListening() Then
      ready = True
      Exit For
    End If
  Next
End If

If openBrowser Then
  If ready Then
    sh.Run "http://127.0.0.1:8000", 1, False
  Else
    MsgBox "服务启动失败：60 秒内未检测到 8000 端口。" & vbCrLf & vbCrLf & _
           "请确认已安装 Python 3.9+ 并运行过 setup_offline.bat，" & vbCrLf & _
           "详细错误请查看 backend\data\server.log。", 16, "市场部项目信息管理系统"
  End If
End If

' 通过 netstat 判断 8000 端口是否已在监听（窗口隐藏，不闪黑框）
Function PortListening()
  Dim rc
  rc = sh.Run("cmd /c netstat -ano | findstr ""LISTENING"" | findstr "":8000"" >nul 2>&1", 0, True)
  PortListening = (rc = 0)
End Function
