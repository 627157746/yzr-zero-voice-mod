# -*- coding: utf-8 -*-
"""
TTS 抽卡自动筛选 + 裁切。

对每个素材组（同一目标槽位的 5 抽），综合评估：
  - 时长：过短说明没生成出内容
  - rms：过低说明是气声空响
  - 谱质心：过高说明是噪声/齿音
  - 爆发前置量：峰值是否靠前（靠前的更适合短槽位，因为能保留完整爆发段）

输出：在新批次目录保存指定数量的候选，供人工复听。
"""
import argparse
import math
import tempfile
from pathlib import Path
import os
import sys

import numpy as np
import soundfile as sf

try: sys.stdout.reconfigure(encoding='utf-8')
except Exception: pass



def metrics(d, sr):
    rms = float(np.sqrt(np.mean(d ** 2)))
    peak = float(np.max(np.abs(d))) if len(d) else 0.0
    S = np.abs(np.fft.rfft(d * np.hanning(len(d))))
    t = S.sum()
    freqs = np.fft.rfftfreq(len(d), 1.0 / sr)
    cen = float((S * freqs).sum() / t) if t > 0 else 0.0
    # 能量峰值位置（相对比例）
    fl = max(int(sr * 0.01), 1)
    n = len(d) // fl
    if n >= 1:
        r = np.sqrt(np.mean(d[: n * fl].reshape(n, fl) ** 2, axis=1))
        peak_pos = float(np.argmax(r) / max(n - 1, 1))
    else:
        peak_pos = 0.0
    return rms, peak, cen, peak_pos


def crop(d, sr, target, pre=0.02):
    need = int(target * sr)
    if len(d) <= need:
        out = d.copy()
    else:
        fl = max(int(sr * 0.01), 1)
        n = len(d) // fl
        r = np.sqrt(np.mean(d[: n * fl].reshape(n, fl) ** 2, axis=1))
        pk = int(np.argmax(r)) * fl
        start = max(0, min(int(pk - pre * sr), len(d) - need))
        out = d[start: start + need].copy()
    fi = min(int(0.003 * sr), len(out) // 4)
    if fi > 2:
        out[:fi] *= np.linspace(0, 1, fi)
    fo = min(int(0.010 * sr), len(out) // 3)
    if fo > 2:
        out[-fo:] *= np.linspace(1, 0, fo)
    rms = float(np.sqrt(np.mean(out ** 2)))
    if rms > 1e-6:
        out *= min(0.070 / rms, 12.0)
    pk = float(np.max(np.abs(out)))
    if pk > 0.95:
        out = out / pk * 0.95
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--group', required=True, help='素材组名（如 attack_short）')
    ap.add_argument('--src', required=True, help='候选目录')
    ap.add_argument('--out', required=True, help='输出目录')
    ap.add_argument('--target', type=float, required=True, help='目标时长')
    ap.add_argument('--pick', type=int, default=3, help='每组选几条')
    args = ap.parse_args()
    if args.pick < 1 or not math.isfinite(args.target) or args.target <= 0:
        ap.error('--pick 和 --target 必须为正数，时长须为有限值')
    output = Path(args.out).resolve()
    if output.is_relative_to(Path(__file__).resolve().parents[1] / 'voice_bank'):
        ap.error('请在 voice_bank 以外保存候选')

    files = sorted(Path(args.src).glob('*.wav'))
    if not files:
        sys.exit(f'没有候选文件：{args.src}')

    scored = []
    for p in files:
        d, sr = sf.read(p, dtype='float32')
        if not len(d) or not np.isfinite(d).all() or int(sr * args.target) < 1:
            sys.exit(f'候选样本无效或目标时长不足一个采样点：{p}')
        if d.ndim > 1:
            d = d.mean(axis=1)
        rms, pk, cen, pos = metrics(d, sr)
        dur = len(d) / sr
        verdict = 'OK'
        if dur < 0.15:
            verdict = '太短'
        elif rms < 0.004:
            verdict = '过轻'
        elif cen > 7000:
            verdict = '噪声'
        scored.append((os.path.basename(p), dur, rms, cen, pos, verdict, p))

    print('%-14s %6s %7s %8s %7s  %s' % ('file', 'dur', 'rms', 'centroid', 'peakpos', 'judge'))
    for n, dur, rms, cen, pos, v, _ in scored:
        print('%-14s %6.3f %7.4f %8.0f %7.2f  %s' % (n, dur, rms, cen, pos, v))

    ok = [s for s in scored if s[5] == 'OK']
    if len(ok) < args.pick:
        sys.exit(f'合格候选 {len(ok)} 条，需要 {args.pick} 条，缺 {args.pick-len(ok)} 条。请重新生成或调整 --pick')

    # 排序：峰值靠前优先（利于短槽位完整保留爆发），其次 rms 大
    ok.sort(key=lambda s: (s[4], -s[2]))
    output.mkdir(parents=True, exist_ok=True)
    batch = tempfile.mkdtemp(prefix='batch_', dir=output)
    print('\n=== 选出前 %d 条 ===' % args.pick)
    for i, (n, dur, rms, cen, pos, v, p) in enumerate(ok[: args.pick], 1):
        d, sr = sf.read(p, dtype='float32')
        if d.ndim > 1:
            d = d.mean(axis=1)
        chunk = crop(d, sr, args.target)
        outp = os.path.join(batch, '%02d.wav' % i)
        sf.write(outp, chunk, sr, subtype='PCM_16')
        print('  %s <- %s  (%.3fs -> %.3fs)' % (os.path.basename(outp), n, dur, len(chunk) / sr))
    print(f'[{args.group}] 本轮试听目录：{batch}')


if __name__ == '__main__':
    main()
