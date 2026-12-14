# ==============================================================================
# 影之刃零语音 Mod 环境配置模板 (复制为 env.ps1 后按本机实际路径修改)
# 用法：在 PowerShell 中执行: . .\env.ps1 (只影响当前进程，不污染系统环境变量)
# ==============================================================================

$VoiceRoot = $PSScriptRoot

# 1. 游戏本体安装路径 (以下均为示例，请改成你自己的实际路径)
$PbzGameDir = '<Steam>\steamapps\common\PBZ'

# 2. 虚幻引擎 5.7 安装路径 (用于调用 UnrealPak.exe 进行 IoStore 原生打包)
$PbzUERoot  = '<Epic Games>\UE_5.7'

# 3. .NET 10 SDK 路径 (若已安装在系统环境变量中，直接写 'dotnet' 即可)
$PbzDotnet     = '<你的 dotnet.exe 路径>'
$PbzDotnetHome = '<你的 DOTNET_CLI_HOME 目录>'

# 4. CUE4Parse 开源解析库 (git clone https://github.com/FabianFG/CUE4Parse)
$PbzCUE4Parse  = '<你克隆 CUE4Parse 的目录>'
$PbzNatives    = '<同上>\runtime'

# 5. FFmpeg 音频处理工具 (用于波形对齐与采样率转换，若在系统 PATH 中可直接填 'ffmpeg')
$PbzFfmpeg     = '<你的 ffmpeg.exe 路径>'
$PbzFfprobe    = '<你的 ffprobe.exe 路径>'
$PbzPython     = 'python'

# 6. 游戏映射表与解密密钥 (项目自带，无需修改)
$PbzUsmap = Join-Path $VoiceRoot 'deps\ProjectPBZ-5.7.4-302256-full.usmap'
$PbzAes   = Join-Path $VoiceRoot 'deps\aes.txt'

# 7. Audiokinetic Wwise 2024.1 安装路径 (必须包含 WwiseConsole.exe 用于 Vorbis 转码)
$WwiseRoot       = '<Audiokinetic Wwise 2024.1 安装目录>'
$WwiseVersion    = '2024.1.9.8920'
$WwiseExe        = Join-Path $WwiseRoot 'Authoring\x64\Release\bin\Wwise.exe'
$WwiseConsole    = Join-Path $WwiseRoot 'Authoring\x64\Release\bin\WwiseConsole.exe'

# ==============================================================================
# 8. (可选) 语音合成和换声工具，按所选适配器填写
# ==============================================================================
# 本地 VoxCPM 2 WebUI 地址 (默认端口 8808)
$env:VOXCPM_API_URL     = 'http://127.0.0.1:8808/'

# Fish Audio 官方 Cloud API Key 与默认音色 ID (若使用 Fish Audio 选填)
# $env:FISH_AUDIO_API_KEY = 'your_fish_audio_api_key'
# $env:FISH_AUDIO_REF_ID  = 'your_voice_reference_id'

# tools/examples/rvc_batch.py 示例要求提供 infer.cli 的 RVC 版本
# $env:PBZ_RVC_ROOT   = '<含 infer 目录的 RVC 工程绝对路径>'
# $env:PBZ_RVC_PYTHON = '<RVC 虚拟环境 python.exe 绝对路径>'
# $env:PBZ_RVC_MODEL  = '<已授权 .pth 模型绝对路径>'
# $env:PBZ_RVC_INDEX  = '<配套 .index 索引绝对路径>'

# ==============================================================================
# 9. (可选) whisper.cpp 语音识别 (仅在用 tools/scan_cutscene_lines.py scan / segment 补登记过场台词时需要)
# ==============================================================================
# $env:PBZ_WHISPER       = '<你的 whisper-cli.exe 路径>'
# $env:PBZ_WHISPER_MODEL = '<你的 ggml-*.bin 模型路径>'

# ==============================================================================
# 导出环境变量 (供 Python 与 C# 底层工具链自动读取，无需修改)
# ==============================================================================
$env:PBZ_PAKS        = Join-Path $PbzGameDir 'ProjectPBZ\Content\Paks'
$env:PBZ_USMAP       = $PbzUsmap
$env:PBZ_AES         = $PbzAes
$env:PBZ_NATIVES     = $PbzNatives
$env:PBZ_CUE4PARSE   = $PbzCUE4Parse
$env:DOTNET_CLI_HOME = $PbzDotnetHome
$env:PBZ_UE_ROOT     = $PbzUERoot
$env:WWISE_CONSOLE   = $WwiseConsole
$env:PBZ_DOTNET      = $PbzDotnet
$env:PBZ_FFMPEG      = $PbzFfmpeg
$env:PBZ_FFPROBE     = $PbzFfprobe
