' Hidden launcher for MCP server + ngrok tunnel (auto-start at logon)
' Sets MCP_NO_PAUSE=1 so start_all.ps1 does not wait for Enter
Set fso = CreateObject("Scripting.FileSystemObject")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
Set sh = CreateObject("WScript.Shell")
sh.Environment("Process")("MCP_NO_PAUSE") = "1"
sh.Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & dir & "\start_all.ps1""", 0, False
