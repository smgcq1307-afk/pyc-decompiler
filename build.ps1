$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$WorkspaceRoot = Split-Path -Parent $ProjectRoot
$Python = Join-Path $WorkspaceRoot ".venv\Scripts\python.exe"
$Entry = Join-Path $ProjectRoot "pyc_drop_decompiler.py"
$Pycdc = Join-Path $ProjectRoot "bin\pycdc.exe"

if (-not (Test-Path $Python)) {
    py -3.12 -m venv (Join-Path $WorkspaceRoot ".venv")
}

& $Python -m pip install --upgrade pip
& $Python -m pip install pyinstaller decompyle3 uncompyle6

if (-not (Test-Path $Pycdc)) {
    throw "Missing $Pycdc. Build or copy pycdc.exe before packaging."
}

$ExeName = "pyc" + [char]0x53cd + [char]0x7f16 + [char]0x8bd1 + [char]0x5668

& $Python -m PyInstaller `
    --clean `
    --onefile `
    --windowed `
    --name $ExeName `
    --add-binary "$Pycdc;." `
    --hidden-import "decompyle3.main" `
    --hidden-import "uncompyle6.main" `
    --collect-submodules "decompyle3" `
    --collect-submodules "uncompyle6" `
    --collect-submodules "xdis" `
    --distpath (Join-Path $ProjectRoot "dist") `
    --workpath (Join-Path $ProjectRoot "build") `
    --specpath $ProjectRoot `
    $Entry

Write-Host "Built:" (Join-Path $ProjectRoot "dist\$ExeName.exe")
