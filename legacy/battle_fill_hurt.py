# -*- coding: utf-8 -*-
"""
受创类专用填充器：只用已确认的 Fish 素材（fish_hurt48/hu1-hu5）
恢复 4 个受创目录，绝不使用语气词池。

规则：
  - 素材时长 >= 目标：从能量峰值处截取（纯截取，不改速）
  - 素材时长 <  目标：不循环、不补静音，用 atempo 减速最多 1.3 倍；仍不足则报告
  - 输出 48kHz 单声道，响度按原版对齐
"""
import glob
import io
import json
import os
import subprocess
import sys

import numpy as np
import soundfile as sf

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
FF = os.environ.get('PBZ_FFMPEG') or 'ffmpeg'   # 由 env.ps1 的 PBZ_FFMPEG 提供，缺则走 PATH
SR = 48000
MAX_SLOW = 1.3

HURT_EVS = [
    'SFX_Combat_VO_Hun_Hurt',
    'SFX_Combat_VO_Hun_Hurt_BiXian',
    'SFX_Combat_VO_Hun_Hurt_Heavy_Mix',
    'SFX_Combat_Vo_Hun_Hurt_Heavy',
]


def load48(p):
    d, sr = sf.read(p, dtype='float32')
    if d.ndim > 1:
        d = d.mean(1)
    assert sr == SR, '%s 不是 48k (%d)' % (p, sr)
    return np.asarray(d, dtype=np.float32)


def cut(d, tgt, pad_pre=0.35):
    need = int(round(tgt * SR))
    if len(d) <= need:
        return None
    fl = max(int(SR * 0.01), 1)
    m = len(d) // fl
    r = np.sqrt(np.mean(d[: m * fl].reshape(m, fl) ** 2, axis=1))
    pk = int(np.argmax(r)) * fl
    st = max(0, min(int(pk - need * pad_pre), len(d) - need))
    y = d[st: st + need].copy()
    fi = min(int(0.004 * SR), len(y) // 5)
    if fi > 2:
        y[:fi] *= np.linspace(0, 1, fi)
    fo = min(int(0.015 * SR), len(y) // 3)
    if fo > 2:
        y[-fo:] *= np.linspace(1, 0, fo)
    return y


def atempo(y, ratio):
    tmp, out = '.tmp/_hu_in.wav', '.tmp/_hu_out.wav'
    sf.write(tmp, y, SR, subtype='PCM_16')
    ch, r = [], ratio
    while r > 2.0:
        ch.append('atempo=2.0')
        r /= 2.0
    while r < 0.5:
        ch.append('atempo=0.5')
        r /= 0.5
    ch.append('atempo=%.4f' % r)
    subprocess.run([FF, '-y', '-loglevel', 'error', '-i', tmp, '-filter:a', ','.join(ch),
                    '-ar', str(SR), '-ac', '1', out], check=True)
    d, _ = sf.read(out, dtype='float32')
    if d.ndim > 1:
        d = d.mean(1)
    for f in (tmp, out):
        if os.path.exists(f):
            os.remove(f)
    return np.asarray(d, dtype=np.float32)


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--character', default='default', help='角色标识（对应 voice_bank/{character}/battle）')
    ap.add_argument('--pool', required=True, help='受创素材池目录或 glob，如 path/to/pool/*.wav')
    args = ap.parse_args()
    hm = json.load(open('work/metadata/battle_hash_map.json', encoding='utf-8'))
    pool = [(os.path.basename(p), len(load48(p)) / SR, load48(p))
            for p in sorted(glob.glob(args.pool))]
    print('Fish 受创素材池:')
    for n, d, _ in pool:
        print('  %-8s %.2fs' % (n, d))

    DST = 'voice_bank/%s/battle' % args.character
    total = 0
    fails = []
    for ev in HURT_EVS:
        if ev not in hm:
            print('!! 不在 hash_map: %s' % ev)
            continue
        orig = sorted(glob.glob('work/orig_battle/%s/wav/*.wav' % ev))
        outdir = os.path.join(DST, ev)
        os.makedirs(outdir, exist_ok=True)
        for old in glob.glob(os.path.join(outdir, '*.wav')):
            os.remove(old)
        n = len(hm[ev])
        for i in range(n):
            tgt = sf.info(orig[i]).duration if i < len(orig) else sf.info(orig[-1]).duration
            need = int(round(tgt * SR))
            y = None
            # 1) 优先：素材够长 → 纯截取
            cands = sorted([c for c in pool if c[1] >= tgt], key=lambda c: c[1])
            if cands:
                y = cut(cands[0][2], tgt)
            else:
                # 2) 素材偏短 → 减速填充（上限 1.3，即至少需要 tgt/1.3 的素材）
                need_src = tgt / MAX_SLOW
                cands = sorted([c for c in pool if c[1] >= need_src], key=lambda c: -c[1])
                if cands:
                    src = cands[0]
                    y = atempo(src[2], src[1] / tgt)
                    if len(y) < need:
                        y = None
                if y is None:
                    fails.append((ev, i, tgt, NEEDFMT(pool)))
                    continue
            z = np.zeros(need, dtype=np.float32)
            L = min(len(y), need)
            z[:L] = y[:L]
            if L < need:
                fo = min(int(0.02 * SR), max(L // 4, 1))
                if fo > 2:
                    z[L - fo:L] *= np.linspace(1, 0, fo)
            nz = z[np.abs(z) > 1e-4]
            if len(nz):
                r = float(np.sqrt(np.mean(nz ** 2)))
                if r > 1e-7:
                    z *= (0.085 / r)
            if float(np.max(np.abs(z))) > 0.89:
                z = np.tanh(z / 0.89) * 0.89
            sf.write(os.path.join(outdir, '%03d.wav' % i), z, SR, subtype='PCM_16')
            total += 1
        print('%-42s %d 槽位 OK' % (ev, n))
    print('\n恢复 %d 条' % total)
    if fails:
        print('失败 %d 条:' % len(fails))
        for f in fails:
            print('  ', f)


def NEEDFMT(pool):
    return 'shortest=%.2f' % min(c[1] for c in pool)


if __name__ == '__main__':
    main()
