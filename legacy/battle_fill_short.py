# -*- coding: utf-8 -*-
"""
短槽位填充器（<0.8s）：
  用已确认的 5 个语气词素材池（はっ/くっ/えいっ/ぬっ/むっ），
  按每个槽位的原版时长从素材中截取最有爆发力的片段。

规则：
  - 只截取，不循环、不重复、不放慢
  - 素材时长不足时用 atempo 提速，但上限 1.3 倍；超过则报告缺失
  - 输出 48kHz、单声道、响度对齐原版
"""
import glob
import io
import json
import os
import subprocess
import sys

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly
from math import gcd

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
FF = os.environ.get('PBZ_FFMPEG') or 'ffmpeg'   # 由 env.ps1 的 PBZ_FFMPEG 提供，缺则走 PATH
MAX_SPEED = 1.3
WORDS = ('ha', 'ku', 'ei', 'nu', 'mu')
# 这些分类已由专属脚本负责，本脚本必须跳过，严禁覆盖：
#   受创类    -> tools/battle_fill_hurt.py（Fish 素材）
#   闭气类    -> 原版音频 + RVC
EXCLUDE_EVS = (
    'Hurt',
    'BiQi_01_DuanCu',
)


def load48(p):
    d, sr = sf.read(p, dtype='float32')
    if d.ndim > 1:
        d = d.mean(1)
    if sr != 48000:
        g = gcd(sr, 48000)
        d = resample_poly(d, 48000 // g, sr // g)
    return np.asarray(d, dtype=np.float32)


def build_pool(pool_globs):
    pool = {}
    for pat in pool_globs:
        for p in sorted(glob.glob(pat)):
            w = os.path.basename(p).split('_')[0]
            if w in WORDS:
                d = load48(p)
                if len(d) / 48000 >= 0.12:
                    pool.setdefault(w, []).append(d)
    return pool


def cut(d, sr, tgt, pad_pre=0.35):
    """从 d 中截取 tgt 秒，起点围绕能量峰值。"""
    need = int(tgt * sr)
    if len(d) <= need:
        return None
    fl = max(int(sr * 0.01), 1)
    m = len(d) // fl
    r = np.sqrt(np.mean(d[: m * fl].reshape(m, fl) ** 2, axis=1))
    pk = int(np.argmax(r)) * fl
    st = max(0, min(int(pk - need * pad_pre), len(d) - need))
    y = d[st: st + need].copy()
    fi = min(int(0.003 * sr), len(y) // 5)
    if fi > 2:
        y[:fi] *= np.linspace(0, 1, fi)
    fo = min(int(0.012 * sr), len(y) // 3)
    if fo > 2:
        y[-fo:] *= np.linspace(1, 0, fo)
    return y


def atempo_array(y, ratio, sr):
    tmp = '.tmp/_at_in.wav'
    out = '.tmp/_at_out.wav'
    sf.write(tmp, y, sr, subtype='PCM_16')
    ch = []
    r = ratio
    while r > 2.0:
        ch.append('atempo=2.0')
        r /= 2.0
    while r < 0.5:
        ch.append('atempo=0.5')
        r /= 0.5
    ch.append('atempo=%.4f' % r)
    subprocess.run([FF, '-y', '-loglevel', 'error', '-i', tmp,
                    '-filter:a', ','.join(ch), '-ar', '48000', '-ac', '1', out], check=True)
    d, s = sf.read(out, dtype='float32')
    if d.ndim > 1:
        d = d.mean(1)
    for f in (tmp, out):
        if os.path.exists(f):
            os.remove(f)
    return d


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--character', default='default', help='角色标识（对应 voice_bank/{character}/battle）')
    ap.add_argument('--pool', '--pools', dest='pools', action='append', required=True,
                    help='素材池 glob，可重复传入，如 --pool path/to/pool/*.wav')
    args = ap.parse_args()
    hm = json.load(open('work/metadata/battle_hash_map.json', encoding='utf-8'))
    pool = build_pool(args.pools)
    print('素材池:', {w: len(v) for w, v in pool.items()})
    DST = 'voice_bank/%s/battle' % args.character
    ok = 0
    skip = []
    for ev, hashes in hm.items():
        if any(k in ev for k in EXCLUDE_EVS):
            print('跳过 %s（由专属脚本负责）' % ev)
            continue
        orig = sorted(glob.glob('work/orig_battle/%s/wav/*.wav' % ev))
        outdir = os.path.join(DST, ev)
        for i in range(len(hashes)):
            tgt = sf.info(orig[i]).duration if i < len(orig) else sf.info(orig[-1]).duration
            if tgt >= 0.8:
                continue
            # 优先选 >= 目标的最短素材（纯截取）
            best = None
            for w, ds in pool.items():
                for d in ds:
                    cur = len(d) / 48000
                    if cur >= tgt:
                        if best is None or cur < best[1]:
                            best = (w, cur, d)
            speed = 1.0
            if best is None:
                # 素材都偏短，找最长的并提速
                cand = max(((w, len(d) / 48000, d) for w, ds in pool.items() for d in ds),
                           key=lambda x: x[1])
                speed = cand[1] / tgt
                if speed > MAX_SPEED:
                    skip.append((ev, i, tgt, cand[1], speed))
                    continue
                best = cand
                y = atempo_array(best[2], speed, 48000)
                if len(y) < int(tgt * 48000):
                    skip.append((ev, i, tgt, best[1], speed))
                    continue
                y = cut(y, 48000, tgt) if len(y) / 48000 > tgt * 1.02 else y[:int(tgt * 48000)]
            else:
                y = cut(best[2], 48000, tgt)
            if y is None:
                skip.append((ev, i, tgt, best[1], 1.0))
                continue
            # 精确到目标长度
            need = int(tgt * 48000)
            z = np.zeros(need, dtype=np.float32)
            L = min(len(y), need)
            z[:L] = y[:L]
            if L < need:
                fo = min(int(0.02 * 48000), max(L // 4, 1))
                if fo > 2:
                    z[L - fo:L] *= np.linspace(1, 0, fo)
            nz = z[np.abs(z) > 1e-4]
            if len(nz) > 0:
                r = float(np.sqrt(np.mean(nz ** 2)))
                if r > 1e-7:
                    z = z * (0.085 / r)
            if float(np.max(np.abs(z))) > 0.89:
                z = np.tanh(z / 0.89) * 0.89
            os.makedirs(outdir, exist_ok=True)
            sf.write(os.path.join(outdir, '%03d.wav' % i), z, 48000, subtype='PCM_16')
            ok += 1
    print('填充 %d 条' % ok)
    if skip:
        print('无法满足 %d 条:' % len(skip))
        for s in skip[:10]:
            print('  ', s)


if __name__ == '__main__':
    main()
