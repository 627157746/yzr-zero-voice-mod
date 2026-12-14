# -*- coding: utf-8 -*-
"""
战斗音频标准化：统一 48kHz + 响度对齐到游戏原版水平。

问题：
  各 TTS 后端输出电平差异极大（Fish 0.011~0.053，HeyGen 0.16~0.21），
  原版 Hun 战斗音 rms 在 0.07~0.12。
  直接混用会导致游戏中音量忽大忽小。

做法：
  1. 重采样到 48kHz（游戏要求）
  2. 峰值归一化到 -1dBFS 上限内
  3. RMS 对齐到目标值（默认 0.085，取原版中位）
  4. 可选：轻度软限幅，避免削波
"""
import argparse
import glob
import io
import os
import sys

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly


def load_48k(path):
    d, sr = sf.read(path, dtype='float32')
    if d.ndim > 1:
        d = d.mean(axis=1)
    if sr != 48000:
        from math import gcd
        g = gcd(sr, 48000)
        d = resample_poly(d, 48000 // g, sr // g).astype(np.float32)
    return d


def normalize(d, target_rms=0.085, peak_ceiling=0.89):
    rms = float(np.sqrt(np.mean(d ** 2)))
    if rms <= 1e-7:
        return d, 0.0, 1.0
    gain = target_rms / rms
    out = d * gain
    pk = float(np.max(np.abs(out)))
    if pk > peak_ceiling:
        # 软限幅：tanh 压缩峰值，保留主体动态
        over = pk / peak_ceiling
        out = np.tanh(out * (1.0 / peak_ceiling) ) * peak_ceiling
        out = out / np.max(np.abs(out)) * peak_ceiling
    return out.astype(np.float32), rms, gain


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input', help='文件或目录')
    ap.add_argument('output')
    ap.add_argument('--target-rms', type=float, default=0.085)
    ap.add_argument('--recursive', action='store_true')
    args = ap.parse_args()

    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

    files = []
    if os.path.isdir(args.input):
        pat = '**/*.wav' if args.recursive else '*.wav'
        files = sorted(glob.glob(os.path.join(args.input, pat), recursive=args.recursive))
    else:
        files = [args.input]

    os.makedirs(args.output, exist_ok=True)
    for p in files:
        d = load_48k(p)
        out, rms0, gain = normalize(d, args.target_rms)
        dst = os.path.join(args.output, os.path.basename(p))
        sf.write(dst, out, 48000, subtype='PCM_16')
        rms1 = float(np.sqrt(np.mean(out ** 2)))
        print('%-16s %.2fs  rms %.4f -> %.4f  gain x%.1f'
              % (os.path.basename(p), len(out) / 48000, rms0, rms1, gain))


if __name__ == '__main__':
    main()
