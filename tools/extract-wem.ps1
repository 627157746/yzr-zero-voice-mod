# 提取并解码战斗语音 wem（试听用）
# 用法：pwsh tools\extract-wem.ps1 -Event SFX_Combat_VO_Hun_Break [-Decode]
param(
    [string[]]$Event = @(),
    [switch]$Decode
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\env.ps1')

$root = Split-Path $PSScriptRoot -Parent
$exe = Join-Path $PSScriptRoot 'PbzExtract\bin\Release\net10.0\PbzExtract.exe'
$vgm = Join-Path $PSScriptRoot 'vgmstream\vgmstream-cli.exe'
$eventDir = 'ProjectPBZ/Content/Wwise/Events/VO/Int/Hun/Battle'

if (-not (Test-Path $exe)) { throw "缺 PbzExtract：先跑 tools\build-extract.ps1" }

# 不指定时从仓库内的原版事件定义读取名称。
if ($Event.Count -eq 0) {
    $Event = Get-ChildItem (Join-Path $root 'work\metadata\events') -Filter '*.json' |
        ForEach-Object { $_.BaseName } | Sort-Object
    if ($Event.Count -eq 0) { throw "请检查 work\metadata\events 下的事件定义" }
}

foreach ($name in $Event) {
    $outDir = Join-Path $root "work\wem\$name"
    Write-Host "== $name"
    $r = & $exe wem "$eventDir/$name" --out $outDir 2>&1
    if ($LASTEXITCODE -ne 0) {
        # 该事件的媒体在 VO_CN 共享库里，不在自己的 ubulk（实测 42 个事件里有 29 个如此）
        Write-Host "   跳过：无自有 ubulk（媒体引用 VO_CN 共享库）"
        continue
    }
    $r | Select-Object -Last 1

    if (-not $Decode) { continue }
    if (-not (Test-Path $vgm)) { throw "缺 vgmstream-cli：$vgm（从 github.com/vgmstream/vgmstream releases 解压到 tools\vgmstream）" }
    if (-not (Test-Path $outDir)) { continue }
    Get-ChildItem $outDir -Filter '*.wem' | ForEach-Object {
        $wav = Join-Path $outDir ($_.BaseName + '.wav')
        & $vgm -o $wav $_.FullName 2>&1 | Select-String 'total samples|encoding:' | ForEach-Object { "    $($_.Line.Trim())" }
    }
}

Write-Host "完成 -> work\wem"
