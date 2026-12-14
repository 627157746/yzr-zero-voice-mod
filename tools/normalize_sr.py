# -*- coding: utf-8 -*-
"""
采样率统一器：把战斗语音目录下的 wav 全部对齐到目标采样率（默认 48000 Hz）。

背景：
  RVC 模型的输出采样率等于其训练采样率（常见 40000 Hz 或 48000 Hz），
  新战斗包的工作副本统一使用标准 48000 Hz 单声道 PCM 16 位。
  采样率不一致不会导致变调（Wwise 会把采样率写进 wem 头），
  但会丢失 20k~24k 高频，且不符合原版资源规范，因此统一到 48k。

用法：
  python tools/normalize_sr.py --character <角色标识>
  python tools/normalize_sr.py --dir <工作副本目录> --sr 48000
"""
import os
import sys
import glob
import soundfile as sf
import argparse
import subprocess
import tempfile
from shutil import which

if __package__:
    from .build_guard import character_arg
else:
    from build_guard import character_arg

try: sys.stdout.reconfigure(encoding='utf-8')
except Exception: pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

parser = argparse.ArgumentParser()
parser.add_argument('--character', type=character_arg, default='default', help='角色标识（对应 work/{character}/battle/wav）')
parser.add_argument('--dir', default=None, help='显式指定目录（覆盖 --character）')
parser.add_argument('--sr', type=int, default=48000, help='目标采样率，默认 48000')
parser.add_argument('--dry-run', action='store_true', help='只报告，不写入')
args = parser.parse_args()

target_dir = args.dir or os.path.join(ROOT, 'work', args.character, 'battle', 'wav')
if not os.path.isdir(target_dir):
    sys.exit(f'[ERROR] 目录不存在: {target_dir}，请指定工作副本 --dir')

TARGET_SR = args.sr
files = sorted(glob.glob(os.path.join(target_dir, '*', '*.wav')))
print(f'[{args.character}] 目录: {os.path.relpath(target_dir, ROOT)}')
print(f'目标采样率: {TARGET_SR} Hz   待检查: {len(files)} 条')

ffmpeg = which(os.environ.get('PBZ_FFMPEG') or 'ffmpeg')
if not ffmpeg:
    print('[ERROR] 未找到 ffmpeg。请设置 PBZ_FFMPEG 环境变量（在 env.ps1 中），或把 ffmpeg 加入 PATH。')
    sys.exit(1)

stats = {'skip': 0, 'convert_ffmpeg': 0, 'fail': 0}
fail_list = []

for p in files:
    try:
        info = sf.info(p)
        src_sr = info.samplerate
        if info.format not in ('WAV', 'WAVEX') or not info.frames:
            raise ValueError('不是有效 WAV')
    except Exception as e:
        fail_list.append((p, str(e)))
        stats['fail'] += 1
        continue

    if src_sr == TARGET_SR and info.format == 'WAV' and info.channels == 1 and info.subtype == 'PCM_16':
        stats['skip'] += 1
        continue

    if args.dry_run:
        print(f'  [DRY] {os.path.relpath(p, ROOT)}  {src_sr} -> {TARGET_SR}')
        continue

    rel = os.path.relpath(p, ROOT)
    with tempfile.TemporaryDirectory(dir=os.path.dirname(p)) as scratch:
        tmp_out = os.path.join(scratch, 'converted.wav')
        r = subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-i', p, '-ar', str(TARGET_SR),
                            '-ac', '1', '-c:a', 'pcm_s16le', tmp_out], capture_output=True)
        if r.returncode or not os.path.isfile(tmp_out):
            stats['fail'] += 1
            fail_list.append((rel, r.stderr.decode('utf8', errors='replace') or '转换失败'))
            continue
        result = sf.info(tmp_out)
        if (not result.frames or result.samplerate != TARGET_SR or result.channels != 1
                or result.format != 'WAV' or result.subtype != 'PCM_16'):
            sys.exit(f'转换结果无效：{rel}')
        os.replace(tmp_out, p)
        stats['convert_ffmpeg'] += 1

print()
print(f'已是 {TARGET_SR} Hz（跳过）: {stats["skip"]}')
print(f'已转换 (ffmpeg): {stats["convert_ffmpeg"]}')
print(f'失败: {stats["fail"]}')
if fail_list:
    print('\n失败明细:')
    for f, e in fail_list[:20]:
        print(f'  {f}: {e}')
    sys.exit(1)

# 最终校验
remain = {}
for p in files:
    try:
        info = sf.info(p)
        sr = info.samplerate
        if not args.dry_run and (sr != TARGET_SR or info.channels != 1 or info.subtype != 'PCM_16'
                               or info.format != 'WAV' or info.frames <= 0):
            sys.exit(f'音频格式转换未达标: {p}')
        remain[sr] = remain.get(sr, 0) + 1
    except Exception as exc:
        sys.exit(f'读取失败: {p} {exc}')
print('\n最终采样率分布:')
for sr, cnt in sorted(remain.items()):
    flag = 'OK' if sr == TARGET_SR else '<<< 未对齐'
    print(f'  {sr} Hz: {cnt} 条  {flag}')
