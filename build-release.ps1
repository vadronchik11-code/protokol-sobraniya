param([string]$Python = ".venv\Scripts\python.exe", [string]$ISCC = "ISCC.exe")
$ErrorActionPreference="Stop"
Set-Location -LiteralPath $PSScriptRoot
foreach($r in (Get-Content rust_asr\bin-sha256.json -Raw | ConvertFrom-Json)) {
    $file=Join-Path "rust_asr\bin" $r.file
    if((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant() -ne $r.sha256){throw "SHA256 mismatch: $file"}
}
& $Python -m PyInstaller --noconfirm --clean build.spec
if($LASTEXITCODE){throw "PyInstaller failed"}
$app=(Get-ChildItem dist -Directory | Where-Object { Test-Path (Join-Path $_.FullName ($_.Name+".exe")) })
if(@($app).Count -ne 1){throw "Expected exactly one app bundle"}
New-Item -ItemType Directory -Force (Join-Path $app.FullName "rust_asr\bin")|Out-Null
Copy-Item -Path "rust_asr\bin\*" -Destination (Join-Path $app.FullName "rust_asr\bin") -Recurse -Force
Copy-Item -LiteralPath "third-party-licenses" -Destination $app.FullName -Recurse -Force
& (Join-Path $app.FullName "rust_asr\bin\rust-asr.exe") --probe
if($LASTEXITCODE){throw "Rust probe failed"}
& $ISCC installer.iss
if($LASTEXITCODE){throw "Installer failed"}
