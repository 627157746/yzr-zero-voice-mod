# -*- coding: utf-8 -*-
# 剧情配音重采样/变速工具：把任意 TTS 输出对齐到「原版有声时长」并补齐到事件目标时长
#
# 对齐基准选择说明：
#   - MaximumDuration 是播放硬上限，含句尾留白，不等于实际说话长度
#   - 原版 wem 的「有声段」(RMS 超峰值 -32dB 的首尾区间) 才是真实说话节奏
#   - 因此变速目标是「原版有声时长」，最后再补静音到 MaximumDuration
import json, os, subprocess, sys, io
import numpy as np

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

FFMPEG = os.environ.get('PBZ_FFMPEG') or 'ffmpeg'
FFPROBE = os.environ.get('PBZ_FFPROBE') or 'ffprobe'
VGM = r'tools\vgmstream\vgmstream-cli.exe'
SR = 48000


def dur(path):
    out = subprocess.run([FFPROBE, '-v', 'error', '-show_entries', 'format=duration',
                          '-of', 'csv=p=0', path], capture_output=True, text=True).stdout.strip()
    return float(out)


def ff(args):
    r = subprocess.run([FFMPEG, '-y', '-v', 'error'] + args, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[:400])


def decode(path):
    """解码成 16k mono float，供包络分析。wem 用 vgmstream，其它用 ffmpeg。"""
    tmp = None
    src = path
    if path.lower().endswith('.wem'):
        tmp = '.tmp/_dec.wav'
        subprocess.run([VGM, '-o', tmp, path], capture_output=True)
        src = tmp
    r = subprocess.run([FFMPEG, '-v', 'error', '-i', src, '-ac', '1', '-ar', '16000',
                        '-f', 's16le', '-'], capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode('utf-8', 'replace')[:300])
    return np.frombuffer(r.stdout, dtype='<i2').astype(np.float32) / 32768.0


def active_span(x, frame_ms=20, rel_db=-32.0, floor_db=-55.0):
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


def tempo_chain(ratio):
    """atempo 单次限 0.5~2.0，超出则串联。ratio = 原长/目标长，>1 加快，<1 放慢。"""
    parts = []
    r = ratio
    while r > 2.0:
        parts.append(2.0)
        r /= 2.0
    while r < 0.5:
        parts.append(0.5)
        r /= 0.5
    parts.append(r)
    return ','.join(f'atempo={p:.6f}' for p in parts)


def fit(src, dst, orig_wem, target, max_tempo=1.45, min_tempo=0.62):
    """把 src 对齐到原版节奏并补到 target 秒。返回统计字典。"""
    x = decode(src)
    tts_span = active_span(x)
    ref_span = active_span(decode(orig_wem))
    if ref_span <= 0 or tts_span <= 0:
        raise RuntimeError(f'无法测量有声段: tts={tts_span:.2f} ref={ref_span:.2f}')

    ratio = tts_span / ref_span          # >1 说明 TTS 更长，需要加快
    clamped = min(max(ratio, min_tempo), max_tempo)

    # 1) 变速到接近原版节奏
    if abs(clamped - 1.0) < 0.015:
        ff(['-i', src, '-ar', str(SR), '-ac', '1', '-c:a', 'pcm_s16le', dst])
        chain = 'none'
    else:
        chain = tempo_chain(clamped)
        ff(['-i', src, '-af', chain, '-ar', str(SR), '-ac', '1',
            '-c:a', 'pcm_s16le', dst])

    # 2) 裁首尾静音，只留有声音 + 30ms 余量
    x2 = decode(dst)
    hop = 320
    n = len(x2) // hop
    rms = np.sqrt(np.mean(x2[:n * hop].reshape(n, hop) ** 2, axis=1))
    db = 20 * np.log10(np.maximum(rms, 1e-9))
    a = np.where(db >= max(float(db.max()) - 32, -55))[0]
    head = max(0.0, a[0] * 0.02 - 0.03)
    tail = min(dur(dst), (a[-1] + 1) * 0.02 + 0.03)
    ff(['-ss', f'{head:.4f}', '-t', f'{tail - head:.4f}', '-i', dst,
        '-ar', str(SR), '-ac', '1', '-c:a', 'pcm_s16le', dst + '.t.wav'])
    os.replace(dst + '.t.wav', dst)

    # 3) 补静音到 target（超了则裁，理论上不该超）
    got = dur(dst)
    if got > target:
        ff(['-i', dst, '-t', f'{target:.6f}', '-ar', str(SR), '-ac', '1',
            '-c:a', 'pcm_s16le', dst + '.x.wav'])
        os.replace(dst + '.x.wav', dst)
    else:
        ff(['-i', dst, '-af', f'apad=pad_dur={target - got:.6f}', '-t', f'{target:.6f}',
            '-ar', str(SR), '-ac', '1', '-c:a', 'pcm_s16le', dst + '.x.wav'])
        os.replace(dst + '.x.wav', dst)

    return {'tts_span': round(tts_span, 3), 'ref_span': round(ref_span, 3),
            'ratio': round(ratio, 3), 'applied': round(clamped, 3),
            'chain': chain, 'final': round(dur(dst), 3), 'target': target,
            'pad': round(max(0.0, target - (got if got <= target else target)), 3)}


if __name__ == '__main__':
    if len(sys.argv) >= 5:
        # 单条模式: plot_fit.py <tts> <dst> <orig_wem> <target>
        print(fit(sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])))
        sys.exit(0)

    # 批量模式：按 manifest + 选卡结果对齐
    man = {x['event'].replace('Vo_Plot_', ''): x
           for x in json.load(open('work/plot/pilot_manifest.json', encoding='utf-8'))}
    picks = json.load(open('work/plot/picks.json', encoding='utf-8'))
    os.makedirs('work/plot/aligned', exist_ok=True)
    rep = []
    for tag, src in picks.items():
        x = man[tag]
        dst = f'work/plot/aligned/{tag}.wav'
        info = fit(src, dst, f'work/plot/orig_wem/{tag}.wem', x['maxDur'])
        print(f'{tag:26s} TTS={info["tts_span"]:5.2f}s 原版={info["ref_span"]:5.2f}s '
              f'变速={info["applied"]:.3f}x → {info["final"]:5.2f}s / 上限 {x["maxDur"]:.2f}s')
        rep.append({'tag': tag, 'src': src, **info})
    json.dump(rep, open('work/plot/align_report.json', 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
