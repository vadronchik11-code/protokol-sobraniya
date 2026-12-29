$ErrorActionPreference='Stop'
$dst=Join-Path $PSScriptRoot '.build-sdk'
$version='10.0.26100.7463';$package="microsoft.windows.sdk.cpp"
$nupkg=Join-Path $dst 'sdk-common.nupkg'
$uri="https://api.nuget.org/v3-flatcontainer/$package/$version/$package.$version.nupkg"
if(!(Test-Path -LiteralPath $nupkg)){Invoke-WebRequest -Uri $uri -OutFile $nupkg -TimeoutSec 300}
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zf=[IO.Compression.ZipFile]::OpenRead($nupkg)
try {
  $all=@($zf.Entries|Where-Object {$_.FullName -match '^c/include/10.0.26100.0/(ucrt|um|shared|winrt)/.+\.(h|hpp|inl|inc|idl)$' })
  if(!$all){ $zf.Entries|Where-Object {$_.Name -in @('stdio.h','windows.h')}|Select FullName;throw 'No matching headers'}
  foreach($e in $all){
    $relative="include/"+$e.FullName.Substring("c/Include/10.0.26100.0/".Length)
    if($relative.Contains('..')){throw 'unsafe header'}
    $path=Join-Path $dst ($relative.Replace('/',[IO.Path]::DirectorySeparatorChar))
    if(!(Test-Path -LiteralPath (Split-Path -Parent $path))){New-Item -ItemType Directory -Path (Split-Path -Parent $path) -Force|Out-Null}
    [IO.Compression.ZipFileExtensions]::ExtractToFile($e,$path,$true)
  }
} finally {$zf.Dispose()}
Get-FileHash -LiteralPath $nupkg -Algorithm SHA256|ConvertTo-Json|Set-Content -LiteralPath (Join-Path $dst 'common-sha256.json') -Encoding UTF8
Get-Item -LiteralPath (Join-Path $dst 'include\ucrt\stdio.h'),(Join-Path $dst 'include\um\Windows.h')|Select Name,Length
