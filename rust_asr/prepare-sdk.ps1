$ErrorActionPreference='Stop'
$p=$PSScriptRoot
$version='10.0.26100.7463'
$package="microsoft.windows.sdk.cpp.x64"
$dst=Join-Path $p '.build-sdk'
New-Item -ItemType Directory -Force -Path $dst|Out-Null
$zip=Join-Path $dst 'sdk.nupkg'
$uri="https://api.nuget.org/v3-flatcontainer/$package/$version/$package.$version.nupkg"
if(!(Test-Path -LiteralPath $zip)){
  Invoke-WebRequest -Uri $uri -OutFile $zip -TimeoutSec 120
}
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zf=[IO.Compression.ZipFile]::OpenRead($zip)
try {
  $all=@($zf.Entries|Where-Object {$_.FullName -match '(^|/)(um|ucrt)/x64/[^/]+\.lib$' -or $_.FullName -match '(^|/)(um|ucrt)/[^/]+\.lib$'})
  if(!$all){ $zf.Entries|Where-Object {$_.FullName -like '*kernel32.lib'}|Select FullName; throw 'No x64 um/ucrt library paths matched' }
  foreach($e in $all){
    $kind=if($e.FullName -match '(^|/)ucrt/'){ 'ucrt' }else{'um'}
    $path=Join-Path (Join-Path $dst $kind) $e.Name
    New-Item -ItemType Directory -Path (Split-Path -Parent $path) -Force|Out-Null
    [IO.Compression.ZipFileExtensions]::ExtractToFile($e,$path,$true)
  }
} finally {$zf.Dispose()}
Get-FileHash -LiteralPath $zip -Algorithm SHA256 | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $dst 'sha256.json') -Encoding UTF8
Get-Item -LiteralPath (Join-Path $dst 'um\kernel32.lib'),(Join-Path $dst 'ucrt\ucrt.lib')|Select Name,Length
