# -*- coding: utf-8 -*-
"""
批量执行 c 方案：为所有战斗分类从剧情音频切片。

按 battle_hash_map.json 的真实 hash 数驱动，每类的目标时长范围取自该类
原版音频的实际分布，保证切片长度落在游戏原本预期的区间内。

长音分类（原版均值 >= 0.45s）会适当放宽谱筛选阈值：剧情音频里很难找到
持续 1 秒以上的纯气流段，不放松就切不到足够条数。
"""
import argparse
import io
import json
import os
import subprocess
import sys

import numpy as np
import soundfile as sf

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def orig_dur_stats(event):
    d = os.path.join(ROOT, 'work', 'orig_battle', event)
    ws = []
    for root, _, fs in os.walk(d):
        ws += [os.path.join(root, f) for f in fs if f.lower().endswith('.wav')]
    if not ws:
        return None
    durs = np.array([sf.info(p).duration for p in ws])
    return float(durs.min()), float(durs.mean()), float(durs.max())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--character', required=True)
    ap.add_argument('--lang', default='ja')
    ap.add_argument('--skip-existing', action='store_true')
    ap.add_argument('--only-long', action='store_true', help='只处理原版均值 >= 0.45s 的分类')
    ap.add_argument('--only-short', action='store_true', help='只处理原版均值 < 0.45s 的分类')
    args = ap.parse_args()

    hm = json.load(open(os.path.join(ROOT, 'work', 'metadata', 'battle_hash_map.json'),
                        encoding='utf-8'))

    targets = []
    for ev, hashes in hm.items():
        st = orig_dur_stats(ev)
        if st is None:
            print('[跳过] %s: orig_battle 无音频' % ev)
            continue
        dmin, dmean, dmax = st
        if args.only_long and dmean < 0.45:
            continue
        if args.only_short and dmean >= 0.45:
            continue
        out_dir = os.path.join(ROOT, 'voice_bank', args.character, 'battle', ev)
        have = len([f for f in os.listdir(out_dir) if f.endswith('.wav')]) if os.path.isdir(out_dir) else 0
        targets.append((ev, len(hashes), dmin, dmean, dmax, have))

    targets.sort(key=lambda x: x[3])
    print('待处理分类: %d  总 hash: %d\n' % (len(targets), sum(t[1] for t in targets)))

    for ev, need, dmin, dmean, dmax, have in targets:
        if args.skip_existing and have >= need:
            print('[已有] %s: %d/%d' % (ev, have, need))
            continue
        lo = max(0.10, round(dmin - 0.01, 2))
        hi = max(lo + 0.05, round(dmax + 0.05, 2))
        cmd = [sys.executable, os.path.join(ROOT, 'tools', 'battle_slice_from_plot.py'),
               '--character', args.character, '--lang', args.lang,
               '--event', ev, '--count', str(need),
               '--dur-min', str(lo), '--dur-max', str(hi)]
        # 长音分类：剧情音频里没有 1s 以上的纯气流段，只能放宽到
        # “允许低语/连贯词句”。时长下限也压到 0.5s，否则切不满。
        if dmean >= 0.45:
            lo = max(0.40, round(min(0.55, dmean * 0.6), 2))
            cmd[cmd.index('--dur-min') + 1] = str(lo)
            cmd += ['--centroid-max', '8000',
                    '--flatness-max', '0.60',
                    '--lowratio-max', '0.200',
                    '--rms-min', '0.008',
                    '--env-max', '9.0']
        print('--- %s  需 %d 条  原版 %.3f~%.3f(均值 %.3f)  切 %.2f~%.2fs'
              % (ev, need, dmin, dmax, dmean, lo, hi))
        r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
        out = (r.stdout or '') + (r.stderr or '')
        for line in out.strip().splitlines()[-3:]:
            safe = line.encode('utf-8', errors='replace').decode('utf-8', errors='replace')
            print('   ', safe)
        if r.returncode != 0:
            print('    !! 失败 returncode=%d' % r.returncode)


if __name__ == '__main__':
    main()
