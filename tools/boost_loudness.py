# -*- coding: utf-8 -*-
# 全局音频响度最大化与人声穿透力增强器
import glob, os, wave, argparse, sys
import numpy as np
if __package__:
    from .build_guard import character_arg
else:
    from build_guard import character_arg

try: sys.stdout.reconfigure(encoding='utf-8')
except Exception: pass

# 项目根目录由脚本自身位置推导，不假设本机安装路径
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

parser = argparse.ArgumentParser()
parser.add_argument('--character', type=character_arg, default='default', help="角色标识（对应 work/{character}/battle/wav）")
parser.add_argument('--dir', default=None, help="显式指定目标音频目录")
parser.add_argument('--peak-db', type=float, default=-6.3,
                    help="峰值上限 dBFS（默认 -6.3，人声略高于原版但不抢戏；设 -0.3 可拉满动态范围）")
parser.add_argument('--drive', type=float, default=1.3,
                    help="tanh 软压限驱动因子（默认 1.3，越大感知响度越高、失真也越多）")
parser.add_argument('--skip-events', default='',
                    help="逗号分隔的分类目录名（大小写不敏感），这些分类不做响度增强，保持素材原音量；默认空=全部处理")
parser.add_argument('--match-orig', default='',
                    help="逗号分隔的分类目录名（大小写不敏感）：这些分类不做增强，而是整类加一个固定增益，"
                         "使「发声段 RMS 均值」与游戏原版同分类一致（原版读 --orig-dir）；默认空=不启用")
parser.add_argument('--orig-dir', default='work/orig_battle',
                    help="游戏原版战斗语音目录（<分类>/wav/*(Chinese).wav），供 --match-orig 取目标响度")
parser.add_argument('--match-peak-cap', type=float, default=-1.0,
                    help="--match-orig 增益后的峰值上限 dBFS（默认 -1.0，防削波）")
parser.add_argument('--match-mode', choices=['slot', 'class'], default='slot',
                    help="--match-orig 对齐粒度：slot=逐条对齐该槽位 Hash 对应的原版媒体（默认）；class=整类一个增益")
args = parser.parse_args()

target_dir = args.dir or f"work/{args.character}/battle/wav"
wav_files = glob.glob(f"{target_dir}/*/*.wav")
if not wav_files:
    print(f"错误: [{args.character}] 在 {target_dir} 下未找到任何 wav。")
    print("提示: 确认角色标识正确，且素材已放入 voice_bank/<角色>/battle/<事件>/")
    sys.exit(1)
skip_set = {s.strip().lower() for s in args.skip_events.split(',') if s.strip()}
if skip_set:
    skipped = [p for p in wav_files if os.path.basename(os.path.dirname(p)).lower() in skip_set]
    wav_files = [p for p in wav_files if os.path.basename(os.path.dirname(p)).lower() not in skip_set]
    hit = sorted({os.path.basename(os.path.dirname(p)) for p in skipped})
    print(f"跳过响度增强: {len(skipped)} 条，分类 {len(hit)}/{len(skip_set)} 个: {', '.join(hit)}")
    if len(hit) != len(skip_set):
        print(f"[警告] 有 {len(skip_set) - len(hit)} 个 --skip-events 分类在 {target_dir} 下没找到")
def _read(p):
    with wave.open(p, 'r') as wf:
        if wf.getsampwidth() != 2:
            raise SystemExit(f"错误: 仅支持 16-bit wav: {p}")
        sr, ch = wf.getframerate(), wf.getnchannels()
        x = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float64)
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    return sr, x

def _active_rms_db(x):
    # 发声段 RMS：10ms 帧，只计 >峰值-40dB 的帧，排除补的静音
    pk = np.abs(x).max()
    if pk < 1e-4:
        return None
    f = 480; n = len(x) // f
    if n == 0:
        return 20 * np.log10(np.sqrt((x ** 2).mean()) / 32768.0)
    fr = np.sqrt((x[:n * f].reshape(n, f) ** 2).mean(axis=1))
    act = fr[fr > pk * 0.01]
    return 20 * np.log10(np.sqrt((act ** 2).mean()) / 32768.0)

match_set = {s.strip().lower() for s in args.match_orig.split(',') if s.strip()}
if match_set:
    by_ev = {}
    for p in wav_files:
        ev = os.path.basename(os.path.dirname(p))
        if ev.lower() in match_set:
            by_ev.setdefault(ev, []).append(p)
    wav_files = [p for p in wav_files if os.path.basename(os.path.dirname(p)).lower() not in match_set]
    if len(by_ev) != len(match_set):
        print(f"[警告] 有 {len(match_set) - len(by_ev)} 个 --match-orig 分类在 {target_dir} 下没找到")
    orig_dirs = {d.lower(): d for d in os.listdir(args.orig_dir)} if os.path.isdir(args.orig_dir) else {}
    cap_val = 32768.0 * (10 ** (args.match_peak_cap / 20.0))
    print(f"按游戏原版对齐响度（{args.match_mode}）: {sum(len(v) for v in by_ev.values())} 条 / {len(by_ev)} 类（原版目录 {args.orig_dir}）")

def _write(p, sr, y):
    with wave.open(p, 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(y.tobytes())

def _slot_orig_wavs(ev, od):
    # 槽位 Hash -> 事件 json 中文 Media 序号 -> 原版 wav（文件名 NNN_<DebugName> (Chinese).wav）
    import json
    hm = json.load(open('work/metadata/battle_hash_map.json', encoding='utf-8'))
    hm = {k.lower(): v for k, v in hm.items()}
    ej = os.path.join('work/metadata/events', f'{od}.json')
    if ev.lower() not in hm or not os.path.isfile(ej):
        raise SystemExit(f"错误: 逐条对齐需要 {ev} 的 battle_hash_map 条目和 {ej}")
    langs = json.load(open(ej, encoding='utf-8'))[0]['EventCookedData']['EventLanguageMap']
    media = [l for l in langs if l['Key']['LanguageName'] == 'Chinese'][0]['Value']['Media']
    owavs = sorted(glob.glob(os.path.join(args.orig_dir, od, 'wav', '*(Chinese).wav')))
    if len(owavs) != len(media):
        raise SystemExit(f"错误: {ev} 原版中文 wav {len(owavs)} 条与事件 Media {len(media)} 条数量不符")
    by_hash = {}
    for m, w in zip(media, owavs):
        dbg = os.path.splitext(m['DebugName'].split(chr(92))[-1])[0]
        if dbg not in os.path.basename(w):
            raise SystemExit(f"错误: {ev} 原版 wav 顺序与事件 Media 不符: {dbg} vs {os.path.basename(w)}")
        by_hash[str(m['PackagedFile']['Hash'])] = w
    out = []
    for h in hm[ev.lower()]:
        if h not in by_hash:
            raise SystemExit(f"错误: {ev} 槽位 Hash {h} 在事件中文 Media 中找不到")
        out.append((h, by_hash[h]))
    return out

if match_set and args.match_mode == 'slot':
    for ev, files in sorted(by_ev.items()):
        od = orig_dirs.get(ev.lower())
        if not od:
            print(f"错误: --match-orig 分类 {ev} 在 {args.orig_dir} 下找不到原版目录")
            sys.exit(1)
        slots = _slot_orig_wavs(ev, od)
        files = sorted(files)  # 与打包器 sorted() 取素材的顺序一致：第 i 个文件 -> 第 i 个槽位
        if len(files) != len(slots):
            print(f"错误: {ev} 素材 {len(files)} 条与槽位 {len(slots)} 个不符，无法逐条对齐")
            sys.exit(1)
        gains, ncap = [], 0
        for p, (h, ow) in zip(files, slots):
            tgt = _active_rms_db(_read(ow)[1])
            sr, x = _read(p)
            cur = _active_rms_db(x)
            if tgt is None or cur is None:
                print(f"  [跳过] {ev}/{os.path.basename(p)}: 原版或素材为静音")
                continue
            g_db = tgt - cur
            pk = np.abs(x).max()
            if pk * 10 ** (g_db / 20) > cap_val:
                g_db = 20 * np.log10(cap_val / pk)
                ncap += 1
            _write(p, sr, np.clip(np.round(x * 10 ** (g_db / 20)), -32768, 32767).astype(np.int16))
            gains.append(g_db)
        print(f"  {ev}: {len(gains)} 条逐条对齐，增益 {min(gains):+5.1f} ~ {max(gains):+5.1f} dB"
              + (f"，其中 {ncap} 条受峰值上限 {args.match_peak_cap} dB 限制" if ncap else ''))

for ev, files in (sorted(by_ev.items()) if match_set and args.match_mode == 'class' else []):
        od = orig_dirs.get(ev.lower())
        ofiles = glob.glob(os.path.join(args.orig_dir, od, 'wav', '*(Chinese).wav')) if od else []
        if not ofiles:
            print(f"错误: --match-orig 分类 {ev} 在 {args.orig_dir} 下找不到原版中文 wav，无法对齐")
            sys.exit(1)
        tgt = [v for v in (_active_rms_db(_read(f)[1]) for f in ofiles) if v is not None]
        data = [(p, *_read(p)) for p in files]
        cur = [v for v in (_active_rms_db(x) for _, _, x in data) if v is not None]
        gain_db = float(np.mean(tgt) - np.mean(cur))
        max_pk = max(np.abs(x).max() for _, _, x in data)
        capped = ''
        if max_pk * 10 ** (gain_db / 20) > cap_val:
            gain_db = float(20 * np.log10(cap_val / max_pk))
            capped = f'（受峰值上限 {args.match_peak_cap} dB 限制）'
        g = 10 ** (gain_db / 20)
        for p, sr, x in data:
            _write(p, sr, np.clip(np.round(x * g), -32768, 32767).astype(np.int16))
        print(f"  {ev}: 原版 {np.mean(tgt):6.1f} dB / 素材 {np.mean(cur):6.1f} dB -> 增益 {gain_db:+5.1f} dB{capped}")

print(f"[{args.character}] 待处理音频数: {len(wav_files)} (目录: {target_dir})")

# 目标参数（可用命令行覆盖，不写死到具体角色）
TARGET_PEAK_DB = args.peak_db
DRIVE = args.drive
print(f"峰值上限: {TARGET_PEAK_DB} dBFS   压限驱动: {DRIVE}")

processed = 0
for p in wav_files:
    with wave.open(p, 'r') as wf:
        sr = wf.getframerate()
        nframes = wf.getnframes()
        d = np.frombuffer(wf.readframes(nframes), dtype=np.int16).astype(np.float64)
    
    if len(d) == 0:
        continue

    # 1. 计算当前峰值与 RMS
    current_peak = np.abs(d).max()
    if current_peak < 1e-4:
        continue
    current_rms = np.sqrt((d ** 2).mean())

    # 避免重复叠加放大: 如果已经达到或超过目标峰值，跳过
    target_peak_val = 32768.0 * (10 ** (TARGET_PEAK_DB / 20.0))
    if current_peak >= target_peak_val * 0.98:
        # 已达标则不增益，但仍需保证不超过目标峰值（超过则衰减）
        if current_peak > target_peak_val:
            gain = target_peak_val / current_peak
            d_boost = d * gain
            norm = d_boost / target_peak_val
            drive = DRIVE
            saturated = np.tanh(norm * drive) / np.tanh(drive)
            final_d = np.clip(saturated * target_peak_val, -32500, 32500).astype(np.int16)
            with wave.open(p, 'wb') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(final_d.tobytes())
            processed += 1
        continue
    gain = target_peak_val / current_peak
    d_boost = d * gain
    
    # 3. 软压限 (Soft Clipping): 使用双曲正切软削波，增加感知响度同时绝无爆音硬破音
    # 适度压缩动态，使弱音部分音量更加饱满扎实
    # 将振幅归一化到 [-1, 1] 做 tanh 压限，再放大回 16-bit
    norm = d_boost / target_peak_val
    # 驱动因子（轻度饱和，带来丰富中频谐波和力量感；可由 --drive 覆盖）
    drive = DRIVE
    saturated = np.tanh(norm * drive) / np.tanh(drive)
    final_d = saturated * target_peak_val
    
    final_d = np.clip(final_d, -32500, 32500).astype(np.int16)
    
    with wave.open(p, 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(final_d.tobytes())
    
    processed += 1

print(f"已全部完成响度增强: {processed} 条音频")
