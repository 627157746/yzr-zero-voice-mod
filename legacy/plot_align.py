# -*- coding: utf-8 -*-
# 剧情语音时长对齐：把 TTS 输出压到事件 MaximumDuration 内，并重采样成游戏规格
# 策略：首尾静音裁剪 → 轻微变速(atempo) → 48kHz 单声道 → 恰好等于目标时长
import json, os, subprocess, sys, io

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

FFMPEG = os.environ.get('PBZ_FFMPEG') or 'ffmpeg'
FFPROBE = os.environ.get('PBZ_FFPROBE') or 'ffprobe'
SR = 48000


def dur(path):
    out = subprocess.run([FFPROBE, '-v', 'error', '-show_entries', 'format=duration',
                          '-of', 'csv=p=0', path], capture_output=True, text=True).stdout.strip()
    return float(out)


def ff(args):
    r = subprocess.run([FFMPEG, '-y', '-v', 'error'] + args, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[:500])


def head_tail_silence(path, frame_ms=20, rel_db=-32.0, floor_db=-55.0):
    """用短时 RMS 能量包络找首尾有声边界，返回 (首有声起点, 尾有声结束, 总长)。

    不用 silencedetect：它只看「静音段」，遇到 TTS 尾部残噪（低能量但高于阈值）
    会误判为语音，导致砍不干净；短句上尤其明显。
    """
    import numpy as np
    r = subprocess.run([FFMPEG, '-v', 'error', '-i', path, '-ac', '1', '-ar', '16000',
                        '-f', 's16le', '-'], capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode('utf-8', 'replace')[:300])
    x = np.frombuffer(r.stdout, dtype='<i2').astype(np.float32) / 32768.0
    total = dur(path)
    if len(x) == 0:
        return 0.0, total, total

    hop = int(16000 * frame_ms / 1000)
    n = len(x) // hop
    if n < 2:
        return 0.0, total, total
    rms = np.sqrt(np.mean(x[:n * hop].reshape(n, hop) ** 2, axis=1))
    db = 20 * np.log10(np.maximum(rms, 1e-9))
    peak = float(db.max())
    thr = max(peak + rel_db, floor_db)
    active = np.where(db >= thr)[0]
    if len(active) == 0:
        return 0.0, total, total
    t0 = active[0] * frame_ms / 1000.0
    t1 = min(total, (active[-1] + 1) * frame_ms / 1000.0)
    return t0, t1, total


def align(src, dst, target, max_speedup=1.35):
    """把 src 对齐到 target 秒，输出 48k mono s16 wav。

    对齐策略（剧情语音与战斗语音的关键差异）：
    - 只保证不超上限：超过 target 才用力压缩，压缩比封顶 1.30（再快就难听懂）
    - 不强行拉长：TTS 念得快就让它快，不为了填满 target 去降速拖沓
      原版 MaximumDuration 普遍比实际语音长 0.1~0.3s（句末留白），
      刚性拉伸会把 1.2~1.8 倍放慢套到正常台词上
    - 最终用静音补齐到 target，保证 ublk 里占位与事件时长严格一致
    """
    raw = dur(src)
    # 1) 按能量包络裁掉首尾无声段，中间停顿保留（剧情台词的自然断句要留着）
    head, tail, _ = head_tail_silence(src)
    pad = 0.03
    start = max(0.0, head - pad)
    length = max(0.05, tail - start + pad)
    tmp = dst + '.trim.wav'
    ff(['-ss', f'{start:.4f}', '-t', f'{length:.4f}', '-i', src,
        '-ar', str(SR), '-ac', '1', '-c:a', 'pcm_s16le', tmp])
    trimmed = dur(tmp)

    # 2) 只在超上限时压缩（速度比 = 原长/目标，>1 即需加快）
    ratio = trimmed / target
    if ratio > 1.001:
        speed = min(ratio, 1.30)
        ff(['-i', tmp, '-af', f'atempo={speed:.6f}',
            '-ar', str(SR), '-ac', '1', '-c:a', 'pcm_s16le', dst])
        if ratio > 1.30:
            print(f'  [警告] {os.path.basename(src)} 需 {ratio:.2f}x 才达标，已封顶 1.30x，'
                  f'仍会超上限（靠后续裁剪截断）')
    else:
        ff(['-i', tmp, '-ar', str(SR), '-ac', '1', '-c:a', 'pcm_s16le', dst])
    os.remove(tmp)

    got = dur(dst)
    # 3) 最终对齐到 target：超了裁掉，短了补静音（静音不会被听出来）
    if got > target + 0.005:
        ff(['-i', dst, '-t', f'{target:.6f}', '-ar', str(SR), '-ac', '1',
            '-c:a', 'pcm_s16le', dst + '.x.wav'])
        os.replace(dst + '.x.wav', dst)
    elif got < target - 0.005:
        gap = target - got
        ff(['-i', dst, '-af', f'apad=pad_dur={gap:.6f}', '-t', f'{target:.6f}',
            '-ar', str(SR), '-ac', '1', '-c:a', 'pcm_s16le', dst + '.x.wav'])
        os.replace(dst + '.x.wav', dst)

    return {'raw': round(raw, 3), 'trimmed': round(trimmed, 3),
            'speed': round(min(ratio, 1.30), 3) if ratio > 1.001 else 1.0,
            'final': round(dur(dst), 3), 'target': target,
            'tailPad': round(max(0.0, target - min(trimmed / max(ratio, 1e-6), trimmed)), 3)}


if __name__ == '__main__':
    man = json.load(open('work/plot/pilot_manifest.json', encoding='utf-8'))
    os.makedirs('work/plot/aligned', exist_ok=True)
    rep = []
    for x in man:
        tag = x['event'].replace('Vo_Plot_', '')
        src = f'work/plot/tts/{tag}.wav'
        if not os.path.exists(src):
            print(f'[待生成] {tag}')
            continue
        dst = f'work/plot/aligned/{tag}.wav'
        info = align(src, dst, x['maxDur'])
        print(f'{tag:26s} raw={info["raw"]:6.2f}s trim={info["trimmed"]:5.2f}s '
              f'speed={info["speed"]:.3f} → {info["final"]:5.2f}s / 目标 {x["maxDur"]:.2f}s')
        rep.append({'tag': tag, **info})
    json.dump(rep, open('work/plot/align_report.json', 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
