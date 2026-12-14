# -*- coding: utf-8 -*-
"""
TTS 战斗音频裁切：把 Fish Audio 生成的长音节裁到游戏槽位所需时长。

问题背景：
  TTS 生成「哈！」约 0.56~0.74s，而 Attack_Short 槽位只有 0.17s。
  直接按目标时长硬切，会把爆发段切掉一半；直接把整段压速，会听成快放。

策略（按优先级）：
  1. 找到能量峰值点（爆发起点），从峰值前 pre 秒开始取 target 秒；
  2. 若剩余不足，向前扩展；
  3. 结尾做 10ms 淡出，起始做 3ms 淡入，避免爆音；
  4. 可选轻度加速（atempo <= speed_max），避免失真。
"""
import argparse
import io
import os
import sys

import numpy as np
import soundfile as sf

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')


def find_peak(d, sr):
    """返回能量包络峰值对应的时间（秒）。用 10ms 帧。"""
    fl = max(int(sr * 0.01), 1)
    n = len(d) // fl
    if n < 1:
        return 0.0
    r = np.sqrt(np.mean(d[: n * fl].reshape(n, fl) ** 2, axis=1))
    return float(int(np.argmax(r)) * fl / sr)


def crop_to_target(d, sr, target, pre=0.02):
    need = int(target * sr)
    if len(d) <= need:
        return d
    peak_t = find_peak(d, sr)
    start = int((peak_t - pre) * sr)
    start = max(0, min(start, len(d) - need))
    chunk = d[start: start + need].copy()

    fade_in = min(int(0.003 * sr), len(chunk) // 4)
    if fade_in > 2:
        chunk[:fade_in] *= np.linspace(0, 1, fade_in)
    fade_out = min(int(0.010 * sr), len(chunk) // 3)
    if fade_out > 2:
        chunk[-fade_out:] *= np.linspace(1, 0, fade_out)
    return chunk


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('output')
    ap.add_argument('--target', type=float, required=True, help='目标时长（秒）')
    ap.add_argument('--pre', type=float, default=0.02, help='峰值前预留秒数')
    args = ap.parse_args()

    d, sr = sf.read(args.input, dtype='float32')
    if d.ndim > 1:
        d = d.mean(axis=1)

    chunk = crop_to_target(d, sr, args.target, args.pre)

    # 归一化到与原版 Hun 相近的响度（rms ≈ 0.07）
    rms = float(np.sqrt(np.mean(chunk ** 2)))
    if rms > 1e-6:
        gain = min(0.070 / rms, 12.0)
        chunk = chunk * gain
    peak = float(np.max(np.abs(chunk)))
    if peak > 0.95:
        chunk = chunk / peak * 0.95

    sf.write(args.output, chunk, sr, subtype='PCM_16')
    print('%s -> %s  原 %.3fs -> 新 %.3fs  rms %.4f'
          % (os.path.basename(args.input), os.path.basename(args.output),
             len(d) / sr, len(chunk) / sr, float(np.sqrt(np.mean(chunk ** 2)))))


if __name__ == '__main__':
    main()
