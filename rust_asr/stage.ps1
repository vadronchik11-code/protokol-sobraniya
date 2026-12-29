$ErrorActionPreference='Stop'
$p=$PSScriptRoot;$release=Join-Path $p 'target\release';$bin=Join-Path $p 'bin'
$names=@('rust-asr.exe','onnxruntime.dll','onnxruntime_providers_shared.dll','sherpa-onnx-c-api.dll','sherpa-onnx-cxx-api.dll')
foreach($n in $names){if(!(Test-Path -LiteralPath (Join-Path $release $n))){throw "Missing built runtime $n"}}
New-Item -ItemType Directory -Force -Path $bin | Out-Null
foreach($n in $names){Copy-Item -LiteralPath (Join-Path $release $n) -Destination (Join-Path $bin $n) -Force}
$hashes=foreach($n in $names){$f=Join-Path $bin $n;$s=Get-FileHash -LiteralPath $f -Algorithm SHA256; @{file=$n;bytes=(Get-Item -LiteralPath $f).Length;sha256=$s.Hash.ToLowerInvariant()}}
@($hashes)|ConvertTo-Json|Set-Content -LiteralPath (Join-Path $p 'bin-sha256.json') -Encoding UTF8
$reg=Join-Path $p '.cargo-local\registry\src'
$sub=(Get-ChildItem -LiteralPath $reg -Directory|Select -First 1).FullName
Copy-Item -LiteralPath (Join-Path $sub 'sherpa-onnx-1.13.8\LICENSE') -Destination (Join-Path $bin 'LICENSE-sherpa-onnx.txt') -Force
& (Join-Path $bin 'rust-asr.exe') --probe
if($LASTEXITCODE -ne 0){exit $LASTEXITCODE}
