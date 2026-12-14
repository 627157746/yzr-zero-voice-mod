"""用 Windows 离线桌面语音演示自定义接口。仅供试读，不支持音色克隆、风格或随机种子。"""
import os
import subprocess


def generate(request, output):
    if request['ref_audio'] or request['ref_text']:
        raise ValueError('Windows 试读示例不支持参考音色，请选择支持克隆的工具')
    language = {'zh': '804', 'ja': '411'}.get(request['lang'])
    if not language:
        raise ValueError('请指定 --lang zh 或 --lang ja')
    # 台词通过环境变量传输，避免把标点、引号或换行解释成命令。16 表示纯文本。
    script = r'''
$ErrorActionPreference = 'Stop'
$speaker = New-Object -ComObject SAPI.SpVoice
$voices = $speaker.GetVoices("Language=$env:PBZ_SAPI_LANG")
if ($voices.Count -eq 0) { throw 'No matching Windows SAPI desktop voice' }
$speaker.Voice = $voices.Item(0)
$file = New-Object -ComObject SAPI.SpFileStream
$file.Format.Type = 38
$file.Open($env:PBZ_SAPI_OUTPUT, 3, $false)
try {
    $speaker.AudioOutputStream = $file
    [void]$speaker.Speak($env:PBZ_SAPI_TEXT, 16)
} finally { $file.Close() }
'''
    subprocess.run(['pwsh', '-NoProfile', '-NonInteractive', '-Command', script],
                   env=dict(os.environ, PBZ_SAPI_TEXT=request['text'], PBZ_SAPI_LANG=language,
                            PBZ_SAPI_OUTPUT=str(output)), check=True, timeout=60)
