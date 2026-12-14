# -*- coding: utf-8 -*-
"""
长槽位填充器（最终规则）：
  原始语音时长 > 槽位时长  -> 快放（atempo>1）压缩到目标，避免截断丢尾音
                              **但倍率上限 MA​X_SPEED=1.3，超过则标记为需重生**
  原始语音时长 < 槽位时长  -> 尾部补静音（保持自然收尾），不循环不重复

流程：原始 VoxCPM 语音 -> 去首尾静音 -> 按规则调整时长 -> RVC -> 48k 归一化
"""
import argparse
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
MAX_SPEED = 1.3   # 快放倍率上限，超过此值应交由重新生成
MIN_KEEP = 0.90   # 低于目标的 90% 视为偏短，不放慢/不补静音，应交由重新生成
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)


def trim(x, sr, thr=0.06, pad_ms=30):
    fl = int(sr * 0.01)
    if fl < 2 or len(x) < fl * 3:
        return x
    m = len(x) // fl
    r = np.sqrt(np.mean(x[: m * fl].reshape(m, fl) ** 2, axis=1))
    pk = float(r.max())
    if pk <= 0:
        return x
    idx = np.where(r > pk * thr)[0]
    if not len(idx):
        return x
    p = int(sr * pad_ms / 1000.0)
    a = max(0, idx[0] * fl - p)
    b = min(len(x), (idx[-1] + 1) * fl + p)
    return x[a:b].copy()


def atempo(src, dst, ratio):
    """ratio>1 快放，<1 慢放。支持任意倍率（串联）。"""
    chain = []
    r = ratio
    while r > 2.0:
        chain.append('atempo=2.0')
        r /= 2.0
    while r < 0.5:
        chain.append('atempo=0.5')
        r /= 0.5
    chain.append('atempo=%.4f' % r)
    cmd = [FF, '-y', '-loglevel', 'error', '-i', src,
           '-filter:a', ','.join(chain), '-ar', '48000', '-ac', '1', dst]
    subprocess.run(cmd, check=True)


def main():
    ap = argparse.ArgumentParser(description='把长素材池里的音频适配到各槽位目标时长')
    ap.add_argument('--src', required=True, help='素材池根目录（其下按事件名分子目录）')
    ap.add_argument('--stage', default='.tmp/stretch_in', help='中间文件目录')
    ap.add_argument('--events', nargs='*', help='只处理指定事件（默认全部）')
    args = ap.parse_args()
    hm = json.load(open('work/metadata/battle_hash_map.json', encoding='utf-8'))
    SRC = args.src
    STAGE = args.stage
    if not os.path.isdir(SRC):
        raise SystemExit('素材池目录不存在：%s' % SRC)
    os.makedirs(STAGE, exist_ok=True)
    for f in os.listdir(STAGE):
        os.remove(os.path.join(STAGE, f))

    events = args.events if args.events else [
        e for e in os.listdir(SRC) if os.path.isdir(os.path.join(SRC, e))]

    for ev in events:
        d = os.path.join(SRC, ev)
        if not os.path.isdir(d):
            continue
        cands = sorted(glob.glob(d + '/*.wav'))
        if not cands:
            continue
        orig = sorted(glob.glob('work/orig_battle/%s/wav/*.wav' % ev))
        n = len(hm[ev])
        for i in range(n):
            tgt = sf.info(orig[i]).duration if i < len(orig) else sf.info(orig[-1]).duration
            # 选原始时长最接近目标的候选（优先略长的，便于快放）
            best = min(cands, key=lambda p: abs(sf.info(p).duration - tgt))
            x, sr = sf.read(best, dtype='float32')
            if x.ndim > 1:
                x = x.mean(1)
            core = trim(x, sr)
            cur = len(core) / sr
            tmp = os.path.join(STAGE, '%s__%03d.wav' % (ev, i))
            sf.write(tmp, core, sr, subtype='PCM_16')
            if cur > tgt * 1.03:
                ratio = cur / tgt
                if ratio > MAX_SPEED:
                    print('  [需重生 x%.2f] %-36s %d  %.2fs -> 目标 %.2fs'
                          % (ratio, ev.split('_Hun_')[-1], i, cur, tgt))
                    os.remove(tmp)
                    continue
                out = tmp + '.st.wav'
                atempo(tmp, out, ratio)
                os.replace(out, tmp)
                print('  [快放x%.2f] %-38s %d  %.2fs -> %.2fs'
                      % (ratio, ev.split('_Hun_')[-1], i, cur, tgt))
            elif cur < tgt * MIN_KEEP:
                # 语音明显偏短：不放慢、不补静音，交由重新生成
                print('  [需重生 偏短] %-36s %d  %.2fs < 目标 %.2fs'
                      % (ev.split('_Hun_')[-1], i, cur, tgt))
                os.remove(tmp)
                continue
            else:
                print('  [保留] %-38s %d  %.2fs (目标 %.2fs)'
                      % (ev.split('_Hun_')[-1], i, cur, tgt))
    print('预处理完成，输出目录:', STAGE)


if __name__ == '__main__':
    main()
