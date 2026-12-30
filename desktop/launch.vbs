' DotsEngine desktop launcher (no console window)
' Double-click to launch, or drag and drop an audio file onto this script.
Option Explicit

Dim fso, shell, desktopDir, pythonw, mainPy, cmd, i

Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

desktopDir = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = fso.BuildPath(desktopDir, ".venv\Scripts\pythonw.exe")
mainPy = fso.BuildPath(desktopDir, "main.py")

If Not fso.FileExists(pythonw) Then
    MsgBox "DotsEngine Python environment was not found:" & vbCrLf & _
           pythonw & vbCrLf & vbCrLf & _
           "Please follow the Setup steps in desktop\README.txt.", _
           vbCritical, "DotsEngine Launcher"
    WScript.Quit 1
End If

If Not fso.FileExists(mainPy) Then
    MsgBox "DotsEngine entry point was not found:" & vbCrLf & _
           mainPy & vbCrLf & vbCrLf & _
           "Please check your repository checkout or see desktop\README.txt.", _
           vbCritical, "DotsEngine Launcher"
    WScript.Quit 1
End If

Function QuoteArg(value)
    QuoteArg = """" & Replace(CStr(value), """", "\""") & """"
End Function

cmd = QuoteArg(pythonw) & " " & QuoteArg(mainPy)
For i = 0 To WScript.Arguments.Count - 1
    cmd = cmd & " " & QuoteArg(WScript.Arguments(i))
Next

shell.CurrentDirectory = desktopDir
shell.Run cmd, 0, False
