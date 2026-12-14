# -*- coding: utf-8 -*-
# 剧情配音抽卡评估器：给定同一条台词的多个候选 wav，按「有声时长 vs 目标时长」打分
# 判定口径与游戏一致：MaximumDuration 是播放硬上限，超了会被截断，所以宁可略短不可略长
import json, subprocess, sys, os, io
import numpy as np

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
FF = os.environ.get('PBZ_FFMPEG') or 'ffmpeg'   # 由 env.ps1 的 PBZ_FFMPEG 提供，缺则走 PATH


def decode(path):
    r = subprocess.run([FF, '-v', 'error', '-i', path, '-ac', '1', '-ar', '16000',
                        '-f', 's16le', '-'], capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode('utf-8', 'replace')[:300])
    return np.frombuffer(r.stdout, dtype='<i2').astype(np.float32) / 32768.0


def active_span(x, frame_ms=20, rel_db=-32.0, floor_db=-55.0):
    """有声段时长（秒）：短时 RMS 超过峰值 rel_db 的第一帧到最后一帧。"""
    hop = int(16000 * frame_ms / 1000)
    n = len(x) // hop
    if n < 2:
        return 0.0
    rms = np.sqrt(np.mean(x[:n * hop].reshape(n, hop) ** 2, axis=1))
    db = 20 * np.log10(np.maximum(rms, 1e-9))
    active = np.where(db >= max(float(db.max()) + rel_db, floor_db))[0]
    if len(active) == 0:
        return 0.0
    return (active[-1] - active[0] + 1) * frame_ms / 1000.0


def score(path, target):
    """返回 (有声时长, 比率, 评分)。评分越低越好。"""
    x = decode(path)
    span = active_span(x)
    ratio = span / target
    if ratio > 1.0:
        # 超上限：会被截断，重罚（超出越多越差）
        return span, ratio, 100.0 + (ratio - 1.0) * 100
    if ratio < 0.55:
        return span, ratio, 50.0 + (0.55 - ratio) * 100
    if ratio < 0.80:
        # 偏短：句末留白偏多，扣分但可接受
        return span, ratio, (0.80 - ratio) * 10
    # 0.80~1.00 是最佳区间，越接近 0.97 越好（留一点尾音余量）
    return span, ratio, abs(0.97 - ratio) * 20


def pick(cands, target, verbose=True):
    rows = []
    for p in cands:
        if not os.path.exists(p):
            continue
        try:
            span, ratio, sc = score(p, target)
        except Exception as e:
            rows.append((p, None, None, 999.0, str(e)))
            continue
        rows.append((p, span, ratio, sc, ''))
    if not rows:
        return None, []
    rows.sort(key=lambda r: r[3])          # 评分优先
    if verbose:
        for p, span, ratio, sc, err in rows:
            if err:
                print(f'  {os.path.basename(p):34s} 解码失败 {err}')
            else:
                mark = ' ← 选' if p == rows[0][0] else ''
                print(f'  {os.path.basename(p):34s} 有声 {span:5.2f}s '
                      f'比率 {ratio:5.3f} 评分 {sc:6.2f}{mark}')
    return rows[0][0], rows


if __name__ == '__main__':
    # 用法: plot_pick.py <目标秒> <候选1> <候选2> ...
    target = float(sys.argv[1])
    best, _ = pick(sys.argv[2:], target)
    print(f'\n最佳: {best}')
