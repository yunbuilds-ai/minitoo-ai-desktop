param(
    [string]$Python = 'python',
    [string]$Output = (Join-Path $PSScriptRoot 'dist'),
    [switch]$UsePreparedEnvironment
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$Output = [IO.Path]::GetFullPath($Output)
@'
import struct
import sys
import tkinter

assert sys.platform == "win32" and sys.version_info[:3] == (3, 12, 10) and struct.calcsize("P") == 8
assert tkinter.Tcl().eval("info patchlevel") == "8.6.15"
'@ | & $Python -
if ($LASTEXITCODE -ne 0) { throw 'Build requires Windows x64 CPython 3.12.10 with Tcl 8.6.15' }
if (-not $UsePreparedEnvironment) {
    & $Python -m venv (Join-Path $Output 'build-env')
    if ($LASTEXITCODE -ne 0) { throw 'Virtual environment setup failed' }
    $Python = Join-Path $Output 'build-env\Scripts\python.exe'
    & $Python -m pip install --disable-pip-version-check -r requirements-build.txt
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed' }
}
$versionRoot = Join-Path $Output 'bundle'
$build = Join-Path $Output 'build'
New-Item -ItemType Directory -Force -Path $build,$versionRoot | Out-Null
$env:PYINSTALLER_CONFIG_DIR = Join-Path $Output 'pyinstaller-cache'
$flags = @('--onedir','--noconsole','--noconfirm','--clean','--noupx','--name','MiniToo-Desktop-Companion',
           '--distpath',$versionRoot,'--workpath',$build,'--specpath',$build,
           '--exclude-module','unittest','--exclude-module','test','desktop.py')
& $Python -m PyInstaller @flags
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed' }
$bundle = Join-Path $versionRoot 'MiniToo-Desktop-Companion'
$internal = Join-Path $bundle '_internal'
# Windows 11 ships the Universal CRT and API-set forwarders as OS components.
# Keep the redistributable Visual C++ runtime, and use the OS copies of these.
Get-ChildItem -LiteralPath $internal -File | Where-Object {
    $_.Name -eq 'ucrtbase.dll' -or $_.Name -like 'api-ms-win-*.dll'
} | ForEach-Object { Remove-Item -LiteralPath $_.FullName }
foreach ($file in @('LICENSE','THIRD_PARTY_NOTICES.md','README.md','README.zh-CN.md','CHANGELOG.md',
                   'SECURITY.md','CONTRIBUTING.md')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination $bundle -Force
}
$docs = New-Item -ItemType Directory -Path (Join-Path $bundle 'docs') -Force
foreach ($file in @('demo.png','validation.md','validation.zh-CN.md','known-limitations.md')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot "docs\$file") -Destination $docs.FullName
}
& $Python -B (Join-Path $PSScriptRoot 'tools\collect_notices.py') $bundle
if ($LASTEXITCODE -ne 0) { throw 'Third-party notice collection failed' }
$name = 'MiniToo-Desktop-Companion-v1.0.0-RC2-Windows-x64.zip'
Compress-Archive -LiteralPath $bundle -DestinationPath (Join-Path $Output $name) -CompressionLevel Optimal -Force
$hash = (Get-FileHash -LiteralPath (Join-Path $Output $name) -Algorithm SHA256).Hash.ToLower()
"$hash  $name" | Set-Content -LiteralPath (Join-Path $Output "$name.sha256") -Encoding ascii
