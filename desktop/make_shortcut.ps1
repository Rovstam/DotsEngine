param(
    [string]$OutDir = "",
    [switch]$Desktop,
    [string]$Model = "",
    [string]$Name = "DotsEngine"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$AllowedModels = @(
    "deformer_s",
    "deformer_m",
    "deformer_paper",
    "deformer_paper_adv",
    "htdemucs",
    "htdemucs_6s"
)

$DesktopDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent $DesktopDir
$PythonW = Join-Path $DesktopDir ".venv\Scripts\pythonw.exe"
$MainPy = Join-Path $DesktopDir "main.py"

if (-not (Test-Path -LiteralPath $PythonW)) {
    throw "Python executable not found: $PythonW. Run the setup steps in desktop\README.txt first."
}

if (-not (Test-Path -LiteralPath $MainPy)) {
    throw "Entry point not found: $MainPy."
}

if ($Model -ne "") {
    if ($AllowedModels -notcontains $Model) {
        $validList = $AllowedModels -join ", "
        throw "Invalid model '$Model'. Allowed values: $validList"
    }
    $ArgsStr = """$MainPy"" --model $Model"
} else {
    $ArgsStr = """$MainPy"""
}

if ($Desktop) {
    $TargetDir = [Environment]::GetFolderPath("Desktop")
} elseif ($OutDir -ne "") {
    $TargetDir = $OutDir
    if (-not (Test-Path -LiteralPath $TargetDir)) {
        New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null
    }
} else {
    $TargetDir = $RepoRoot
}

$ShortcutPath = Join-Path $TargetDir "$Name.lnk"

$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $PythonW
$Shortcut.Arguments = $ArgsStr
$Shortcut.WorkingDirectory = $DesktopDir
$Shortcut.Description = "DotsEngine Desktop Stem Player"
$Shortcut.Save()

Write-Output $ShortcutPath
