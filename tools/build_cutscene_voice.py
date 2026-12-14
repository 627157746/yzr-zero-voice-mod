# -*- coding: utf-8 -*-
"""
过场动画魂台词替换工具：把过场对白轨（DxStem）里魂的原声换成角色音色。

背景：
  837 条剧情清单只覆盖对话触发的台词。过场动画里魂的台词混在整段对白轨（DxStem）里，
  被切成若干小切片存进 VO_CN_Seq.ubulk，不在 837 条之内，所以剧情包默认替换不到。
  本工具在对白轨上把魂台词所在时间窗口的原声清掉、贴入新台词，再转码成切片 wem，
  由 build_mod_from_voicebank.py --type plot 自动带入剧情包。

输入：
  work/metadata/cutscene_lines.json    台词与替换窗口（仓库内；同一句可登记在多个窗口）
  work/metadata/cutscene_slices.json   切片位置与原版指纹（仓库内）
  work/metadata/raw_ubulks/            原版容器（extract_originals.py --plot-only 提取）
  voice_bank/<角色>/plot/<lang>/cutscene/<key>.wav   新台词音频，每句一个，单声道

输出：
  work/<角色>/plot/<lang>/cutscene_wem/<切片Hash>.wem   打剧情包时自动读取
  work/<角色>/plot/<lang>/cutscene_report.json          每个窗口的加速、提前开口、余量

处理规则（每个窗口）：
  - 新句去首尾静音，句内长停顿压到 0.2s，峰值对齐原句；
  - 中置声道清掉原句；与中置包络高度相关（>0.5）的声道视为对白混响，连同 0.4s 尾巴一起清掉；
    其他声道（音乐、音效）原样保留；
  - 放不下时保音高加速，最多 1.3x；仍放不下就在上一句结束 0.3s 之后提前开口；
  - 新句结束离下一句至少 0.15s；同一窗口内多句之间留 0.25s。
  静音段（cutscene_lines.json 的 mutes，魂的喘息/发力声）：
  - 不需要音频；对白声道整段清零，对白混响声道连同 0.4s 尾巴清零（不越过 next_start），其他声道不动。

用法：
  # 1. 导出待配音台词（写到 voice_bank/<角色>/plot/<lang>/cutscene/_lines.csv）
  python tools/build_cutscene_voice.py --character <角色标识> --lang ja --export-lines
  # 2. 按清单把音频放进同目录（文件名 = key.wav），然后：
  python tools/build_cutscene_voice.py --character <角色标识> --lang ja
  # 3. 正常打剧情包
  python tools/build_mod_from_voicebank.py --character <角色标识> --type plot --lang ja

需先 . .\\env.ps1（读 WWISE_CONSOLE）。
"""
import argparse, csv, functools, hashlib, json, os, shutil, struct, subprocess, sys, tempfile
from xml.sax.saxutils import escape
from pathlib import Path
from shutil import which
if __package__:
    from . import build_guard as guard
else:
    import build_guard as guard

import numpy as np
import soundfile as sf

try: sys.stdout.reconfigure(encoding='utf-8')
except Exception: pass

run = functools.partial(subprocess.run, stdin=subprocess.DEVNULL)

ROOT = Path(__file__).resolve().parents[1]
SLICES = ROOT / 'work/metadata/cutscene_slices.json'
LINES = ROOT / 'work/metadata/cutscene_lines.json'
RAW = ROOT / 'work/metadata/raw_ubulks'
VGM = ROOT / 'tools/vgmstream/vgmstream-cli.exe'
WPROJ = ROOT / 'WwiseProject/PBZVoice/PBZVoice.wproj'

SR = 48000
CENTER = 2           # 对白在中置声道
GAP_NEXT = 0.15      # 新句结束到下一句开始至少留的停顿
GAP_JOIN = 0.25      # 同一窗口内多句之间的停顿
PREV_GAP = 0.3       # 提前开口时，离上一句结束至少留的停顿
MAX_SPEED = 1.3      # 保音高加速上限
CORR_TH = 0.5        # 与中置包络相关度高于此值的声道视为对白混响
REVERB_TAIL = 0.4    # 混响声道额外清掉的尾巴（秒），不越过下一句


def die(msg):
    print('错误: ' + msg)
    sys.exit(1)


def find_ffmpeg():
    return which(os.environ.get('PBZ_FFMPEG') or 'ffmpeg')


def fit_core(y, sr, gap=0.2):
    """去首尾静音，句内超过 gap 的停顿压到 gap。"""
    hop = int(sr * 0.01)
    n = len(y) // hop
    e = np.sqrt((y[:n * hop].reshape(n, hop) ** 2).mean(1))
    idx = np.where(20 * np.log10(e + 1e-12) > -45)[0]
    if len(idx) == 0:
        raise ValueError('音频全是静音')
    runs, s = [], idx[0]
    for a, b in zip(idx[:-1], idx[1:]):
        if b - a > 1:
            runs.append((s, a + 1)); s = b
    runs.append((s, idx[-1] + 1))
    pad = int(0.04 * sr); g = np.zeros(int(gap * sr), dtype='float32')
    parts = []
    for k, (a, b) in enumerate(runs):
        if k:
            parts.append(g if (a - runs[k - 1][1]) * 0.01 > gap else y[runs[k - 1][1] * hop:a * hop])
        parts.append(y[max(0, a * hop - (pad if k == 0 else 0)):min(len(y), b * hop + (pad if k == len(runs) - 1 else 0))])
    return np.concatenate(parts).astype('float32')


def atempo(ffmpeg, z, sp, tmp):
    tin, tout = tmp / '_atempo_in.wav', tmp / '_atempo_out.wav'
    sf.write(str(tin), z, SR, subtype='FLOAT')
    run([ffmpeg, '-v', 'error', '-y', '-i', str(tin), '-filter:a', f'atempo={sp:.4f}',
                    '-ar', str(SR), '-c:a', 'pcm_f32le', str(tout)], check=True)
    r = sf.read(str(tout), dtype='float32')[0]
    tin.unlink(); tout.unlink()
    return r


def correlated_channels(x, chs):
    c = x[:, chs].mean(1); hop = int(SR * 0.05); n = len(c) // hop
    ec = np.sqrt((c[:n * hop].reshape(n, hop) ** 2).mean(1))
    out = []
    for ch in range(x.shape[1]):
        if ch in chs or np.abs(x[:, ch]).max() < 1e-4:
            continue
        ey = np.sqrt((x[:n * hop, ch].reshape(n, hop) ** 2).mean(1))
        if np.corrcoef(ey, ec)[0, 1] > CORR_TH:
            out.append(ch)
    return out


def wem_channel_config(b):
    """读 wem fmt 块里的声道配置字（低 8 位 = 声道数，高 20 位 = 声道布局掩码）。"""
    i = 12
    while i + 8 <= len(b):
        cid = b[i:i + 4]; n = int.from_bytes(b[i + 4:i + 8], 'little')
        if cid == b'fmt ':
            return int.from_bytes(b[i + 8 + 20:i + 8 + 24], 'little') if n >= 24 else None
        i += 8 + n + (n & 1)
    return None


def write_wav_layout(path, x, mask):
    """写 16bit wav；mask 非 0 时写 WAVE_FORMAT_EXTENSIBLE 并带声道布局掩码。
    vgmstream 解出的 wav 不带布局，若不补上，Wwise 会把多声道编码成“未指定布局”，游戏里静音。"""
    if not mask:
        sf.write(str(path), x, SR, subtype='PCM_16')
        return
    pcm = np.round(np.clip(x, -1.0, 1.0) * 32767).astype('<i2')
    ch = x.shape[1]; ba = ch * 2
    fmt = (struct.pack('<HHIIHHHHI', 0xFFFE, ch, SR, SR * ba, ba, 16, 22, 16, mask)
           + bytes.fromhex('0100000000001000800000aa00389b71'))   # KSDATAFORMAT_SUBTYPE_PCM
    data = pcm.tobytes()
    with open(path, 'wb') as f:
        f.write(b'RIFF' + struct.pack('<I', 4 + 8 + len(fmt) + 8 + len(data)) + b'WAVE')
        f.write(b'fmt ' + struct.pack('<I', len(fmt)) + fmt)
        f.write(b'data' + struct.pack('<I', len(data)) + data)


def load_source(ffmpeg, path, tmp):
    y, sr = sf.read(str(path), dtype='float32')
    if y.ndim > 1:
        y = y.mean(1)
    if sr != SR:
        # 采样率对齐到 48k（ffmpeg，不改时长音高）
        t = tmp / f'_sr_{path.stem}.wav'
        run([ffmpeg, '-v', 'error', '-y', '-i', str(path), '-ar', str(SR), '-ac', '1',
                        '-c:a', 'pcm_f32le', str(t)], check=True)
        y = sf.read(str(t), dtype='float32')[0]
        t.unlink()
    return y


def export_lines(lines, lang, src_dir):
    src_dir.mkdir(parents=True, exist_ok=True)
    p = src_dir / '_lines.csv'
    with open(p, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['文件名', '台词', '所在过场'])
        for x in lines:
            w.writerow([f"{x['key']}.wav", x[lang], x['stem']])
    for x in lines:
        print(f"  {x['key']}.wav  {x[lang]}")
    print(f'\n共 {len(lines)} 句，清单已写入 {p.relative_to(ROOT)}')
    print(f'把音频按"文件名"一列放进 {src_dir.relative_to(ROOT)}/ 后，去掉 --export-lines 再运行一次。')


def check_destination(out_dir, report_path, character, lang):
    if (out_dir.resolve() != out_dir or not out_dir.is_relative_to(ROOT)
            or out_dir == ROOT or out_dir == report_path or report_path.is_symlink()):
        raise ValueError('请在项目内指定独立的普通切片目录')
    known = {}
    if report_path.exists():
        old = json.loads(report_path.read_text(encoding='utf8'))
        if (old.get('character'), old.get('lang')) != (character, lang) or old.get('directory', 'cutscene_wem') != out_dir.name:
            raise ValueError(f'已有其他切片报告，请先备份并移出：{report_path}')
        known = {f"{s['hash']}.wem": s.get('sha256') for s in old['slices']}
    if out_dir.exists():
        for p in out_dir.iterdir():
            if p.is_symlink() or not p.is_file() or p.name not in known or guard.sha(p) != known[p.name]:
                raise ValueError(f'发现未登记、旧版无指纹或已修改的切片，请先备份并移出：{p}')


def main():
    ap = argparse.ArgumentParser(description='过场动画魂台词替换：生成过场切片 wem')
    ap.add_argument('--character', required=True, help='角色标识，对应 voice_bank/<角色>/')
    ap.add_argument('--lang', required=True, choices=['ja', 'zh'], help='语言')
    ap.add_argument('--src-dir', type=Path, default=None,
                    help='新台词音频目录（默认 voice_bank/<角色>/plot/<lang>/cutscene）')
    ap.add_argument('--out-dir', type=Path, default=None,
                    help='切片 wem 输出目录（默认 work/<角色>/plot/<lang>/cutscene_wem，打包器从这里读）')
    ap.add_argument('--export-lines', action='store_true', help='只导出待配音台词清单，不处理音频')
    args = ap.parse_args()
    guard.check_character(args.character)

    meta = json.loads(LINES.read_text(encoding='utf-8'))
    smeta = json.loads(SLICES.read_text(encoding='utf-8'))
    lines, blocks = meta['lines'], meta['blocks']
    mutes = meta.get('mutes', [])   # 静音段：魂的喘息/发力声，直接清掉，不配新音频
    src_dir = args.src_dir or ROOT / f'voice_bank/{args.character}/plot/{args.lang}/cutscene'
    out_dir = args.out_dir.absolute() if args.out_dir else ROOT / f'work/{args.character}/plot/{args.lang}/cutscene_wem'
    report_path = out_dir.parent / 'cutscene_report.json'

    if args.export_lines:
        export_lines(lines, args.lang, src_dir)
        return

    check_destination(out_dir, report_path, args.character, args.lang)
    (ROOT / '.tmp').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / '.tmp', prefix='cutscene_') as temp:
        build(args, src_dir, out_dir, report_path, lines, blocks, mutes, smeta, Path(temp))


def build(args, src_dir, out_dir, report_path, lines, blocks, mutes, smeta, work):
    # ---- 环境与输入检查 ----
    wc = os.environ.get('WWISE_CONSOLE', '')
    ffmpeg = find_ffmpeg()
    miss = []
    if not wc or not os.path.exists(wc): miss.append('WWISE_CONSOLE（先 . .\\env.ps1）')
    if not ffmpeg: miss.append('ffmpeg（PBZ_FFMPEG 或 PATH）')
    if not VGM.exists(): miss.append(f'vgmstream: {VGM}')
    if miss:
        die('缺少依赖：\n  - ' + '\n  - '.join(miss))
    missing = [x['key'] for x in lines if not (src_dir / f"{x['key']}.wav").exists()]
    if missing:
        die(f'{src_dir} 缺少 {len(missing)}/{len(lines)} 句音频：\n  ' + '\n  '.join(missing)
            + '\n可先加 --export-lines 导出清单。')

    inputs = guard.cutscene_sources(src_dir, {x['key'] for x in lines})
    (work / 'orig').mkdir(parents=True); (work / 'wav').mkdir(); (work / 'wem').mkdir()

    print(f'=== [1/4] 读取新台词 {len(lines)} 句：{src_dir.relative_to(ROOT) if src_dir.is_relative_to(ROOT) else src_dir}')
    src = {x['key']: load_source(ffmpeg, src_dir / f"{x['key']}.wav", work) for x in lines}

    # ---- 解出原版对白轨切片 ----
    print('=== [2/4] 解出原版对白轨切片并替换')
    by_stem = {}
    for s in smeta['slices']:
        by_stem.setdefault(s['stem'], []).append(s)
    fh, report, out_slices = {}, [], []
    cfgs = {}   # 切片 Hash -> 原版声道配置字
    mute_report = []
    for stem in sorted({b['stem'] for b in blocks} | {m['stem'] for m in mutes}):
        sl = sorted(by_stem[stem], key=lambda s: s['slice'])
        xs = []
        for s in sl:
            loc = s['loc']
            if loc not in fh:
                p = RAW / f'ProjectPBZ_Content_Wwise_{loc}.ubulk'
                if not p.exists():
                    die(f'找不到原版容器 {p}，请先运行 python tools/extract_originals.py --plot-only')
                if p.stat().st_size != smeta['original_container_size'][loc]:
                    die(f'原版容器大小与登记不符（游戏更新过？）: {p}')
                fh[loc] = open(p, 'rb')
            fh[loc].seek(s['offset']); data = fh[loc].read(s['size'])
            if hashlib.sha256(data).hexdigest() != s['original_wem_sha256']:
                die(f'原版切片指纹不符: {s["name"]}')
            cfgs[s['hash']] = wem_channel_config(data)
            wem = work / 'orig' / f'{s["hash"]}.wem'; wav = wem.with_suffix('.wav')
            wem.write_bytes(data)
            r = run([str(VGM), '-o', str(wav), str(wem)], capture_output=True, text=True)
            if r.returncode != 0 or not wav.exists():
                die(f'vgmstream 解码失败 {s["name"]}: {(r.stderr or r.stdout)[-300:]}')
            x = sf.read(str(wav), dtype='float32', always_2d=True)[0]
            if x.shape[1] != s['channels']:
                die(f'{s["name"]} 声道数 {x.shape[1]} 与登记 {s["channels"]} 不符')
            xs.append(x)
        lens = [len(x) for x in xs]
        full = np.concatenate(xs, 0)
        orig = full.copy()
        touched = set()
        for blk in [b for b in blocks if b['stem'] == stem]:
            keys, a, b, lim = blk['keys'], blk['start'], blk['end'], blk['next_start']
            # 对白所在声道：默认中置；少数对白轨对白在左右声道或只有 1~2 声道，登记时写明 channels
            chs = blk.get('channels', [CENTER])
            if max(chs) >= full.shape[1]:
                die(f'{stem}: 登记的对白声道 {chs} 超出该对白轨声道数 {full.shape[1]}')
            corr = correlated_channels(orig, chs)
            ia, ib = int((a - 0.05) * SR), int((b + 0.05) * SR)
            pks = [float(np.abs(orig[ia:ib, ch]).max()) for ch in chs]
            pieces = []
            for k in keys:
                try:
                    pieces.append(fit_core(src[k], SR))
                except ValueError as e:
                    die(f'{k}: {e}')
            z = pieces[0]
            for p in pieces[1:]:
                z = np.concatenate([z, np.zeros(int(GAP_JOIN * SR), 'float32'), p])
            raw = len(z) / SR
            t_start = a - 0.04
            avail = lim - GAP_NEXT - t_start
            sp, shift = 1.0, 0.0
            if raw > avail:
                sp = raw / avail
                if sp > MAX_SPEED:
                    # 加速到上限仍放不下：在上一句之后的空隙里提前开口，补足差额
                    need = raw / MAX_SPEED - avail
                    room = max(0.0, t_start - (blk['prev_end'] + PREV_GAP))
                    shift = min(need, room)
                    t_start -= shift
                    avail += shift
                    sp = raw / avail
                z = atempo(ffmpeg, z, min(sp, MAX_SPEED), work)
            z = z / (np.abs(z).max() + 1e-9)
            start = int(t_start * SR)
            ia = min(ia, start)
            end_t = (start + len(z)) / SR
            full[ia:ib, chs] = 0.0
            tail = int(min(b + REVERB_TAIL, lim) * SR)
            for ch in corr:
                full[ia:tail, ch] = 0.0
            seg_end = min(len(full), start + len(z))
            for ch, pk in zip(chs, pks):   # 各对白声道按原句在该声道的峰值缩放
                full[start:seg_end, ch] += z[:seg_end - start] * pk
            pos = 0
            for i, n in enumerate(lens):
                if pos < max(tail, seg_end) and ia < pos + n:
                    touched.add(i)
                pos += n
            overlap = sp > MAX_SPEED
            report.append({'stem': stem, 'keys': keys, 'orig_len': round(b - a, 2), 'new_raw': round(raw, 2),
                           'avail': round(avail, 2), 'speed': round(sp, 2), 'speed_capped': overlap,
                           'early_start': round(shift, 2), 'new_end': round(end_t, 2), 'next_start': lim,
                           'gap_to_next': round(lim - end_t, 2), 'dialogue_ch': chs, 'corr_ch_muted': corr})
            flag = '  !! 超过加速上限，会与下一句重叠' if overlap else ''
            print(f"  {'+'.join(k.replace('Dlg_', '') for k in keys):48s} 原 {b-a:5.2f}s 新 {raw:5.2f}s "
                  f"加速 {sp:4.2f}x 提前 {shift:4.2f}s 距下一句 {lim-end_t:5.2f}s{flag}")
        for m in [x for x in mutes if x['stem'] == stem]:
            # 静音段：对白声道整段清零；与对白包络相关的混响声道连同尾巴一起清；其他声道不动
            chs = m.get('channels', [CENTER])
            if max(chs) >= full.shape[1]:
                die(f'{stem}: 登记的对白声道 {chs} 超出该对白轨声道数 {full.shape[1]}')
            corr = correlated_channels(orig, chs)
            ia, ib = int(m['start'] * SR), min(len(full), int(m['end'] * SR))
            lim = m.get('next_start', len(full) / SR)
            tail = min(len(full), int(min(m['end'] + REVERB_TAIL, lim) * SR))
            full[ia:ib, chs] = 0.0
            for ch in corr:
                full[ia:tail, ch] = 0.0
            pos = 0
            for i, n in enumerate(lens):
                if pos < max(tail, ib) and ia < pos + n:
                    touched.add(i)
                pos += n
            mute_report.append({'stem': stem, 'start': m['start'], 'end': m['end'], 'dialogue_ch': chs,
                                'corr_ch_muted': corr, 'source': m.get('source', '')})
            print(f"  [静音] {stem.replace('Vo_Plot_', ''):42s} {m['start']:7.2f}-{m['end']:7.2f}s  混响声道 {corr}")
        pos = 0
        for i, (s, n) in enumerate(zip(sl, lens)):
            if i in touched:
                write_wav_layout(work / 'wav' / f'{s["hash"]}.wav', full[pos:pos + n], (cfgs[s['hash']] or 0) >> 12)
                out_slices.append(s)
            pos += n
    for f in fh.values():
        f.close()

    # ---- Wwise 转码 ----
    print(f'=== [3/4] Wwise 转码 {len(out_slices)} 个切片')
    ws = work / 'cutscene.wsources'
    xml = ['<?xml version="1.0" encoding="utf-8"?>', '<ExternalSourcesList SchemaVersion="1">']
    for s in out_slices:
        xml.append(f'<Source Path="{escape(str((work / "wav" / (str(s["hash"]) + ".wav")).resolve()))}" '
                   f'Conversion="Default Conversion Settings" Destination="{s["hash"]}" />')
    xml.append('</ExternalSourcesList>')
    ws.write_text('\n'.join(xml), encoding='utf-8')
    r = run([wc, 'convert-external-source', str(WPROJ), '--source-file', str(ws), '--platform', 'Windows',
                        '--output', 'Windows', str(work / 'wem')], capture_output=True, text=True,
                       encoding='utf-8', errors='replace')
    if r.returncode != 0:
        print(r.stdout[-2000:], r.stderr[-2000:])
        die(f'Wwise 转码失败 rc={r.returncode}')

    # ---- 容量与格式校验 ----
    print('=== [4/4] 容量与格式校验')
    bad, enc = [], []
    for s in out_slices:
        c = list((work / 'wem').rglob(f'{s["hash"]}.wem'))
        if not c:
            bad.append(f'{s["name"]}: 没有生成 wem'); continue
        wem = c[0]; size = wem.stat().st_size
        back = work / 'wem' / f'{s["hash"]}.back.wav'
        run([str(VGM), '-o', str(back), str(wem)], capture_output=True, check=True)
        try:
            info = sf.info(str(back))
            same = (info.channels == s['channels'] and info.samplerate == s['sample_rate']
                    and abs(info.frames / info.samplerate - s['duration']) < 0.01)
        except RuntimeError:
            same = False
        if size > s['size']:
            bad.append(f'{s["name"]}: 超容量 {size} > {s["size"]}')
        if not same:
            bad.append(f'{s["name"]}: 解码回来的声道/采样率/时长与原版不一致')
        new_cfg = wem_channel_config(wem.read_bytes())
        if new_cfg != cfgs[s['hash']]:
            bad.append(f'{s["name"]}: 声道布局 {new_cfg:#x} 与原版 {cfgs[s["hash"]]:#x} 不一致（游戏里会静音）')
        enc.append({'name': s['name'], 'hash': s['hash'], 'wem': str(wem), 'size': size, 'sha256': guard.sha(wem),
                    'capacity': s['size'], 'margin': s['size'] - size, 'format_same': same})
        print(f"  {s['name']:52s} {size:>9d}/{s['size']:>9d} 余 {s['size']-size:>8d}")
    if bad:
        die(f'{len(bad)} 个切片未通过：\n  ' + '\n  '.join(bad))

    ready = work / 'ready'
    ready.mkdir()
    for e in enc:
        shutil.copy2(e['wem'], ready / f"{e['hash']}.wem")
        e['wem'] = f"{e['hash']}.wem"
        if guard.sha(ready / e['wem']) != e['sha256']:
            die(f"暂存切片指纹不符：{e['wem']}")
    staged_report = work / 'report.json'
    staged_report.write_text(json.dumps({'character': args.character, 'lang': args.lang, 'directory': out_dir.name,
                                       'blocks': report, 'mutes': mute_report, 'slices': enc, 'inputs': inputs},
                                      ensure_ascii=False, indent=1),
                           encoding='utf-8')
    if inputs != guard.cutscene_sources(src_dir, {x['key'] for x in lines}):
        die('切片生成期间输入有变动，请重新生成')
    check_destination(out_dir, report_path, args.character, args.lang)
    guard.publish([(ready, out_dir), (staged_report, report_path)])
    capped = [r for r in report if r['speed_capped']]
    print(f'\n>>> 完成：{len(lines)} 句 / {len(report)} 个窗口 / {len(mute_report)} 个静音段 / {len(enc)} 个切片，超容量 0 个')
    if capped:
        print(f'注意：{len(capped)} 个窗口加速到上限仍放不下，会与下一句重叠，建议把这几句重新生成得短一点：')
        for r in capped:
            print('  ' + '+'.join(r['keys']))
    print(f'切片输出: {out_dir.relative_to(ROOT) if out_dir.is_relative_to(ROOT) else out_dir}')
    print(f'下一步: python tools/build_mod_from_voicebank.py --character {args.character} --type plot --lang {args.lang}')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        die(str(exc))
