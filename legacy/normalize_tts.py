# TTS 音频规范化：统一成 Wwise 需要的 48kHz / mono / 16bit PCM WAV
# 用法：
#   python tools/normalize_tts.py <输入目录或文件> <输出目录> [--gain-db 0] [--trim]
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

FFMPEG = os.environ.get('PBZ_FFMPEG') or 'ffmpeg'
FFPROBE = os.environ.get('PBZ_FFPROBE') or 'ffprobe'


def probe(path):
    """返回 (采样率, 声道数, 时长秒)"""
    out = subprocess.run(
        [FFPROBE, '-v', 'quiet', '-show_entries', 'stream=sample_rate,channels',
         '-show_entries', 'format=duration', '-of', 'default=nw=1', str(path)],
        capture_output=True, text=True, check=True).stdout
    vals = {}
    for line in out.splitlines():
        if '=' in line:
            k, v = line.split('=', 1)
            vals[k.strip()] = v.strip()
    return (int(vals.get('sample_rate', 0)), int(vals.get('channels', 0)),
            float(vals.get('duration', 0) or 0))


def normalize(src, dst, gain_db=0.0, trim=False):
    """转成 48kHz / mono / pcm_s16le。trim=True 时去掉首尾静音。"""
    filters = []
    if trim:
        # 去首尾静音，留 30ms 余量；-50dB 以下视为静音
        filters.append('silenceremove=start_periods=1:start_duration=0:start_threshold=-50dB:'
                       'stop_periods=-1:stop_duration=0.03:stop_threshold=-50dB')
    if gain_db:
        filters.append(f'volume={gain_db}dB')
    # 强制单声道 + 48k
    filters.append('aresample=48000')
    filters.append('aformat=sample_fmts=s16:channel_layouts=mono')

    cmd = [FFMPEG, '-hide_banner', '-loglevel', 'error', '-y', '-i', str(src),
           '-af', ','.join(filters), '-ar', '48000', '-ac', '1', '-c:a', 'pcm_s16le', str(dst)]
    subprocess.run(cmd, check=True)
    return probe(dst)


def main():
    ap = argparse.ArgumentParser(description='TTS 音频 -> 48kHz mono 16bit WAV')
    ap.add_argument('src')
    ap.add_argument('dst')
    ap.add_argument('--gain-db', type=float, default=0.0, help='整体增益，正数变响')
    ap.add_argument('--trim', action='store_true', help='去掉首尾静音')
    args = ap.parse_args()

    if not Path(FFMPEG).exists():
        sys.exit(f'缺 ffmpeg: {FFMPEG}（检查 env.ps1 的 $PbzFfmpeg）')

    src = Path(args.src)
    dst = Path(args.dst)
    dst.mkdir(parents=True, exist_ok=True)

    files = [src] if src.is_file() else sorted(
        p for p in src.rglob('*') if p.suffix.lower() in ('.wav', '.mp3', '.m4a', '.flac', '.ogg'))
    if not files:
        sys.exit(f'{src} 下没有音频文件')

    for f in files:
        # 保持相对目录结构，统一变成 .wav
        rel = f.relative_to(src) if src.is_dir() else Path(f.name)
        out = dst / rel.with_suffix('.wav')
        out.parent.mkdir(parents=True, exist_ok=True)
        sr, ch, dur = normalize(f, out, args.gain_db, args.trim)
        print(f'{f.name:40s} -> {out.name:40s}  {sr}Hz {ch}ch {dur:.3f}s')


if __name__ == '__main__':
    main()
