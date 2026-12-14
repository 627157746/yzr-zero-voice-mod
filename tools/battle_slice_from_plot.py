# -*- coding: utf-8 -*-
"""
从角色剧情音频（voice_bank/{character}/plot/{lang}/）中自动切片，
为"极短气流音"类战斗槽位（时长 < 0.4s 的非语义发声）提供素材。

原理：
  剧情音频里存在大量语句间的喘息、吸气、叹气、尾音衰减段。
  这些段落在能量包络上表现为"低而持续的气流"，与战斗闭气音质感接近，
  且音色 100% 是目标角色（非 TTS 合成、非 RVC 转换）。

输出：work/{character}/battle_slices/batch_*/{event_name}/{序号}.wav
      每条切片按需求时长裁剪，保持原始采样率，避免二次重采样。
"""
import argparse
import os
import sys
import tempfile
from pathlib import Path
if __package__:
    from . import build_guard as guard
else:
    import build_guard as guard

import numpy as np
import soundfile as sf

try: sys.stdout.reconfigure(encoding='utf-8')
except Exception: pass


def spectral_features(chunk, sr):
    """谱质心(Hz)、谱平坦度、200Hz 以下能量占比。

    三者分工：
      centroid  高 -> 高频噪声（卩音/摩抦）
      flatness  极低 -> 浊音元音；过高 -> 宽频噪
      lowratio  高 -> 存在明显基频，即“有人在发音”而非纯气流
    """
    if len(chunk) < 32:
        return 0.0, 1.0, 1.0
    win = chunk * np.hanning(len(chunk))
    S = np.abs(np.fft.rfft(win))
    total = S.sum()
    if total <= 0:
        return 0.0, 1.0, 1.0
    freqs = np.fft.rfftfreq(len(chunk), 1.0 / sr)
    centroid = float((S * freqs).sum() / total)
    P = (S ** 2) / (total ** 2 + 1e-12)
    flatness = float(np.exp(np.mean(np.log(P + 1e-12))) / (np.mean(P) + 1e-12))
    lowratio = float(S[freqs < 200.0].sum() / total)
    return centroid, flatness, lowratio


def envelope_stability(chunk, sr):
    """时域包络稳定性：分帧 RMS 的“最高/均值”比。

    气流声的能量在时间上应是平缓的；若存在孤立尖峰（釉音爆破、
    剪辑接缝、瞬时噪），该值会显著偏高，听感为“啪”或“断掉”。
    """
    fl = max(int(sr * 0.005), 8)
    n = len(chunk) // fl
    if n < 3:
        return 99.0
    seg = chunk[: n * fl].reshape(n, fl)
    r = np.sqrt(np.mean(seg ** 2, axis=1))
    if r.mean() <= 0:
        return 99.0
    return float(r.max() / r.mean())


def find_breath_segments(signal, sr, min_dur, max_dur, target_dur=None, rng=None,
                         centroid_max=4600.0, flatness_max=0.14,
                         lowratio_max=0.010, rms_min=0.030, env_max=3.2):
    """
    在信号中寻找符合"气流"特征的片段：
      - 能量在 min_db ~ max_db 之间（不是满音量语音，也不是静音）
      - 无强烈周期性（不是浊音元音）
      - 时长落在 [min_dur, max_dur]
    """
    frame = int(sr * 0.01)
    hop = int(sr * 0.01)
    if len(signal) < frame * 3:
        return []

    n = (len(signal) - frame) // hop + 1
    rms = np.empty(n)
    zcr = np.empty(n)
    for i in range(n):
        seg = signal[i * hop: i * hop + frame]
        rms[i] = np.sqrt(np.mean(seg ** 2))
        zcr[i] = np.mean(np.abs(np.diff(np.sign(seg))) > 0)

    if not np.any(rms > 0):
        return []
    db = 20 * np.log10(np.maximum(rms, 1e-8))
    peak_db = float(np.max(db))

    # 气流段：比峰值低 12~40dB，且零交叉率偏高（气声/噪声性强）
    lo = peak_db - 40.0
    hi = peak_db - 10.0
    mask = (db > lo) & (db < hi) & (zcr > 0.04)

    segs = []
    start = None
    for i, ok in enumerate(mask):
        if ok and start is None:
            start = i
        elif not ok and start is not None:
            segs.append((start, i))
            start = None
    if start is not None:
        segs.append((start, n))

    out = []
    for a, b in segs:
        t0 = a * hop / sr
        t1 = min(b * hop / sr, len(signal) / sr)
        dur = t1 - t0
        if dur < min_dur:
            continue
        # 在 [min_dur, min(max_dur, 实际时长)] 内随机取长度，制造自然时长差异
        hi = min(max_dur, dur)
        chosen = rng.uniform(min_dur, hi) if rng is not None else (min_dur + hi) / 2
        need = max(int(chosen * sr), int(min_dur * sr))
        s_idx = int(t0 * sr)
        if s_idx + need > len(signal):
            s_idx = max(0, len(signal) - need)
        chunk = signal[s_idx: s_idx + need]
        if len(chunk) < need:
            continue
        # 谱筛选：排除高频噪声（卩音/唇齿摩抦）与过宽的宽频噪
        cen, fla, lowr = spectral_features(chunk, sr)
        if cen > centroid_max or fla > flatness_max:
            continue
        # 音量下限：太轻的切片听感像“远处杂音”
        if float(np.sqrt(np.mean(chunk ** 2))) < rms_min:
            continue
        # 低频占比上限：200Hz 以下能量过高说明是浊音（有人在发音），不是纯气流
        if lowr > lowratio_max:
            continue
        # 时域包络稳定性：排除含孤立尖峰（濴破音/接缝）的切片
        if envelope_stability(chunk, sr) > env_max:
            continue
        # 淡入淡出，防爆音
        fade = min(int(0.004 * sr), len(chunk) // 4)
        if fade > 4:
            w = np.linspace(0, 1, fade)
            chunk[:fade] *= w
            chunk[-fade:] *= w[::-1]
        out.append(chunk)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--character', required=True, type=guard.character_arg)
    ap.add_argument('--lang', choices=['zh', 'ja'], default='ja')
    ap.add_argument('--event', required=True, help='战斗事件名')
    ap.add_argument('--count', type=int, required=True, help='需要多少条切片')
    ap.add_argument('--dur-min', type=float, default=0.12)
    ap.add_argument('--dur-max', type=float, default=0.40)
    ap.add_argument('--seed', type=int, default=20260101)
    ap.add_argument('--out-root', type=Path, help='候选根目录，事件子目录须为新目录')
    ap.add_argument('--centroid-max', type=float, default=4600.0)
    ap.add_argument('--flatness-max', type=float, default=0.14)
    ap.add_argument('--lowratio-max', type=float, default=0.010)
    ap.add_argument('--rms-min', type=float, default=0.030)
    ap.add_argument('--env-max', type=float, default=3.2)
    args = ap.parse_args()
    if args.count <= 0 or not 0 < args.dur_min <= args.dur_max:
        ap.error('数量须为正整数，切片时长范围须有效')
    if args.event not in guard.battle_map():
        ap.error('请指定战斗槽位表中的完整事件名')
    if args.out_root and args.out_root.resolve().is_relative_to(guard.ROOT / 'voice_bank'):
        ap.error('请在 voice_bank 以外输出候选，试听后用 battle_archive.py 归档')

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src_dir = os.path.join(root, 'voice_bank', args.character, 'plot', args.lang)
    if not os.path.isdir(src_dir):
        print(f'错误: 剧情音频目录不存在 {src_dir}')
        sys.exit(1)

    files = sorted(
        os.path.join(src_dir, f) for f in os.listdir(src_dir) if f.lower().endswith('.wav')
    )
    if not files:
        print(f'错误: {src_dir} 下没有 wav')
        sys.exit(1)

    import random
    rng = random.Random(args.seed)

    collected = []
    for p in files:
        if len(collected) >= args.count:
            break
        try:
            data, sr = sf.read(p, dtype='float32')
        except (OSError, RuntimeError) as exc:
            sys.exit(f'无法读取剧情 WAV {p}：{exc}')
        if data.ndim > 1:
            data = data.mean(axis=1)
        if sr <= 0 or len(data) < int(0.3 * sr):
            continue
        for chunk in find_breath_segments(
                data, sr, args.dur_min, args.dur_max, rng=rng,
                centroid_max=args.centroid_max, flatness_max=args.flatness_max,
                lowratio_max=args.lowratio_max, rms_min=args.rms_min,
                env_max=args.env_max):
            collected.append((chunk, sr, os.path.basename(p)))
            if len(collected) >= args.count:
                break

    if len(collected) < args.count:
        sys.exit(f'只找到 {len(collected)} 条，目标 {args.count} 条，未写入。请调整数量或补充素材')

    out_root = args.out_root
    if out_root is None:
        base = guard.ROOT / 'work' / args.character / 'battle_slices'
        base.mkdir(parents=True, exist_ok=True)
        out_root = Path(tempfile.mkdtemp(prefix='batch_', dir=base))
    out_dir = out_root / args.event
    if out_dir.resolve().is_relative_to(guard.ROOT / 'voice_bank') or out_dir.exists():
        sys.exit(f'候选目录已存在或位于音色库中，请指定新目录：{out_dir}')
    out_dir.mkdir(parents=True)
    for i, (chunk, sr, src) in enumerate(collected):
        outp = os.path.join(out_dir, f'{i:03d}.wav')
        sf.write(outp, chunk, sr, subtype='PCM_16')
    print(f'[{args.event}] 切出 {len(collected)} 条 -> {out_dir}')
    print('请先试听，再通过 battle_archive.py 归档')


if __name__ == '__main__':
    main()
