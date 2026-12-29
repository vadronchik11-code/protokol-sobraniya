$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
$vs=$env:AUTOPROTOCOL_MSVC
if(!$vs){throw 'Set AUTOPROTOCOL_MSVC to your MSVC version directory'}
$sdk=Join-Path $PSScriptRoot '.build-sdk'
$bin=Join-Path $vs 'bin\Hostx64\x64'
$link=Join-Path $bin 'link.exe'
if(!(Test-Path -LiteralPath $link)){throw 'Missing MSVC linker'}
if(!(Test-Path -LiteralPath (Join-Path $sdk 'um\kernel32.lib'))){throw 'Missing SDK imports'}
$env:PATH=$bin+';'+$env:PATH
$env:LIB=@((Join-Path $vs 'lib\x64'),(Join-Path $sdk 'ucrt'),(Join-Path $sdk 'um')) -join ';'
$env:INCLUDE=@((Join-Path $vs 'include'),(Join-Path $sdk 'include\ucrt'),(Join-Path $sdk 'include\um'),(Join-Path $sdk 'include\shared'),(Join-Path $sdk 'include\winrt')) -join ';'
$env:CARGO_HOME=Join-Path $PSScriptRoot '.cargo-local'
$env:CARGO_TARGET_X86_64_PC_WINDOWS_MSVC_LINKER=$link
$env:CC=(Join-Path $bin 'cl.exe')
$env:CXX=$env:CC
$env:AR=Join-Path $bin 'lib.exe'
$env:SHERPA_ONNX_ARCHIVE_DIR=Join-Path $PSScriptRoot '.native-archives'
$env:CARGO_BUILD_JOBS='4'
& cargo.exe build --release --locked --offline 2>&1 | Tee-Object -FilePath 'build.log'
if($LASTEXITCODE -ne 0){exit $LASTEXITCODE}
