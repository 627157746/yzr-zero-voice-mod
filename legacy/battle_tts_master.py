# -*- coding: utf-8 -*-
"""
战斗喊声后期处理链：把 TTS/原声喊声处理成"伊蕾娜式战斗喊声"。

设计基准（来自实测数据）：
  伊蕾娜原声战斗台词 谱质心 ≈ 2292 Hz（温柔、从容）
  原版 Hun 战斗喊声   谱质心 ≈ 2921~4815 Hz（粗暴、撕裂）
  目标：取折中，把质心推升到 ≈ 3000 Hz，接近原版下限，
        既保住伊蕾娜的声线特质，又能在打击音效中获得穿透力。

处理链（全部为温和线性/准线性操作，不做失真）：
  1. 高通 80Hz     —— 去掉低频嗡鸣
  2. 提亮 shelf    —— 3.5kHz 以上 +4dB，补足"穿透感"
  3. 中频轻推      —— 1.8kHz +2dB，增加"咬字清晰度"
  4. 去齿音        —— 6.5kHz 以上轻度衰减，避免刺耳
  5. 峰值归一化    —— 与游戏原版对齐
"""
import argparse
import io
import os
import subprocess
import sys

import numpy as np
import soundfile as sf

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

FFMPEG = os.environ.get('PBZ_FFMPEG') or 'ffmpeg'
FFPROBE = os.environ.get('PBZ_FFPROBE') or 'ffprobe'


def centroid(d, sr):
    S = np.abs(np.fft.rfft(d * np.hanning(len(d))))
    t = S.sum()
    if t <= 0:
        return 0.0
    f = np.fft.rfftfreq(len(d), 1.0 / sr)
    return float((S * f).sum() / t)


def process(src, dst, target_rms=0.070, target_cen=3000.0, bright=4.0):
    """用 ffmpeg 滤镜链处理，输出 48kHz 单声道。"""
    filters = [
        'highpass=f=80',
        f'equalizer=f=1800:width_type=o:width=1.2:g=2.0',
        f'highshelf=f=3500:g={bright}',
        'equalizer=f=6500:width_type=o:width=1.0:g=-2.0',
    ]
    tmp = dst + '.tmp.wav'
    cmd = [FFMPEG, '-y', '-loglevel', 'error', '-i', src,
           '-af', ','.join(filters), '-ar', '48000', '-ac', '1', tmp]
    subprocess.run(cmd, check=True)

    d, sr = sf.read(tmp, dtype='float32')
    if d.ndim > 1:
        d = d.mean(axis=1)
    os.remove(tmp)

    # 响度对齐
    rms = float(np.sqrt(np.mean(d ** 2)))
    if rms > 1e-6:
        d *= min(target_rms / rms, 16.0)
    pk = float(np.max(np.abs(d)))
    if pk > 0.95:
        d = d / pk * 0.95

    sf.write(dst, d, sr, subtype='PCM_16')
    return centroid(d, sr), float(np.sqrt(np.mean(d ** 2)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('src')
    ap.add_argument('dst')
    ap.add_argument('--bright', type=float, default=4.0, help='提亮增益 dB')
    args = ap.parse_args()
    c0_d, sr0 = sf.read(args.src, dtype='float32')
    if c0_d.ndim > 1:
        c0_d = c0_d.mean(axis=1)
    c0 = centroid(c0_d, sr0)
    c1, r1 = process(args.src, args.dst, bright=args.bright)
    print('%s -> %s  质心 %.0f -> %.0f Hz  rms %.4f'
          % (os.path.basename(args.src), os.path.basename(args.dst), c0, c1, r1))


if __name__ == '__main__':
    main()
