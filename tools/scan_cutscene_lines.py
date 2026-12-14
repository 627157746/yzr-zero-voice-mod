# -*- coding: utf-8 -*-
"""
过场对白轨（DxStem）魂台词扫描与登记工具。

背景：
  过场动画里魂的部分台词不是独立事件，而是混在整段对白轨（DxStem）里。
  tools/build_cutscene_voice.py 只处理 work/metadata/cutscene_lines.json 里登记过的台词。
  本工具用来找出还没登记的魂台词，确认时间后登记进去。

流程（四个子命令，按顺序用）：
  index     建索引：找出全部过场对白轨及其切片位置，导出官方中日文字幕（需 . .\\env.ps1）
  scan      整段转写每条对白轨，匹配官方字幕，列出含魂台词的过场 → 候选清单 candidates.csv
  segment   对一条对白轨的中置声道按静音切句、逐句转写，得到每句的精确起止时间
  register  把确认过的一句（或连续几句）登记进 cutscene_lines.json / cutscene_slices.json
            加 --mute 则登记静音段（魂只有喘息/发力声、不配新音频的段落）
            默认只预览，加 --write 才写入

用法示例：
  python tools/scan_cutscene_lines.py index
  python tools/scan_cutscene_lines.py scan --whisper <whisper-cli.exe> --whisper-model <ggml-*.bin>
  python tools/scan_cutscene_lines.py segment --stem Vo_Plot_Seq039_DxStem_714
  python tools/scan_cutscene_lines.py segment --stem Vo_Plot_Seq039_DxStem_714 --range 15 21
  python tools/scan_cutscene_lines.py register --stem Vo_Plot_Seq039_DxStem_714 \\
      --keys Dlg_FJZL_ZY_Hun_2 --start 16.12 --end 17.92 --next-start 19.03 [--write]
  python tools/scan_cutscene_lines.py register --mute --stem Vo_Plot_Seq151_DxStem_714_Ch_261010 \\
      --start 0.47 --end 6.71 --next-start 9.22 --source Vo_Plot_End_Seq151_Hun [--write]

whisper 路径也可用环境变量 PBZ_WHISPER / PBZ_WHISPER_MODEL 提供。
中间文件全部写在 .tmp/cutscan/（已 gitignore），register --write 才会改仓库文件。

已知限制：
  - 转写和字幕匹配只用中文；ASR 时间戳只有约 ±0.5s 精度，登记前必须用 segment 定精确时间；
  - 匹配分数 0.55~0.65 的候选里有误判（把别人的台词当成魂的），必须人工试听确认；
  - 只能登记多声道（中置声道=第 3 声道）的对白轨，这是 build_cutscene_voice.py 的前提。
"""
import argparse, collections, csv, difflib, functools, hashlib, json, os, re, shutil, struct, subprocess, sys
from pathlib import Path

import numpy as np
import soundfile as sf

try: sys.stdout.reconfigure(encoding='utf-8')
except Exception: pass

# 后台运行时没有 stdin 句柄，Windows 下 subprocess 会报 WinError 6
subprocess.run = functools.partial(subprocess.run, stdin=subprocess.DEVNULL)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_cutscene_voice import find_ffmpeg, CENTER, SR  # noqa: E402  与替换工具保持同一声道/采样率约定
from extract_originals import extractor, require_env      # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / '.tmp/cutscan'
IX = TMP / 'index'
RAW = ROOT / 'work/metadata/raw_ubulks'
VGM = ROOT / 'tools/vgmstream/vgmstream-cli.exe'
LINES = ROOT / 'work/metadata/cutscene_lines.json'
SLICES = ROOT / 'work/metadata/cutscene_slices.json'
MANIFEST = ROOT / 'voice_bank/_template/plot_manifest.json'
LIBS = ('VO_CN', 'VO_CN_Seq')
HUN_SCORE = 0.55   # 字幕匹配分数达到此值且 key 属于魂，才算魂台词
# whisper 在静音/音乐段上常见的幻觉文本
HALLU = re.compile(r'字幕|订阅|訂閱|点赞|點贊|打赏|明镜|明鏡|点点栏目|李宗盛|谢谢观看|謝謝觀看|感谢收看|优优独播|YoYo|by\s|amara', re.I)


# ---------------------------------------------------------------- 通用
def die(msg):
    print('错误: ' + msg)
    sys.exit(1)


def natkey(s):
    return [int(t) if t.isdigit() else t for t in re.split(r'(\d+)', s)]


def safe(name):
    return re.sub(r'[^\w.-]+', '_', name)


def norm(s):
    return re.sub(r'[\W_a-zA-Z0-9]+', '', s or '')


def is_hun(key):
    return bool(re.search(r'_Hun(_|\d|$)', key)) and not re.search(r'_Hun[A-Z]', key)


def rel(p):
    p = Path(p)
    return p.relative_to(ROOT).as_posix() if p.is_relative_to(ROOT) else str(p)


def run_extract(cmd):
    print('  $ PbzExtract ' + ' '.join(cmd[1:]), flush=True)
    r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
    tail = [l for l in (r.stdout + r.stderr).splitlines() if l.strip()][-3:]
    for l in tail:
        print('    ' + l)
    if r.returncode != 0:
        die(f'PbzExtract 失败 rc={r.returncode}')


def need_index():
    p = IX / 'index.json'
    if not p.exists():
        die(f'找不到 {rel(p)}，请先运行: python tools/scan_cutscene_lines.py index')
    return json.loads(p.read_text(encoding='utf-8'))


def load_subs():
    p = IX / 'subtitles.json'
    if not p.exists():
        die(f'找不到 {rel(p)}，请先运行: python tools/scan_cutscene_lines.py index')
    return json.loads(p.read_text(encoding='utf-8'))


def find_whisper(a):
    exe = a.whisper or os.environ.get('PBZ_WHISPER', '')
    model = a.whisper_model or os.environ.get('PBZ_WHISPER_MODEL', '')
    miss = []
    if not exe or not os.path.exists(exe): miss.append('whisper-cli.exe（--whisper 或 PBZ_WHISPER）')
    if not model or not os.path.exists(model): miss.append('whisper 模型 ggml-*.bin（--whisper-model 或 PBZ_WHISPER_MODEL）')
    if miss:
        die('缺少依赖：\n  - ' + '\n  - '.join(miss))
    return exe, model


def transcribe(wh, wav16, base):
    """whisper 转写 16k 单声道 wav，结果缓存为 <base>.json。返回 whisper 的 transcription 列表。"""
    js = Path(str(base) + '.json')
    if not js.exists():
        subprocess.run([wh[0], '-m', wh[1], '-f', str(wav16), '-l', 'zh', '--no-prints', '-mc', '0', '-sns',
                        '-oj', '-of', str(base)], capture_output=True)
    try:
        return json.load(open(js, encoding='utf-8', errors='replace')).get('transcription', [])
    except Exception as e:
        die(f'whisper 没有产出可读结果 {rel(js)}: {e}')


class Matcher:
    """把转写文本匹配到官方 Dlg_ 字幕（二元组倒排 + difflib）。"""

    def __init__(self, subs):
        self.dlg = [(r['key'], r['zh'], norm(r['zh'])) for r in subs if r['key'].startswith('Dlg_') and len(norm(r['zh'])) >= 2]
        self.idx = collections.defaultdict(set)
        for i, (_, _, t) in enumerate(self.dlg):
            for j in range(len(t) - 1):
                self.idx[t[j:j + 2]].add(i)

    def __call__(self, text):
        t = norm(text)
        if len(t) < 2:
            return None
        cnt = collections.Counter()
        for j in range(len(t) - 1):
            for i in self.idx.get(t[j:j + 2], ()):
                cnt[i] += 1
        best = None
        for i, _ in cnt.most_common(12):
            r = difflib.SequenceMatcher(None, t, self.dlg[i][2]).ratio()
            if best is None or r > best[0]:
                best = (r, i)
        if not best:
            return None
        k, zh, _ = self.dlg[best[1]]
        return {'key': k, 'zh': zh, 'score': round(best[0], 3)}


def open_libs():
    fh = {}
    for loc in LIBS:
        p = RAW / f'ProjectPBZ_Content_Wwise_{loc}.ubulk'
        if p.exists():
            fh[loc] = open(p, 'rb')
    return fh


def read_slice(fh, s):
    if s['loc'] not in fh:
        die(f'找不到原版容器 {s["loc"]}.ubulk，请先运行 python tools/extract_originals.py --plot-only')
    f = fh[s['loc']]; f.seek(s['offset']); d = f.read(s['size'])
    if d[:4] != b'RIFF' or int.from_bytes(d[4:8], 'little') + 8 != len(d):
        die(f'切片 {s["hash"]} 不是完整 wem（容器与索引不符，游戏更新过？请重跑 index）')
    return d


def decode_stem(stem, out_dir):
    """解出一条对白轨的全部切片（原采样率、原声道），返回 [(slice, wav_path, data_sha256)]。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    fh = open_libs()
    res = []
    for k, s in enumerate(stem['slices']):
        d = read_slice(fh, s)
        wem = out_dir / f'S{k+1:02d}_{s["hash"]}.wem'; wav = wem.with_suffix('.wav')
        if not wav.exists():
            wem.write_bytes(d)
            r = subprocess.run([str(VGM), '-o', str(wav), str(wem)], capture_output=True, text=True)
            wem.unlink(missing_ok=True)
            if r.returncode != 0 or not wav.exists():
                die(f'vgmstream 解码失败 {stem["name"]}#S{k+1:02d}: {(r.stderr or r.stdout)[-300:]}')
        res.append((s, wav, hashlib.sha256(d).hexdigest()))
    for f in fh.values():
        f.close()
    return res


def get_stem(idx, name):
    for g in idx['stems']:
        if g['name'] == name:
            return g
    cand = [g['name'] for g in idx['stems'] if name.lower() in g['name'].lower()]
    die(f'索引里没有对白轨 {name}' + (f'，相近的有：\n  ' + '\n  '.join(cand[:10]) if cand else ''))


# ---------------------------------------------------------------- index
def parse_locres(path):
    """解析 UE locres（v2/v3），返回 {key: 文本}。"""
    b = Path(path).read_bytes()

    def fstr(i):
        n = struct.unpack_from('<i', b, i)[0]; i += 4
        if n == 0:
            return '', i
        if n < 0:
            n = -n; s = b[i:i + n * 2].decode('utf-16-le'); i += n * 2
        else:
            s = b[i:i + n].decode('utf-8', 'replace'); i += n
        return s.rstrip('\x00'), i

    i = 16
    ver = b[i]; i += 1
    if ver < 2:
        die(f'不支持的 locres 版本 {ver}: {path}')
    lut = struct.unpack_from('<q', b, i)[0]; i += 8 + 4
    j = lut; cnt = struct.unpack_from('<i', b, j)[0]; j += 4
    strings = []
    for _ in range(cnt):
        s, j = fstr(j); j += 4
        strings.append(s)
    out = {}
    ns_count = struct.unpack_from('<I', b, i)[0]; i += 4
    for _ in range(ns_count):
        i += 4; _, i = fstr(i)
        kc = struct.unpack_from('<I', b, i)[0]; i += 4
        for _ in range(kc):
            i += 4; k, i = fstr(i); i += 4
            n = struct.unpack_from('<i', b, i)[0]; i += 4
            out[k] = strings[n] if 0 <= n < len(strings) else ''
    return out


def cmd_index(a):
    require_env()
    exe = extractor()
    if IX.exists():
        shutil.rmtree(IX)
    IX.mkdir(parents=True)

    print('=== [1/5] 导出共享语音库的媒体位置表')
    for loc in LIBS:
        run_extract([exe, 'dump-media', f'ProjectPBZ/Content/Wwise/{loc}', '--out', str(IX / f'{loc}_media.csv')])
    lib = {}
    for loc in LIBS:
        for x in csv.DictReader(open(IX / f'{loc}_media.csv', encoding='utf-8')):
            lib[x['Hash']] = (loc, int(x['Offset']), int(x['Size']))

    print('=== [2/5] 列出过场事件')
    run_extract([exe, 'list-keys', 'ProjectPBZ/Content/Wwise/Events', '--suffix', '.uasset', '--out', str(IX / 'all_events.txt')])
    allev = [l.strip()[:-len('.uasset')] for l in open(IX / 'all_events.txt', encoding='utf-8') if l.strip().endswith('.uasset')]
    video = [p for p in allev if '/Events/VO/' not in p and 'video' in p.lower()]
    (IX / 'video_events.txt').write_text('\n'.join(video) + '\n', encoding='utf-8')
    print(f'  过场相关事件 {len(video)} 个（全部事件 {len(allev)} 个）')

    print('=== [3/5] 查过场事件引用的中文媒体')
    run_extract([exe, 'batch-lang-media', '--list', str(IX / 'video_events.txt'), '--out', str(IX / 'lang_media.csv')])
    ev_hashes = collections.defaultdict(list)
    for x in csv.DictReader(open(IX / 'lang_media.csv', encoding='utf-8'), delimiter='\t'):
        if x['Language'] == 'Chinese' and x['Hash'] in lib:
            ev_hashes[x['event']].append(x['Hash'])
    full = {p.rsplit('/', 1)[1]: p for p in video}
    ref = sorted(full[e] for e in ev_hashes if e in full)
    (IX / 'ref_events.txt').write_text('\n'.join(ref) + '\n', encoding='utf-8')
    print(f'  引用共享语音库的过场事件 {len(ref)} 个')

    print('=== [4/5] 逐事件列出音频，挑出对白轨（DxStem）切片')
    run_extract([exe, 'batch-events', '--list', str(IX / 'ref_events.txt'), '--out', str(IX / 'unused'),
                 '--filter', 'Chinese', '--manifest', str(IX / 'probe.csv')])
    groups, skipped = collections.defaultdict(dict), []
    for x in csv.DictReader(open(IX / 'probe.csv', encoding='utf-8'), delimiter='\t'):
        name = x['output_path'].rsplit('/', 1)[1].replace(' (Chinese)', '')
        # 终局回顾和戏梦的独立魂声轨不含 DxStem。精确匹配，避免误收 HunYoung。
        if not re.search(r'(?i)dxstem|^Vo_Plot_Seqmashup_bossrecap_mix_', name) and name not in (
                'Vo_Plot_Seq152_recap_Hun', 'Vo_Plot_XiMeng_Seqs019-1_Hun'):
            continue
        size = int(x['size'])
        # 事件里只给了音频名和大小，用「同事件 + 同大小」唯一确定它在共享库里的 Hash
        c = {h for h in ev_hashes[x['event']] if lib[h][2] == size}
        if len(c) != 1:
            skipped.append(f'{x["event"]} {name} 候选 {len(c)} 个'); continue
        h = c.pop(); loc, off, sz = lib[h]
        g = groups[name].setdefault(h, {'hash': int(h), 'loc': loc, 'offset': off, 'size': sz, 'events': []})
        g['events'].append(x['event'])
    stems = []
    for name, sl in groups.items():
        slices = sorted(sl.values(), key=lambda v: natkey(min(v['events'])))
        stems.append({'name': name, 'slices': slices})
    stems.sort(key=lambda g: natkey(g['name']))

    print('=== [5/5] 导出官方中日文字幕')
    subs = {}
    for lang, path in (('zh', 'zh-Hans'), ('ja', 'ja')):
        d = IX / f'loc_{lang}'
        run_extract([exe, 'raw', f'ProjectPBZ/Content/Localization/Game/{path}/Game.locres', '--out', str(d)])
        subs[lang] = parse_locres(next(d.glob('*.locres')))
    clean = lambda s: re.sub(r'<[^>]*>', '', s or '').strip()
    rows = [{'key': k, 'zh': clean(subs['zh'].get(k)), 'ja': clean(subs['ja'].get(k))}
            for k in sorted(set(subs['zh']) | set(subs['ja']))]
    (IX / 'subtitles.json').write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')

    (IX / 'index.json').write_text(json.dumps({'stems': stems, 'skipped': skipped}, ensure_ascii=False, indent=1),
                                   encoding='utf-8')
    if skipped:
        print(f'  注意：{len(skipped)} 个对白轨切片无法唯一定位，已跳过（明细见 index.json 的 skipped）')
    n = sum(len(g['slices']) for g in stems)
    mb = sum(s['size'] for g in stems for s in g['slices']) / 1e6
    print(f'\n>>> 完成：对白轨 {len(stems)} 条 / 切片 {n} 个（{mb:.1f} MB），字幕 {len(rows)} 条')
    print(f'索引: {rel(IX / "index.json")}')


# ---------------------------------------------------------------- scan
def cmd_scan(a):
    idx = need_index()
    wh = find_whisper(a)
    ffmpeg = find_ffmpeg() or die('找不到 ffmpeg（PBZ_FFMPEG 或 PATH）')
    match = Matcher(load_subs())
    stems = [g for g in idx['stems'] if not a.only or re.search(a.only, g['name'], re.I)]
    if not stems:
        die(f'没有对白轨匹配 --only {a.only}')
    meta = json.loads(LINES.read_text(encoding='utf-8'))
    registered = {x['key'] for x in meta['lines']}
    man = json.loads(MANIFEST.read_text(encoding='utf-8'))
    man_text = {norm(m['zh_text']) for m in man if m.get('zh_text')}
    man_name = {m['event_name'].lower() for m in man}

    sd = TMP / 'scan'; sd.mkdir(parents=True, exist_ok=True)
    print(f'=== 整段转写 {len(stems)} 条对白轨（已转写过的直接读缓存）')
    rows, per = [], []
    for n, g in enumerate(stems, 1):
        base = sd / safe(g['name'])
        if not Path(str(base) + '.json').exists():
            parts = [w for _, w, _ in decode_stem(g, sd / '_wav' / safe(g['name']))]
            full16 = Path(str(base) + '.16k.wav')
            cmd = [ffmpeg, '-v', 'error', '-y']
            for p in parts:
                cmd += ['-i', str(p)]
            flt = ''.join(f'[{i}:a]aresample=16000,aformat=channel_layouts=mono[a{i}];' for i in range(len(parts)))
            flt += ''.join(f'[a{i}]' for i in range(len(parts))) + f'concat=n={len(parts)}:v=0:a=1[o]'
            subprocess.run(cmd + ['-filter_complex', flt, '-map', '[o]', str(full16)], capture_output=True)
            if not full16.exists():
                die(f'ffmpeg 拼接失败: {g["name"]}')
            transcribe(wh, full16, base)
            full16.unlink(missing_ok=True)
            shutil.rmtree(sd / '_wav' / safe(g['name']), ignore_errors=True)
        last, hun = None, 0
        for s in transcribe(wh, None, base):
            txt = s.get('text', '').strip()
            if not norm(txt) or HALLU.search(txt) or txt == last:
                continue
            last = txt
            mt = match(txt)
            if not (mt and mt['score'] >= HUN_SCORE and is_hun(mt['key'])):
                continue
            hun += 1
            in837 = norm(mt['zh']) in man_text or ('vo_plot_' + mt['key'][4:]).lower() in man_name
            status = '已登记' if mt['key'] in registered else ('837条有同句' if in837 else '未登记')
            rows.append([g['name'], s['timestamps']['from'], s['timestamps']['to'], txt,
                         mt['key'], mt['zh'], mt['score'], status])
        per.append((g['name'], hun))
        print(f'  [{n}/{len(stems)}] {g["name"]}  魂台词 {hun}', flush=True)

    out = TMP / 'candidates.csv'
    with open(out, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['对白轨', '起(ASR)', '止(ASR)', '转写', '字幕key', '字幕中文', '匹配分', '状态'])
        w.writerows(rows)
    st = collections.Counter(r[7] for r in rows)
    print(f'\n>>> 完成：{len(stems)} 条对白轨，含魂台词 {sum(1 for _, h in per if h)} 条，魂台词 {len(rows)} 句'
          f'（未登记 {st["未登记"]} / 837条有同句 {st["837条有同句"]} / 已登记 {st["已登记"]}）')
    print(f'候选清单: {rel(out)}')
    print('匹配分低于 0.65 的需要试听确认；确认要处理的，用 segment 定精确时间。')


# ---------------------------------------------------------------- segment
def center_track(stem, d, channels=None):
    xs, chs = [], set()
    for _, w, _ in decode_stem(stem, d):
        x = sf.read(str(w), dtype='float32', always_2d=True)[0]
        chs.add(x.shape[1]); xs.append(x)
    if channels:
        if max(channels) >= min(chs):
            die(f'--channels {channels} 超出该对白轨声道数 {min(chs)}')
        return np.concatenate([x[:, channels].mean(1) for x in xs]), [len(x) for x in xs]
    if max(chs) <= CENTER:
        print(f'  注意：该对白轨只有 {max(chs)} 声道，没有中置声道，build_cutscene_voice.py 处理不了，仅供查看')
        return np.concatenate([x.mean(1) for x in xs]), [len(x) for x in xs]
    return np.concatenate([x[:, CENTER] for x in xs]), [len(x) for x in xs]


def split(c, th_db, merge, minlen):
    """按 10ms 帧能量切段：高于 th_db 为有声，间隔小于 merge 帧合并，短于 minlen 帧丢弃。返回帧号区间。"""
    hop = int(SR * 0.01); n = len(c) // hop
    e = np.sqrt((c[:n * hop].reshape(n, hop) ** 2).mean(1))
    on = 20 * np.log10(e + 1e-12) > th_db
    runs, s = [], None
    for i, v in enumerate(on):
        if v and s is None: s = i
        if not v and s is not None: runs.append([s, i]); s = None
    if s is not None: runs.append([s, n])
    m = []
    for a, b in runs:
        if m and a - m[-1][1] < merge: m[-1][1] = b
        else: m.append([a, b])
    return [(a, b) for a, b in m if b - a >= minlen]


def asr_piece(wh, ffmpeg, piece, path):
    sf.write(str(path), piece, SR, subtype='PCM_16')
    w16 = path.with_suffix('.16k.wav')
    subprocess.run([ffmpeg, '-v', 'error', '-y', '-i', str(path), '-ar', '16000', '-ac', '1', str(w16)])
    return ''.join(t.get('text', '') for t in transcribe(wh, w16, w16.with_suffix(''))).strip()


def cmd_segment(a):
    idx = need_index()
    wh = find_whisper(a)
    ffmpeg = find_ffmpeg() or die('找不到 ffmpeg（PBZ_FFMPEG 或 PATH）')
    match = Matcher(load_subs())
    g = get_stem(idx, a.stem)
    d = TMP / 'stems' / safe(g['name'])
    c, lens = center_track(g, d / 'slices', a.channels)
    if a.range:
        # 细切：只看指定时间段，阈值更低、合并间隔更短，用来找一句台词的精确边界
        t0, t1 = a.range
        seg = c[int(t0 * SR):int(t1 * SR)]
        pieces = [(t0 + x / 100, t0 + y / 100) for x, y in split(seg, -50, 12, 6)]
        pad, tag, out = 0.08, f'refine_{int(t0 * 100)}', None
    else:
        segs_json = d / 'segs.json'
        pieces = [(x / 100, y / 100) for x, y in split(c, -55, 40, 8)]
        pad, tag, out = 0.15, 'segs', segs_json
    td = d / tag; td.mkdir(parents=True, exist_ok=True)
    print(f'== {g["name"]}  总长 {len(c) / SR:.2f}s  切片 {len(lens)} 个  分段 {len(pieces)} 个')
    res = []
    for k, (t0, t1) in enumerate(pieces):
        a0, a1 = int(t0 * SR), int(t1 * SR)
        txt = asr_piece(wh, ffmpeg, c[max(0, a0 - int(pad * SR)):min(len(c), a1 + int(pad * SR))], td / f'{k:03d}.wav')
        pk = float(20 * np.log10(np.abs(c[a0:a1]).max() + 1e-12))
        mt = match(txt) or {}
        hun = bool(mt and mt['score'] >= HUN_SCORE and is_hun(mt['key']))
        res.append({'i': k, 't0': round(t0, 2), 't1': round(t1, 2), 'peak_db': round(pk, 1), 'text': txt,
                    'key': mt.get('key', ''), 'score': mt.get('score', 0)})
        mark = '魂' if hun else '  '
        print(f'  #{k:03d} {t0:7.2f}-{t1:7.2f} pk={pk:5.1f} {mark} {txt}'
              + (f'   ← {mt["key"]} {mt["score"]}' if mt else ''), flush=True)
    if out:
        out.write_text(json.dumps({'stem': g['name'], 'dur': len(c) / SR, 'slice_lens': lens, 'segs': res},
                                  ensure_ascii=False, indent=1), encoding='utf-8')
        print(f'\n分段结果: {rel(out)}（register 用它计算 prev_end）')
    print('登记时：--start/--end 取魂这句的起止，--next-start 取下一句（任何人）的起点；'
          '边界不清楚就用 --range 细切。')


# ---------------------------------------------------------------- register
def prev_end_of(segs, start):
    ends = [s['t1'] for s in segs if s['t1'] <= start - 0.05]
    return max(ends) if ends else 0.0


def new_stem_slices(g, channels, smeta):
    """对白轨切片还没登记时，解出并返回待登记的切片记录；已登记过返回 []。"""
    if any(s['stem'] == g['name'] for s in smeta['slices']):
        return []
    out = []
    for k, (s, w, sha) in enumerate(decode_stem(g, TMP / 'stems' / safe(g['name']) / 'slices')):
        info = sf.info(str(w))
        if max(channels or [CENTER]) >= info.channels:
            die(f'{g["name"]} 只有 {info.channels} 声道，对白声道 {channels or [CENTER]} 不存在，用 --channels 指定')
        p = RAW / f'ProjectPBZ_Content_Wwise_{s["loc"]}.ubulk'
        known = smeta['original_container_size'].get(s['loc'])
        if known is not None and known != p.stat().st_size:
            die(f'{p.name} 大小与已登记的不一致（游戏更新过？）')
        out.append({'name': f'{g["name"]}#S{k+1:02d}', 'stem': g['name'], 'slice': k + 1, 'hash': s['hash'],
                    'loc': s['loc'], 'offset': s['offset'], 'size': s['size'], 'channels': info.channels,
                    'sample_rate': info.samplerate, 'duration': round(info.frames / info.samplerate, 3),
                    'original_wem_sha256': sha})
    return out


def write_meta(meta, smeta, new_slices):
    LINES.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding='utf-8')
    if new_slices:
        for s in new_slices:
            smeta['original_container_size'].setdefault(s['loc'], (RAW / f'ProjectPBZ_Content_Wwise_{s["loc"]}.ubulk').stat().st_size)
        smeta['slices'].extend(new_slices)
        SLICES.write_text(json.dumps(smeta, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'\n>>> 已写入 {rel(LINES)}' + (f' 和 {rel(SLICES)}' if new_slices else ''))


def register_mute(a, g):
    """登记一个静音段：对白轨这段时间里魂的喘息/发力声直接清掉，不配新音频。"""
    if a.keys:
        die('--mute 不需要 --keys')
    if not a.start < a.end:
        die('时间必须满足 start < end')
    if a.next_start is not None and a.next_start < a.end:
        die('next-start 不能早于 end')
    meta = json.loads(LINES.read_text(encoding='utf-8'))
    smeta = json.loads(SLICES.read_text(encoding='utf-8'))
    mutes = meta.setdefault('mutes', [])
    m = {'stem': g['name'], 'start': a.start, 'end': a.end}
    if a.next_start is not None:
        m['next_start'] = a.next_start   # 混响声道的尾巴不越过这里；不写则只受对白轨结尾限制
    if a.channels and a.channels != [CENTER]:
        m['channels'] = a.channels
    if a.source:
        m['source'] = a.source
    for x in mutes:
        if x['stem'] == g['name'] and a.start < x['end'] and x['start'] < a.end:
            if abs(x['start'] - a.start) < 1e-6 and abs(x['end'] - a.end) < 1e-6:
                print('该静音段已登记，不做修改。')
                return
            die(f'与已登记的静音段（{x["start"]}-{x["end"]}）重叠')
    for b in meta['blocks']:
        if b['stem'] == g['name'] and a.start < b['next_start'] and b['start'] < a.end:
            die(f'与已登记的换台词窗口 {"+".join(b["keys"])}（{b["start"]}-{b["next_start"]}）重叠')
    new_slices = new_stem_slices(g, a.channels, smeta)
    print('将登记静音段：')
    print('  ' + json.dumps(m, ensure_ascii=False))
    print(f'  切片  {"新增 " + str(len(new_slices)) + " 个" if new_slices else "该对白轨切片已登记，不变"}')
    if not a.write:
        print('\n（预览，未写入。确认无误后加 --write）')
        return
    mutes.append(m)
    write_meta(meta, smeta, new_slices)
    print(f'现在共 {len(mutes)} 个静音段。各角色重跑 build_cutscene_voice.py 即生效，不需要补音频。')


def cmd_register(a):
    idx = need_index()
    g = get_stem(idx, a.stem)
    if a.mute:
        return register_mute(a, g)
    if not a.keys or a.next_start is None:
        die('登记换台词窗口需要 --keys 和 --next-start（只静音魂的喘息/发力声用 --mute）')
    subs = {r['key']: r for r in load_subs()}
    keys = [k.strip() for k in a.keys.split(',') if k.strip()]
    if not (a.start < a.end <= a.next_start):
        die('时间必须满足 start < end <= next-start')
    for k in keys:
        if k not in subs or not subs[k]['zh'] or not subs[k]['ja']:
            die(f'字幕里没有 {k} 的中日文')
        if not is_hun(k):
            print(f'  注意：{k} 看起来不是魂的台词')
    segs_json = TMP / 'stems' / safe(g['name']) / 'segs.json'
    if a.prev_end is not None:
        prev = a.prev_end
    elif segs_json.exists():
        prev = prev_end_of(json.loads(segs_json.read_text(encoding='utf-8'))['segs'], a.start)
    else:
        die(f'找不到 {rel(segs_json)}，先运行 segment --stem {g["name"]}，或用 --prev-end 手动指定')
    if prev > a.start:
        die(f'prev_end {prev} 晚于 start {a.start}')
    blk = {'stem': g['name'], 'keys': keys, 'start': a.start, 'end': a.end, 'next_start': a.next_start, 'prev_end': prev}
    if a.channels and a.channels != [CENTER]:
        blk['channels'] = a.channels   # 对白不在中置声道时才写，build_cutscene_voice.py 默认中置

    meta = json.loads(LINES.read_text(encoding='utf-8'))
    smeta = json.loads(SLICES.read_text(encoding='utf-8'))
    old_block = None
    old_keys = [k.strip() for k in (a.replace_key or '').split(',') if k.strip()]
    if a.replace_key is not None:
        if not old_keys:
            die('--replace-key 需要至少一个旧字幕 key')
        old_blocks = [b for b in meta['blocks'] if b['stem'] == g['name'] and b['keys'] == old_keys]
        if len(old_blocks) != 1:
            die(f'该对白轨需要有且仅有一个按此顺序含 {a.replace_key} 的窗口才能替换')
        old_block = old_blocks[0]
    same = [b for b in meta['blocks'] if b is not old_block and b['stem'] == g['name'] and b['keys'] == keys]
    if same:
        old = same[0]
        diff = {f: (old[f], blk[f]) for f in ('start', 'end', 'next_start', 'prev_end') if abs(old[f] - blk[f]) > 1e-6}
        print('该窗口已登记，不做修改。' + ('与现有记录一致。' if not diff else
              '与现有记录不同（现有 → 本次）：' + '; '.join(f'{f} {x} → {y}' for f, (x, y) in diff.items())))
        return
    # 同一句台词在多个过场（或同一过场多次）出现是正常的：允许重复登记窗口，台词表里只保留一份
    taken = {x['key'] for x in meta['lines']}
    dup = [k for k in keys if k in taken]
    if dup:
        print(f'  注意：{", ".join(dup)} 已在别的窗口登记过，本窗口复用同一句音频')
    for b in meta['blocks']:
        if b is not old_block and b['stem'] == g['name'] and a.start < b['next_start'] and b['start'] < a.next_start:
            die(f'时间窗口与已登记的 {"+".join(b["keys"])}（{b["start"]}-{b["next_start"]}）重叠')
    for m in meta.get('mutes', []):
        if m['stem'] == g['name'] and a.start < m['end'] and m['start'] < a.next_start:
            die(f'时间窗口与已登记的静音段（{m["start"]}-{m["end"]}）重叠')

    new_slices = new_stem_slices(g, a.channels, smeta)
    new_lines = [{'key': k, 'stem': g['name'], 'zh': subs[k]['zh'], 'ja': subs[k]['ja']} for k in keys if k not in taken]

    print('将登记：')
    if old_block is not None:
        print('  替换旧窗口  ' + json.dumps(old_block, ensure_ascii=False))
    print('  窗口  ' + json.dumps(blk, ensure_ascii=False))
    for x in new_lines:
        print(f'  台词  {x["key"]}  {x["zh"]} / {x["ja"]}')
    print(f'  切片  {"新增 " + str(len(new_slices)) + " 个" if new_slices else "该对白轨切片已登记，不变"}')
    if not a.write:
        print('\n（预览，未写入。确认无误后加 --write）')
        return
    if old_block is not None:
        meta['blocks'][meta['blocks'].index(old_block)] = blk
        used_keys = {k for b in meta['blocks'] for k in b['keys']}
        unused_old_keys = set(old_keys) - used_keys
        meta['lines'] = [x for x in meta['lines'] if x['key'] not in unused_old_keys]
    else:
        meta['blocks'].append(blk)
    meta['lines'].extend(new_lines)
    write_meta(meta, smeta, new_slices)
    print(f'现在共 {len(meta["lines"])} 句 / {len(meta["blocks"])} 个窗口。各角色需补这几句音频后重跑 build_cutscene_voice.py。')


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description='过场对白轨魂台词扫描与登记')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('index', help='建索引：对白轨切片位置 + 官方字幕（需 . .\\env.ps1）')
    wp = argparse.ArgumentParser(add_help=False)
    wp.add_argument('--whisper', help='whisper-cli.exe 路径（默认读 PBZ_WHISPER）')
    wp.add_argument('--whisper-model', help='whisper ggml 模型路径（默认读 PBZ_WHISPER_MODEL）')
    p = sub.add_parser('scan', parents=[wp], help='整段转写全部对白轨，列出魂台词候选')
    p.add_argument('--only', help='只扫描名字匹配此正则的对白轨')
    p = sub.add_parser('segment', parents=[wp], help='一条对白轨按句切分并逐句转写')
    p.add_argument('--stem', required=True, help='对白轨名（见 candidates.csv 第一列）')
    p.add_argument('--range', type=float, nargs=2, metavar=('T0', 'T1'), help='只细切这段时间（秒）')
    p.add_argument('--channels', type=int, nargs='+', help='对白所在声道（从 0 起，默认中置 2）；对白在左右声道时写 0 1')
    p = sub.add_parser('register', help='登记一个替换窗口或静音段（默认预览）')
    p.add_argument('--stem', required=True, help='对白轨名')
    p.add_argument('--keys', help='字幕 key，窗口内多句按顺序用逗号分隔（--mute 时不填）')
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--mute', action='store_true', help='登记静音段：只清掉魂的喘息/发力声，不配新音频')
    mode.add_argument('--replace-key', help='替换同一对白轨中与此旧字幕 key 列表完全匹配的窗口（多句用逗号分隔）')
    p.add_argument('--source', help='静音段的来源说明（如对应的 837 事件名），只做记录')
    p.add_argument('--start', type=float, required=True, help='魂这句（第一句）开始，秒')
    p.add_argument('--end', type=float, required=True, help='魂这句（最后一句）结束，秒')
    p.add_argument('--next-start', type=float, help='下一句（任何人）开始，秒，新句不能越过（换台词必填；静音段可选，限制混响尾巴）')
    p.add_argument('--prev-end', type=float, help='上一句结束，秒（默认从 segment 结果计算）')
    p.add_argument('--channels', type=int, nargs='+', help='对白所在声道（从 0 起，默认中置 2）；对白在左右声道时写 0 1')
    p.add_argument('--write', action='store_true', help='真正写入仓库文件')
    a = ap.parse_args()
    {'index': cmd_index, 'scan': cmd_scan, 'segment': cmd_segment, 'register': cmd_register}[a.cmd](a)


if __name__ == '__main__':
    main()
