# -*- coding: utf-8 -*-
"""重建 / 校验 / 增补 work/metadata/extra_plot_lines.json（837 条之外魂的单句，事件自带音频）。

这张表的人工部分只有三样：事件包路径（pkg）、字幕 key、中日文台词——它们以表本身为准，工具原样保留。
其余技术字段一律从游戏数据重新探测：媒体 Hash / MediaId / Offset / Size（PbzExtract batch-lang-media，取 Chinese），
Prefetch（媒体前面与开头相同的 RIFF 拷贝，与 837 条同法）、原版容器大小、原版 wem 指纹、时长（vgmstream）。

用法（需先 . .\\env.ps1）：
  python tools/build_extra_lines.py                 # 重新探测并与现表比对，只打印差异（默认预览）
  python tools/build_extra_lines.py --write         # 比对后写回
  python tools/build_extra_lines.py --add ProjectPBZ/Content/Wwise/Events/VO/Plot/XX/Vo_Plot_XX_1 \
      --subtitle-key Dlg_XX_1 --zh "中文台词" --ja "日本語" [--write]
                                                    # 增补一条；原版 .ubulk 不在 raw_ubulks/ 时自动从游戏导出
  python tools/build_extra_lines.py --remove Vo_Plot_XX_1 [--write]

确认是不是魂：事件名不可信（有的写的是 NPC），以字幕表 DT_LocTable 的说话人 Character_Main_1 为准，并试听原版。
"""
import argparse, csv, hashlib, json, os, re, subprocess, sys
from pathlib import Path

try: sys.stdout.reconfigure(encoding='utf-8')
except Exception: pass

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'work/metadata/extra_plot_lines.json'
RAW = ROOT / 'work/metadata/raw_ubulks'
EXE = ROOT / 'tools/PbzExtract/bin/Release/net10.0/PbzExtract.exe'
VGM = ROOT / 'tools/vgmstream/vgmstream-cli.exe'
TMP = ROOT / '.tmp/extra_lines'
NOTE = ('837 条清单之外、魂的单句（事件自带音频）。由 tools/build_extra_lines.py 生成，'
        'build_plot_mod.py --extra-wem-dir 读取；不要手改。')
TECH = ('hash', 'mediaId', 'offset', 'size', 'prefetch', 'original_container_size', 'original_wem_sha256', 'duration')


def die(msg):
    print(f'错误: {msg}')
    sys.exit(1)


def run(cmd):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, encoding='utf-8',
                       errors='replace', stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        die(f'命令失败: {" ".join(map(str, cmd))}\n{r.stdout}{r.stderr}')
    return r.stdout


def ubulk_path(pkg):
    return RAW / pkg.replace('.uasset', '.ubulk').replace('/', '_')


def prefetch(data, off, size):
    """事件自带容器：媒体前面紧挨着一段与媒体开头相同的 Prefetch 拷贝（与 837 条同法推算）。"""
    orig = data[off:off + size]; best = 0; s = data.rfind(b'RIFF', 0, off)
    while s >= 0:
        pf = off - s
        if pf <= size and data[s:off] == orig[:pf]:
            best = pf
        s = data.rfind(b'RIFF', 0, s)
    return best


def duration(wem, tag):
    TMP.mkdir(parents=True, exist_ok=True)
    p = TMP / f'{tag}.wem'; p.write_bytes(wem)
    out = run([VGM, '-m', p])
    sr = re.search(r'sample rate:\s*(\d+)', out); n = re.search(r'stream total samples:\s*(\d+)', out)
    if not sr or not n:
        die(f'vgmstream 读不出时长: {tag}\n{out}')
    return round(int(n.group(1)) / int(sr.group(1)), 3)


def probe(lines):
    for k in ('PBZ_PAKS', 'PBZ_USMAP', 'PBZ_AES', 'PBZ_NATIVES'):
        if not os.environ.get(k):
            die(f'缺少环境变量 {k}，请先执行 . .\\env.ps1')
    for p in (EXE, VGM):
        if not p.exists():
            die(f'找不到 {p}')
    TMP.mkdir(parents=True, exist_ok=True)
    lst = TMP / 'list.txt'; tsv = TMP / 'media.tsv'
    lst.write_text('\n'.join(x['pkg'].removesuffix('.uasset') for x in lines) + '\n', encoding='utf-8')
    print(run([EXE, 'batch-lang-media', '--list', lst, '--out', tsv]).strip().splitlines()[-1])
    media = {}
    with open(tsv, encoding='utf-8-sig') as f:
        for r in csv.DictReader(f, delimiter='\t'):
            if r['Language'] == 'Chinese':
                media.setdefault(r['event'], []).append(r)
    out = []
    for x in lines:
        m = media.get(x['name'], [])
        if len(m) != 1:
            die(f'{x["name"]}: Chinese 媒体应恰好 1 条，实际 {len(m)} 条')
        m = m[0]
        src = ubulk_path(x['pkg'])
        if not src.exists():
            print(f'  导出原版容器: {src.name}')
            run([EXE, 'raw', x['pkg'].replace('.uasset', '.ubulk'), '--out', RAW])
            if not src.exists():
                die(f'导出后仍找不到 {src}')
        data = src.read_bytes()
        off, size = int(m['Offset']), int(m['Size'])
        wem = data[off:off + size]
        if wem[:4] != b'RIFF' or int.from_bytes(wem[4:8], 'little') + 8 != size:
            die(f'{x["name"]}: 偏移处不是完整 RIFF')
        y = dict(x)
        y.update({'hash': int(m['Hash']), 'mediaId': int(m['MediaId']), 'loc': 'event', 'offset': off, 'size': size,
                  'prefetch': prefetch(data, off, size), 'original_container_size': len(data),
                  'original_wem_sha256': hashlib.sha256(wem).hexdigest(), 'duration': duration(wem, x['name'])})
        out.append(y)
    return out


def main():
    ap = argparse.ArgumentParser(description='重建 / 校验 / 增补补充台词表 extra_plot_lines.json')
    ap.add_argument('--write', action='store_true', help='写回（默认只预览差异）')
    ap.add_argument('--add', metavar='PKG', help='增补的事件包路径，如 ProjectPBZ/Content/Wwise/Events/VO/Plot/XX/Vo_Plot_XX_1')
    ap.add_argument('--subtitle-key'); ap.add_argument('--zh'); ap.add_argument('--ja')
    ap.add_argument('--remove', metavar='NAME', help='删除一条（事件名）')
    a = ap.parse_args()
    if not OUT.exists():
        die(f'找不到 {OUT}')
    old = json.loads(OUT.read_text(encoding='utf-8'))['lines']
    lines = [{k: x[k] for k in ('name', 'pkg', 'subtitle_key', 'zh_text', 'ja_text')} for x in old]
    if a.remove:
        if a.remove not in {x['name'] for x in lines}:
            die(f'表里没有 {a.remove}')
        lines = [x for x in lines if x['name'] != a.remove]
    if a.add:
        if not (a.subtitle_key and a.zh and a.ja):
            die('--add 需要同时给 --subtitle-key --zh --ja')
        pkg = a.add.removesuffix('.uasset') + '.uasset'
        name = Path(pkg).stem
        if name in {x['name'] for x in lines}:
            die(f'{name} 已在表里')
        lines.append({'name': name, 'pkg': pkg, 'subtitle_key': a.subtitle_key, 'zh_text': a.zh, 'ja_text': a.ja})
    new = probe(lines)
    oldmap = {x['name']: x for x in old}
    diffs = 0
    for y in new:
        x = oldmap.get(y['name'])
        if x is None:
            print(f'  + {y["name"]}  hash={y["hash"]} size={y["size"]} prefetch={y["prefetch"]} dur={y["duration"]}'); diffs += 1
            continue
        d = [f'{k}: {x.get(k)} -> {y[k]}' for k in TECH if x.get(k) != y[k]]
        if d:
            diffs += 1; print(f'  ~ {y["name"]}: ' + '; '.join(d))
    for n in set(oldmap) - {y['name'] for y in new}:
        diffs += 1; print(f'  - {n}')
    print(f'共 {len(new)} 条，与现表差异 {diffs} 处')
    if a.write:
        keys = ('name', 'hash', 'mediaId', 'loc', 'pkg', 'offset', 'size', 'prefetch', 'original_container_size',
                'original_wem_sha256', 'duration', 'subtitle_key', 'zh_text', 'ja_text')
        OUT.write_text(json.dumps({'note': NOTE, 'lines': [{k: y[k] for k in keys} for y in new]},
                                  ensure_ascii=False, indent=1), encoding='utf-8')
        print(f'已写入 {OUT.relative_to(ROOT)}')
    elif diffs:
        print('预览模式未写入；确认后加 --write')


if __name__ == '__main__':
    main()
