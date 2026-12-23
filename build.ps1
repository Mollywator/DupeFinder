# Builds dist\DupeFinder.exe — a single file that runs without Python.
# plus its SHA-256 checksum in dist\DupeFinder.exe.sha256.
# Usage: pwsh ./build.ps1   (CI runs the same script for releases)
# For the exact release versions first: pip install -c constraints-release.txt -e ".[dev]"
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

python -m PyInstaller `
    --noconfirm --clean --onefile --windowed `
    --name DupeFinder `
    --icon src/dupefinder/icon.ico `
    --paths src `
    --add-data "src/dupefinder/icon.ico;dupefinder" `
    --collect-data customtkinter `
    --collect-all pillow_heif `
    --exclude-module pytest `
    DupeFinder.pyw
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }

$exe = Get-Item dist/DupeFinder.exe
$hash = (Get-FileHash $exe -Algorithm SHA256).Hash.ToLower()
Set-Content -Path "$exe.sha256" -Value "$hash  DupeFinder.exe" -Encoding ascii
"Built {0} ({1:N1} MB)" -f $exe.FullName, ($exe.Length / 1MB)
"SHA-256 $hash"
