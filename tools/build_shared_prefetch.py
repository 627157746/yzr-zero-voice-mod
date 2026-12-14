# -*- coding: utf-8 -*-
"""生成 / 校验 work/metadata/shared_prefetch.json（共享资源库媒体的 Prefetch 副本表）。

背景：VO_CN.ubulk / VO_CN_Seq.ubulk 里的媒体除了主流，还在别处存了一份开头的 Prefetch 副本。
游戏先读副本（长度 = 元数据里的 PrefetchSize），再从主流第 PrefetchSize 字节接着读。
只换主流、不换副本，游戏拿到的是「原版开头 + 新数据」，整段解坏，表现为整片（含其他角色）无声。
build_plot_mod.py 读这张表，把主流和副本一起写。

用法（需先 . .\\env.ps1）：
  python tools/build_shared_prefetch.py
      重建表。覆盖 cutscene_slices.json 的全部切片 + original_manifest.json 里放在共享库的条目。
      新登记过场切片（scan_cutscene_lines.py register --write）后必须重跑，否则打包报错。
  python tools/build_shared_prefetch.py --verify .tmp/<角色>_build/cn
      按游戏读法（副本 + 主流）从暂存容器拼出每个共享库媒体，与 coverage.json 记录的新 wem 指纹逐个比对。

规则：PrefetchSize 只取游戏元数据（PbzExtract dump-prefetch），不靠字节猜；
副本位置必须在同一容器内唯一、与任何主流不重叠、且与主流开头逐字节相同，否则整表不生成。
"""
import argparse, csv, hashlib, json, os, subprocess, sys
from collections import Counter, defaultdict
from pathlib import Path

try: sys.stdout.reconfigure(encoding='utf-8')
except Exception: pass

ROOT = Path(__file__).resolve().parents[1]
META = ROOT / 'work/metadata'
OUT = META / 'shared_prefetch.json'
RAW = META / 'raw_ubulks'
EXE = ROOT / 'tools/PbzExtract/bin/Release/net10.0/PbzExtract.exe'
TMP = ROOT / '.tmp/shared_prefetch'
LOCS = ('VO_CN', 'VO_CN_Seq')


def die(msg):
    print(f'错误: {msg}')
    sys.exit(1)


def raw_path(loc):
    return RAW / f'ProjectPBZ_Content_Wwise_{loc}.ubulk'


def dump_metadata():
    """调 PbzExtract dump-prefetch 导出每个共享库媒体的 PrefetchSize 与主流 Offset/Size。"""
    for k in ('PBZ_PAKS', 'PBZ_USMAP', 'PBZ_AES', 'PBZ_NATIVES'):
        if not os.environ.get(k):
            die(f'缺少环境变量 {k}，请先执行 . .\\env.ps1')
    if not EXE.exists():
        die(f'找不到 {EXE}，请先编译 tools/PbzExtract（dotnet build -c Release）')
    TMP.mkdir(parents=True, exist_ok=True)
    meta = {}
    for loc in LOCS:
        out = TMP / f'{loc}.csv'
        r = subprocess.run([str(EXE), 'dump-prefetch', f'ProjectPBZ/Content/Wwise/{loc}', '--out', str(out)],
                           capture_output=True, text=True, encoding='utf-8', errors='replace', stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            die(f'dump-prefetch {loc} 失败：\n{r.stdout}{r.stderr}')
        print(r.stdout.strip().splitlines()[-1])
        with open(out, encoding='utf-8-sig') as f:
            for row in csv.DictReader(f):
                meta[(loc, int(row['Hash']))] = (int(row['PrefetchSize']), int(row['Offset']), int(row['Size']))
    return meta


def wanted():
    """需要登记的共享库媒体：全部过场切片 + 837 条里放在 VO_CN / VO_CN_Seq 的条目。"""
    items = []
    for s in json.loads((META / 'cutscene_slices.json').read_text(encoding='utf-8'))['slices']:
        items.append((s['name'], s['loc'], s['hash'], s['offset'], s['size']))
    for x in json.loads((META / 'original_manifest.json').read_text(encoding='utf-8')):
        if x['loc'] in LOCS:
            items.append((x['name'], x['loc'], x['hash'], x['offset'], x['size']))
    bad = [i for i in items if i[1] not in LOCS]
    if bad:
        die(f'出现非共享库位置的条目：{bad[:3]}')
    return items


def build():
    meta = dump_metadata()
    data = {loc: raw_path(loc).read_bytes() for loc in LOCS}
    mains = defaultdict(list)
    for (loc, _), (_, off, size) in meta.items():
        if off >= 0:
            mains[loc].append((off, off + size))
    entries, no_pf, errors = [], [], []
    seen = set()
    for name, loc, h, off, size in wanted():
        if (loc, h) in seen:
            continue
        seen.add((loc, h))
        if (loc, h) not in meta:
            errors.append(f'{name}: 游戏元数据里找不到 {loc}:{h}'); continue
        pf, moff, msize = meta[(loc, h)]
        if (moff, msize) != (off, size):
            errors.append(f'{name}: 元数据位置 {moff}/{msize} 与登记的 {off}/{size} 不符'); continue
        if pf == 0:
            no_pf.append([loc, h]); continue
        if pf > size:
            errors.append(f'{name}: PrefetchSize {pf} 大于媒体 {size}'); continue
        d = data[loc]; head = d[off:off + pf]
        hits, i = [], d.find(head[:64])
        while i != -1:
            if i != off and d[i:i + pf] == head and not any(i < b and a < i + pf for a, b in mains[loc]):
                hits.append(i)
            i = d.find(head[:64], i + 1)
        if len(hits) != 1:
            errors.append(f'{name}: Prefetch 副本候选 {len(hits)} 处（需恰好 1 处）'); continue
        entries.append({'name': name, 'loc': loc, 'hash': h, 'prefetch': pf, 'prefetch_offset': hits[0],
                        'prefetch_sha256': hashlib.sha256(d[hits[0]:hits[0] + pf]).hexdigest()})
    for loc in LOCS:
        r = sorted((e['prefetch_offset'], e['prefetch_offset'] + e['prefetch']) for e in entries if e['loc'] == loc)
        if any(b[0] < a[1] for a, b in zip(r, r[1:])):
            errors.append(f'{loc}: 副本区间互相重叠')
    if errors:
        print(f'{len(errors)} 个条目无法确定 Prefetch 副本，不生成表：')
        for e in errors[:50]:
            print('  ' + e)
        sys.exit(1)
    OUT.write_text(json.dumps({
        'note': '共享资源库 VO_CN / VO_CN_Seq 中被替换媒体的 Prefetch 副本位置。PrefetchSize 取自游戏元数据'
                '（PbzExtract dump-prefetch），副本位置按字节匹配唯一确定。由 tools/build_shared_prefetch.py 生成，'
                'build_plot_mod.py 读取；不要手改。',
        'entries': entries, 'no_prefetch': no_pf}, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'已写入 {OUT.relative_to(ROOT)}：需写副本 {len(entries)} 个'
          f'（{dict(Counter(e["loc"] for e in entries))}），无副本 {len(no_pf)} 个')


def verify(work):
    work = Path(work)
    cov_path = work / 'coverage.json'
    if not cov_path.exists():
        die(f'找不到 {cov_path}，请先用 build_plot_mod.py --stage 构建')
    if not OUT.exists():
        die(f'找不到 {OUT}')
    sp = {(e['loc'], e['hash']): e for e in json.loads(OUT.read_text(encoding='utf-8'))['entries']}
    names = {n: (loc, h) for n, loc, h, _, _ in wanted()}
    files, ok, bad = {}, 0, []
    for c in json.loads(cov_path.read_text(encoding='utf-8')):
        if c.get('battle') or c['name'] not in names:
            continue
        loc, h = names[c['name']]
        rec = sp.get((loc, h))
        if rec is None:
            continue  # PrefetchSize=0：游戏直接读主流，打包器的回读已覆盖
        p = work / 'Cooked' / c['container']
        f = files.setdefault(p, open(p, 'rb'))
        n = rec['prefetch']
        f.seek(rec['prefetch_offset']); head = f.read(n)
        f.seek(c['offset']); body = f.read(c['wem_size'])
        game = head[:c['wem_size']] if n >= c['wem_size'] else head + body[n:]
        if hashlib.sha256(game).hexdigest() == c['wem_sha256']:
            ok += 1
        else:
            bad.append(c['name'])
    for f in files.values():
        f.close()
    print(f'按游戏读法拼出的共享库媒体：一致 {ok} 个，不一致 {len(bad)} 个')
    for b in bad:
        print('  不一致: ' + b)
    if bad:
        sys.exit(1)


def main():
    ap = argparse.ArgumentParser(description='生成 / 校验共享资源库 Prefetch 副本表')
    ap.add_argument('--verify', metavar='WORK_DIR', help='校验暂存容器，如 .tmp/<角色>_build/cn')
    a = ap.parse_args()
    verify(a.verify) if a.verify else build()


if __name__ == '__main__':
    main()
