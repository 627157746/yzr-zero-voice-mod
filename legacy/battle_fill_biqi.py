# -*- coding: utf-8 -*-
"""
闭气类专用填充器：只用已认可的「くっ」变体素材池（ku_final2）。
覆盖分类：BiQi_01_DuanCu（68 槽位）、BiQi_02_Long（8 槽位）

规则：
  - 素材 23 条，按原版槽位时长做分配，尽量均匀轮换避免重复
  - 截取时以发声起点为锚，不循环、不放慢
  - 素材不足时用 atempo 提速（上限 1.3），仍不足则报错
  - 输出 48kHz 单声道，响度对齐原版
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
MAX_SPEED = 1.3

TARGET_EVS = ['SFX_Combat_VO_Hun_BiQi_01_DuanCu', 'SFX_Combat_VO_Hun_BiQi_02_Long']


def load48(p):
    d, sr = sf.read(p, dtype='float32')
    if d.ndim > 1:
        d = d.mean(1)
    if sr != SR:
        from scipy.signal import resample_poly
        from math import gcd
        g = gcd(sr, SR)
        d = resample_poly(d, SR // g, sr // g)
    return np.asarray(d, dtype=np.float32)


def atempo(y, ratio):
    tmp, out = '.tmp/_bq_in.wav', '.tmp/_bq_out.wav'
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


def place(src, tgt):
    """把 src 适配到 tgt 秒：优先截取，不足则提速。"""
    need = int(round(tgt * SR))
    cur = len(src) / SR
    y = src
    speed = 1.0
    if cur < tgt:
        speed = cur / tgt
        if speed < 1.0 / MAX_SPEED:
            return None, 0.0
        y = atempo(src, speed)
        cur = len(y) / SR
    if cur > tgt * 1.02:
        # 从发声起点截取
        fl = max(int(SR * 0.01), 1)
        m = len(y) // fl
        r = np.sqrt(np.mean(y[: m * fl].reshape(m, fl) ** 2, axis=1))
        idx = np.where(r > r.max() * 0.20)[0]
        st = idx[0] * fl if len(idx) else 0
        st = max(0, min(st, len(y) - need))
        y = y[st: st + need].copy()
    z = np.zeros(need, dtype=np.float32)
    L = min(len(y), need)
    z[:L] = y[:L]
    fi = min(int(0.003 * SR), max(L // 5, 1))
    if fi > 2:
        z[:fi] *= np.linspace(0, 1, fi)
    fo = min(int(0.012 * SR), max(L // 3, 1))
    if fo > 2:
        z[L - fo:L] *= np.linspace(1, 0, fo)
    nz = z[np.abs(z) > 1e-4]
    if len(nz):
        rms = float(np.sqrt(np.mean(nz ** 2)))
        if rms > 1e-7:
            z *= (0.085 / rms)
    if float(np.max(np.abs(z))) > 0.89:
        z = np.tanh(z / 0.89) * 0.89
    return z, speed


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--character', default='default', help='角色标识（对应 voice_bank/{character}/battle）')
    ap.add_argument('--pool', required=True, help='「くっ」素材池目录或 glob，如 path/to/pool/*.wav')
    args = ap.parse_args()
    hm = json.load(open('work/metadata/battle_hash_map.json', encoding='utf-8'))
    pool = []
    for p in sorted(glob.glob(args.pool)):
        d = load48(p)
        pool.append((os.path.basename(p), len(d) / SR, d))
    print('「くっ」素材池: %d 条' % len(pool))
    if not pool:
        raise SystemExit('素材池为空：%s' % args.pool)

    DST = 'voice_bank/%s/battle' % args.character
    total = 0
    usage = {n: 0 for n, _, _ in pool}
    fails = []
    ptr = 0
    for ev in TARGET_EVS:
        if ev not in hm:
            print('!! 不在 hash_map: %s' % ev)
            continue
        orig = sorted(glob.glob('work/orig_battle/%s/wav/*.wav' % ev))
        outdir = os.path.join(DST, ev)
        os.makedirs(outdir, exist_ok=True)
        for old in glob.glob(os.path.join(outdir, '*.wav')):
            os.remove(old)
        n = len(hm[ev])
        spd = []
        for i in range(n):
            tgt = sf.info(orig[i]).duration if i < len(orig) else sf.info(orig[-1]).duration
            # 轮询挑选素材：优先选时长最接近且使用次数最少的
            order = sorted(range(len(pool)),
                           key=lambda k: (usage[pool[k][0]], abs(pool[k][1] - tgt)))
            got = None
            for k in order:
                z, s = place(pool[k][2], tgt)
                if z is not None:
                    got = (pool[k][0], z, s)
                    break
            if got is None:
                fails.append((ev, i, tgt))
                continue
            usage[got[0]] += 1
            spd.append(got[2])
            sf.write(os.path.join(outdir, '%03d.wav' % i), got[1], SR, subtype='PCM_16')
            total += 1
        print('%-42s %d 槽位 OK' % (ev, n))
    print('\n填充 %d 条' % total)
    print('素材使用次数:')
    for n, c in sorted(usage.items(), key=lambda x: -x[1]):
        print('  %-16s %d 次' % (n, c))
    if fails:
        print('失败 %d 条:' % len(fails))
        for f in fails[:10]:
            print('  ', f)


if __name__ == '__main__':
    main()
