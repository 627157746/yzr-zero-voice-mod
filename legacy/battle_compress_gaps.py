# -*- coding: utf-8 -*-
"""
压缩句中长停顿：TTS 遇到「…」「、」会插入 0.5~1s 停顿，
听感像"语音被截断成两截"。

做法：
  按 10ms 帧计算包络，找出内部静音段（非首尾），
  若静音长度 > min_gap，则把它压缩到 keep_gap。
"""
import argparse
import glob
import io
import os
import sys

import numpy as np
import soundfile as sf

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')


def compress_gaps(x, sr, thr=0.06, min_gap=0.20, keep_gap=0.06):
    fl = int(sr * 0.01)
    if fl < 2 or len(x) < fl * 4:
        return x, 0
    m = len(x) // fl
    r = np.sqrt(np.mean(x[: m * fl].reshape(m, fl) ** 2, axis=1))
    pk = float(r.max())
    if pk <= 0:
        return x, 0
    voiced = r > pk * thr

    # 只处理首尾有声区之间的内部静音
    idx = np.where(voiced)[0]
    if not len(idx):
        return x, 0
    first, last = idx[0], idx[-1]

    out_parts = []
    n_comp = 0
    i = first
    while i <= last:
        if voiced[i]:
            j = i
            while j <= last and voiced[j]:
                j += 1
            out_parts.append(x[i * fl: j * fl])
            i = j
        else:
            j = i
            while j <= last and not voiced[j]:
                j += 1
            gap = (j - i) * fl / sr
            if gap > min_gap:
                keep = int(keep_gap * sr)
                out_parts.append(x[i * fl: i * fl + keep])
                n_comp += 1
            else:
                out_parts.append(x[i * fl: j * fl])
            i = j

    if not out_parts:
        return x, 0
    return np.concatenate(out_parts), n_comp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('output')
    ap.add_argument('--min-gap', type=float, default=0.20)
    ap.add_argument('--keep-gap', type=float, default=0.06)
    ap.add_argument('--recursive', action='store_true')
    args = ap.parse_args()

    if os.path.isdir(args.input):
        pat = '**/*.wav' if args.recursive else '*.wav'
        files = sorted(glob.glob(os.path.join(args.input, pat), recursive=args.recursive))
        os.makedirs(args.output, exist_ok=True)
    else:
        files = [args.input]

    for p in files:
        x, sr = sf.read(p, dtype='float32')
        if x.ndim > 1:
            x = x.mean(1)
        d0 = len(x) / sr
        y, n = compress_gaps(x, sr, min_gap=args.min_gap, keep_gap=args.keep_gap)
        dst = (os.path.join(args.output, os.path.basename(p))
               if os.path.isdir(args.input) else args.output)
        sf.write(dst, y.astype(np.float32), sr, subtype='PCM_16')
        print('%-22s %.2fs -> %.2fs  压缩 %d 处停顿'
              % (os.path.basename(p), d0, len(y) / sr, n))


if __name__ == '__main__':
    main()
