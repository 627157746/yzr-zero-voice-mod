# -*- coding: utf-8 -*-
"""
去静音：裁掉音频首尾的空白，只保留真实发声段。

背景：
  各 TTS 输出常带不等长的前置/后置静音，
  直接用时会出现"开头一句、后面空白"的问题，
  也会让实际时长与槽位不匹配。

做法：
  按 10ms 帧计算 RMS 包络，以峰值的动态阈值判定有声区，
  首尾各保留少量余量（默认 30ms），避免切掉字头字尾。
"""
import argparse
import glob
import io
import os
import sys

import numpy as np
import soundfile as sf

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')


def trim(x, sr, thr_ratio=0.06, pad_ms=30.0):
    fl = int(sr * 0.01)
    if fl < 2 or len(x) < fl * 3:
        return x, 0.0, len(x) / sr
    m = len(x) // fl
    r = np.sqrt(np.mean(x[: m * fl].reshape(m, fl) ** 2, axis=1))
    pk = float(r.max())
    if pk <= 0:
        return x, 0.0, len(x) / sr
    idx = np.where(r > pk * thr_ratio)[0]
    if not len(idx):
        return x, 0.0, len(x) / sr
    pad = int(sr * pad_ms / 1000.0)
    a = max(0, idx[0] * fl - pad)
    b = min(len(x), (idx[-1] + 1) * fl + pad)
    return x[a:b].copy(), a / sr, b / sr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input', help='文件或目录')
    ap.add_argument('output')
    ap.add_argument('--thr-ratio', type=float, default=0.06)
    ap.add_argument('--pad-ms', type=float, default=30.0)
    ap.add_argument('--recursive', action='store_true')
    ap.add_argument('--target-rms', type=float, default=0.0,
                    help='>0 时同时做响度归一')
    args = ap.parse_args()

    if os.path.isdir(args.input):
        pat = '**/*.wav' if args.recursive else '*.wav'
        files = sorted(glob.glob(os.path.join(args.input, pat), recursive=args.recursive))
    else:
        files = [args.input]

    if os.path.isdir(args.input):
        os.makedirs(args.output, exist_ok=True)

    for p in files:
        x, sr = sf.read(p, dtype='float32')
        if x.ndim > 1:
            x = x.mean(axis=1)
        d0 = len(x) / sr
        y, a, b = trim(x, sr, args.thr_ratio, args.pad_ms)
        if args.target_rms > 0:
            rms = float(np.sqrt(np.mean(y ** 2)))
            if rms > 1e-7:
                y = y * (args.target_rms / rms)
            if float(np.max(np.abs(y))) > 0.89:
                y = np.tanh(y / 0.89) * 0.89
        dst = (os.path.join(args.output, os.path.basename(p))
               if os.path.isdir(args.input) else args.output)
        sf.write(dst, y.astype(np.float32), sr, subtype='PCM_16')
        print('%-22s %.2fs -> %.2fs  (去掉 %.2fs)' % (
            os.path.basename(p), d0, len(y) / sr, d0 - len(y) / sr))


if __name__ == '__main__':
    main()
