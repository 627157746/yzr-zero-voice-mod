# -*- coding: utf-8 -*-
"""
战斗喊声瞬态整形：把 TTS 的"渐强起音"改造成"瞬时爆发"。

问题诊断（实测数据）：
  原版 Hun 真实攻击   起音 30~135ms（猛地冲上去）
  我们的 TTS 攻击类   起音 175~260ms（慢慢涨上来 → 听感像"被打闷哼"）
  说话天然是渐强的，战斗喊声必须瞬时爆发。

做法：
  对能量包络做"指数压缩"——把 10%~90% 上升段的时间按比例压缩，
  做法是对每个采样点按累积能量重新定位，等效于时间轴的非线性拉伸：
    起音段（前 attack_ms）压缩为 attack_target_ms，
    尾段保持原速并做自然淡出。
"""
import argparse
import io
import os
import sys

import numpy as np
import soundfile as sf

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')


def envelope(d, sr, win=0.005):
    fl = max(int(sr * win), 1)
    n = len(d) // fl
    if n < 2:
        return np.array([1.0]), fl
    return np.sqrt(np.mean(d[: n * fl].reshape(n, fl) ** 2, axis=1)), fl


def attack_ms(d, sr):
    r, fl = envelope(d, sr)
    pk = r.max()
    if pk <= 0:
        return 0.0
    i = int(np.argmax(r >= pk * 0.9))
    return i * fl / sr * 1000.0


def reshape_attack(d, sr, target_ms=80.0, head_share=0.6):
    """
    压缩起音段：
      找到 90% 峰值位置 peak_i，把 [0, peak_i] 这段按 target/实际 比例压缩，
      压缩掉的多余样本从原信号里"跳过"，保持尾部不变。
    """
    r, fl = envelope(d, sr)
    if r.max() <= 0:
        return d
    peak_i = int(np.argmax(r >= r.max() * 0.9))
    cur_ms = peak_i * fl / sr * 1000.0
    if cur_ms <= target_ms * 1.05:
        return d  # 已经够快

    peak_samp = peak_i * fl
    target_samp = int(target_ms / 1000.0 * sr)
    if target_samp < 32 or target_samp >= peak_samp:
        return d

    head = d[:peak_samp]
    # 用线性重采样把 head 压到 target_samp 长度
    idx = np.linspace(0, len(head) - 1, target_samp)
    head_new = np.interp(idx, np.arange(len(head)), head)
    tail = d[peak_samp:]

    out = np.concatenate([head_new, tail])

    # 起始 3ms 淡入，结尾 15ms 淡出
    fi = min(int(0.003 * sr), len(out) // 6)
    if fi > 2:
        out[:fi] *= np.linspace(0, 1, fi)
    fo = min(int(0.015 * sr), len(out) // 4)
    if fo > 2:
        out[-fo:] *= np.linspace(1, 0, fo)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('src')
    ap.add_argument('dst')
    ap.add_argument('--target-ms', type=float, default=80.0)
    ap.add_argument('--gain', type=float, default=1.0)
    args = ap.parse_args()

    d, sr = sf.read(args.src, dtype='float32')
    if d.ndim > 1:
        d = d.mean(axis=1)

    a0 = attack_ms(d, sr)
    out = reshape_attack(d, sr, args.target_ms)
    out = out * args.gain

    pk = float(np.max(np.abs(out)))
    if pk > 0.95:
        out = out / pk * 0.93

    sf.write(args.dst, out, sr, subtype='PCM_16')
    a1 = attack_ms(out, sr)
    print('%-16s 起音 %5.0fms -> %5.0fms  时长 %.3f -> %.3f'
          % (os.path.basename(args.src), a0, a1, len(d) / sr, len(out) / sr))


if __name__ == '__main__':
    main()
