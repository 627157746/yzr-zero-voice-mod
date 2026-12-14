# 编译 PbzExtract（读游戏 IoStore 原始字节 + 切 wem）
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\env.ps1')

$proj = Join-Path $PSScriptRoot 'PbzExtract\PbzExtract.csproj'
if (-not (Test-Path $PbzCUE4Parse)) { throw "缺 CUE4Parse 源码：$PbzCUE4Parse" }

$env:PBZ_CUE4PARSE = $PbzCUE4Parse
& $PbzDotnet build $proj -c Release -v q --nologo -p:CUE4PARSE_SKIP_NATIVE=true "-p:CustomAfterMicrosoftCommonTargets=$PSScriptRoot\PbzExtract\CueDependencies.targets"
if ($LASTEXITCODE -ne 0) { throw "编译失败" }
Write-Host "OK -> tools\PbzExtract\bin\Release\net10.0\PbzExtract.exe"
