#requires -Version 5.1
# 从任意目录运行。只诊断，不自动安装、编译、提取资源或发起语音生成请求。
param(
    [ValidateSet('battle','plot','plotbattle')]
    [string]$Type = 'plotbattle',
    [switch]$CheckTTS
)

$root = Split-Path -Parent $PSScriptRoot
$config = Join-Path $root 'env.ps1'
$script:failures = 0
$battle = $Type -ne 'plot'
$plot = $Type -ne 'battle'

function Write-PbzCheck([string]$State, [string]$Detail) {
    if ($State -in '缺失','异常') { $script:failures++ }
    Write-Host "[$State] $Detail"
}

function Test-PbzFile([string]$Path, [string]$Label, [string]$Hint, [string]$Version = '') {
    $item = $null
    if ($Path -and $Path -notmatch '[<>]') {
        $item = Get-Item -LiteralPath $Path -ErrorAction SilentlyContinue
    }
    if (!$item -or $item.PSIsContainer -or !$item.Length) {
        Write-PbzCheck 缺失 "$Label 未找到或为空，请检查 $Hint"
    } elseif ($Version -and $item.VersionInfo.ProductVersion -notmatch $Version) {
        Write-PbzCheck 异常 "$Label 版本 $($item.VersionInfo.ProductVersion) 不匹配，请检查 $Hint"
    } elseif ($Version) {
        Write-PbzCheck 通过 "$Label $($item.VersionInfo.ProductVersion)"
    } else {
        Write-PbzCheck 通过 $Label
    }
}

function Resolve-PbzTool([string]$Value, [string]$Name) {
    if ($Value -and $Value -notmatch '[<>]') {
        $exe = Get-Command -Name $Value -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($exe) { return $exe.Source }
    }
    Write-PbzCheck 缺失 "$Name 未指向可执行文件，请检查 env.ps1 或 PATH"
}

function Test-PbzTts {
    if (!$CheckTTS) {
        Write-PbzCheck 可选 '自选 TTS 请单句试生成。-CheckTTS 仅检查内置示例的端口和配置'
        return
    }
    if ($env:FISH_AUDIO_API_KEY -and $env:FISH_AUDIO_REF_ID) {
        Write-PbzCheck 未验证 '已设置 Fish API Key 和音色 ID，未发起云端请求'
    } else {
        Write-PbzCheck 可选 '使用 Fish 时请设置 FISH_AUDIO_API_KEY 和 FISH_AUDIO_REF_ID'
    }
    $url = $env:VOXCPM_API_URL -as [uri]
    if (!$url -or !$url.IsAbsoluteUri -or !$url.IsLoopback -or $url.Scheme -notin 'http','https') {
        Write-PbzCheck 未验证 '只探测本机 HTTP 端口，请核对 VOXCPM_API_URL'
        return
    }
    $client = New-Object Net.Sockets.TcpClient
    try {
        if ($client.ConnectAsync($url.DnsSafeHost, $url.Port).Wait(2000)) {
            Write-PbzCheck 未验证 '本地端口可连接，尚未验证 VoxCPM 生成'
        } else { Write-PbzCheck 未验证 '本地 VoxCPM 端口连接超时' }
    } catch { Write-PbzCheck 未验证 '本地 VoxCPM 端口连接失败，请核对 VOXCPM_API_URL 和服务状态' }
    finally { $client.Dispose() }
}

if (!(Test-Path -LiteralPath $config -PathType Leaf)) {
    Write-PbzCheck 缺失 '请在项目根目录执行 Copy-Item env.example.ps1 env.ps1，填写本机路径后重试'
    exit 1
}

# dot-source 会设置当前进程环境变量。检查结束后恢复，避免影响同一终端的其他工程。
$previous = [Environment]::GetEnvironmentVariables('Process')
try {
    $ErrorActionPreference = 'Stop'
    try { . $config | Out-Null } catch {
        Write-PbzCheck 异常 'env.ps1 加载失败，请检查占位符、路径与 PowerShell 语法'
        exit 1
    }

    $python = Resolve-PbzTool $PbzPython '$PbzPython'
    if (!(Test-Path -LiteralPath "$root\requirements.txt" -PathType Leaf)) {
        Write-PbzCheck 缺失 '缺少 requirements.txt，请重新核对项目文件'
    } elseif ($python) {
        $probe = @'
import sys, re, importlib, importlib.metadata
from pathlib import Path
if sys.version_info < (3, 10):
    sys.exit('Python 3.10+ required')
print('Python', sys.version.split()[0])
for line in Path(sys.argv[1]).read_text(encoding='utf-8-sig').splitlines():
    line = line.split('#')[0].strip()
    if not line: continue
    name, minimum = line.split('>=')
    importlib.import_module(name)
    v = importlib.metadata.version(name)
    if tuple(map(int, re.match(r'[\d.]+', v)[0].split('.'))) < tuple(map(int, minimum.split('.'))):
        sys.exit(name + ' ' + v + ' < ' + minimum)
'@
        & $python -B -c $probe (Join-Path $root 'requirements.txt')
        if ($LASTEXITCODE) { Write-PbzCheck 异常 '检查 $PbzPython 和 Python 依赖，使用同一解释器执行 -m pip install -r requirements.txt' }
        else { Write-PbzCheck 通过 'Python 版本与 requirements.txt 依赖' }
    }
    $dotnet = Resolve-PbzTool $PbzDotnet '$PbzDotnet'
    if ($dotnet) {
        # 先读完进程输出，避免 Select-Object -First 提前结束管道导致错误退出码。
        $allSdks = & $dotnet --list-sdks
        $sdk = $allSdks | Where-Object { $_ -match '^10\.' } | Select-Object -First 1
        if ($LASTEXITCODE -or !$sdk) { Write-PbzCheck 异常 '请为 $PbzDotnet 安装或选择 .NET 10 SDK' }
        else { Write-PbzCheck 通过 ".NET SDK $sdk" }
    }
    foreach ($key in 'PbzFfmpeg','PbzFfprobe') {
        $exe = Resolve-PbzTool (Get-Variable -Name $key -ValueOnly -ErrorAction SilentlyContinue) "`$$key"
        if ($exe) {
            $version = & $exe -version
            if ($LASTEXITCODE -or !$version) { Write-PbzCheck 异常 "`$$key 无法输出版本，请核对工具路径" }
            else { Write-PbzCheck 通过 (@($version)[0] -split ' Copyright')[0] }
        }
    }

    Test-PbzFile $env:WWISE_CONSOLE 'WwiseConsole' '$WwiseRoot（需 Wwise 2024.1.9）' '^2024\.1\.9(\.|$)'
    Test-PbzFile "$root\WwiseProject\PBZVoice\PBZVoice.wproj" 'Wwise 工程' '仓库完整性'
    $pak = if ($env:PBZ_UNREALPAK) { $env:PBZ_UNREALPAK } else { "$env:PBZ_UE_ROOT\Engine\Binaries\Win64\UnrealPak.exe" }
    Test-PbzFile $pak 'UnrealPak' '$PbzUERoot（需 UE 5.7）或 PBZ_UNREALPAK' '^5\.7(\.|$)'
    if ($plot) {
        $scripts = "$env:PBZ_UE_ROOT\Engine\Binaries\DotNET\AutomationTool\AutomationScripts"
        Test-PbzFile "$scripts\CookedEditor\EpicGames.Serialization.dll" 'EpicGames.Serialization' '$PbzUERoot'
        Test-PbzFile "$scripts\ICVFX\EpicGames.Core.dll" 'EpicGames.Core' '$PbzUERoot'
        Test-PbzFile "$root\tools\manifestgen\bin\Release\net10.0\manifestgen.exe" 'manifestgen' 'manifestgen 的 Release 编译步骤'
    }
    $project = "$root\UEProject\ProjectPBZ"
    Test-PbzFile "$project\ProjectPBZ.uproject" 'UE 工程' '仓库完整性'
    foreach ($file in 'packagestore_pure_bulk10.manifest','scriptobjects.bin') {
        Test-PbzFile "$project\Saved\Cooked\Windows\ProjectPBZ\Metadata\$file" $file '仓库中的 Cooked 元数据'
    }
    $files = if ($env:PBZ_PAKS) { Get-ChildItem -LiteralPath $env:PBZ_PAKS -File -ErrorAction SilentlyContinue }
    $missing = @('.pak','.ucas','.utoc') | Where-Object { $_ -notin $files.Extension }
    if ($missing) { Write-PbzCheck 缺失 "游戏 Paks 目录缺少 $missing，请检查 `$PbzGameDir" }
    else { Write-PbzCheck 通过 '游戏 Paks 目录含 pak、ucas 和 utoc' }
    Test-PbzFile $env:PBZ_AES 'AES 文件（仅检查存在且非空）' '$PbzAes'
    Test-PbzFile $env:PBZ_USMAP 'usmap' '$PbzUsmap'
    Test-PbzFile "$env:PBZ_CUE4PARSE\CUE4Parse\CUE4Parse.csproj" 'CUE4Parse 源码' '$PbzCUE4Parse'
    foreach ($dll in 'oodle-data-shared.dll','zlib-ng2.dll') {
        Test-PbzFile "$env:PBZ_NATIVES\$dll" $dll '$PbzNatives'
    }
    Test-PbzFile "$root\tools\PbzExtract\bin\Release\net10.0\PbzExtract.exe" 'PbzExtract' 'PbzExtract 的 Release 编译步骤'
    $vgm = "$root\tools\vgmstream\vgmstream-cli.exe"
    if ($battle -or (Test-Path -LiteralPath $vgm)) { Test-PbzFile $vgm 'vgmstream-cli.exe' 'tools\vgmstream 解码工具目录' }
    else { Write-PbzCheck 可选 '准备过场切片时还需要 tools\vgmstream\vgmstream-cli.exe' }

    if (!(Test-Path -LiteralPath "$PSScriptRoot\extract_originals.py" -PathType Leaf)) {
        Write-PbzCheck 缺失 '缺少 tools/extract_originals.py，无法核对原版资源'
    } elseif ($python) {
        $mode = @{battle='--battle-only'; plot='--plot-only'; plotbattle='--all'}[$Type]
        & $python -B "$PSScriptRoot\extract_originals.py" $mode --check-only
        if ($LASTEXITCODE) { Write-PbzCheck 异常 "请核对原版资源，按教程运行 extract_originals.py $mode" }
        else { Write-PbzCheck 通过 '所选包型的基础原版资源' }
    } else { Write-PbzCheck 未验证 '请先修正 Python 配置，再检查原版资源' }
    Test-PbzTts
} finally {
    foreach ($key in [Environment]::GetEnvironmentVariables('Process').Keys) {
        if (!$previous.ContainsKey($key)) { [Environment]::SetEnvironmentVariable($key, $null, 'Process') }
    }
    foreach ($key in $previous.Keys) {
        if ($previous[$key] -cne [Environment]::GetEnvironmentVariable($key, 'Process')) {
            [Environment]::SetEnvironmentVariable($key, $previous[$key], 'Process')
        }
    }
}
if ($script:failures) {
    Write-Host "共 $script:failures 项需要处理，详见 docs/01-快速开始/用自己的音色制作语音包.md"
    exit 1
}
Write-Host "[通过] $Type 基础环境检查完成，请继续核对角色素材。"
exit 0
