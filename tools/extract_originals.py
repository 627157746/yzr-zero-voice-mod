# -*- coding: utf-8 -*-
"""批量提取原版 .ubulk，并为受创类逐条响度匹配准备原版 WAV。"""
import argparse
from collections import defaultdict
import csv
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import shutil
import subprocess
import sys
import tempfile

if __name__ == '__main__':
    sys.dont_write_bytecode = True  # 预览、检查也不在项目里生成缓存
    sys.stdout.reconfigure(encoding='utf-8')

if __package__:
    from . import build_plot_mod as pack
else:
    import build_plot_mod as pack

ROOT = Path(__file__).resolve().parents[1]
META = ROOT / 'work/metadata'
RAW = META / 'raw_ubulks'
ORIG_BATTLE = ROOT / 'work/orig_battle'
VGM = ROOT / 'tools/vgmstream/vgmstream-cli.exe'
BATTLE_CONTAINERS = [rel for rel, table in pack.BATTLE_CONTAINERS]
SHARED = 'ProjectPBZ/Content/Wwise/VO_CN.ubulk'


def extractor():
    """定位 PbzExtract.exe；找不到直接报错，不猜路径。"""
    cand = [
        os.path.join(ROOT, 'tools', 'PbzExtract', 'bin', 'Release', 'net10.0', 'PbzExtract.exe'),
        os.path.join(ROOT, 'tools', 'PbzExtract', 'bin', 'Debug', 'net10.0', 'PbzExtract.exe'),
    ]
    for p in cand:
        if os.path.exists(p):
            return p
    sys.exit('错误: 找不到 PbzExtract.exe，请先编译：\n'
             '  .\\tools\\build-extract.ps1')


def require_env():
    """PbzExtract 依赖环境变量，缺了直说。"""
    need = ['PBZ_PAKS', 'PBZ_USMAP', 'PBZ_AES', 'PBZ_NATIVES']
    miss = [k for k in need if not os.environ.get(k)]
    if miss:
        sys.exit('错误: 缺少环境变量 %s\n请先执行: . .\\env.ps1' % ', '.join(miss))


def _load(name):
    return json.loads((META / name).read_text(encoding='utf-8'))


def _containers(battle, plot, extra):
    """虚拟路径 → (容器总长, 需要核验的媒体偏移、大小、原版指纹)。"""
    sizes = {}
    checks = defaultdict(list)
    if battle:
        hashes = {int(h) for hs in _load('battle_hash_map.json').values() for h in hs}
        for rel, table in pack.BATTLE_CONTAINERS:
            offsets = pack.read_offsets(table)
            sizes[rel] = max(off + n for off, n in offsets.values())
            for h in hashes.intersection(offsets):
                checks[rel].append((*offsets[h], None))
            hashes.difference_update(offsets)
        if hashes:
            raise ValueError(f'偏移表缺少战斗 Hash: {sorted(hashes)}')
    rows = _load('original_manifest.json') if plot else []
    if extra:
        lines = _load('extra_plot_lines.json')['lines']
        if extra is not True:
            lines = [x for x in lines if x['name'] in extra]
            missing = set(extra) - {x['name'] for x in lines}
            if missing:
                raise ValueError(f'未登记的补充台词: {sorted(missing)}')
        rows.extend(lines)
    for x in rows:
        if x['loc'] == 'event' and x['pkg'].endswith('.uasset'):
            rel = x['pkg'].removesuffix('.uasset') + '.ubulk'
        elif x['loc'] in pack.SHARED_LOCS:
            rel = f"ProjectPBZ/Content/Wwise/{x['loc']}.ubulk"
        else:
            raise ValueError(f"未知媒体位置: {x['name']}")
        if sizes.setdefault(rel, x['original_container_size']) != x['original_container_size']:
            raise ValueError(f'清单大小冲突: {rel}')
        checks[rel].append((x['offset'], x['size'], x['original_wem_sha256']))
    return {rel: (sizes[rel], checks[rel]) for rel in sorted(sizes)}


def plot_containers():
    return list(_containers(False, True, False))


def _destinations(rel, battle, plot):
    if battle and rel in BATTLE_CONTAINERS:
        yield RAW / Path(rel).name
    if plot and (rel not in BATTLE_CONTAINERS or rel == SHARED):
        yield RAW / rel.replace('/', '_')


def _validate_file(path, size, checks):
    if not path.is_file():
        raise FileNotFoundError(f'缺少容器 {path}')
    if path.stat().st_size != size:
        raise ValueError(f'容器大小不符 {path}，预期 {size} 字节')
    with path.open('rb') as f:
        for off, n, digest in checks:
            f.seek(off)
            data = f.read(n)
            if len(data) != n or (digest and pack.digest(data) != digest):
                raise ValueError(f'原版媒体长度或指纹不符 {path} @ {off}')
            pack.riff_check(data, f'{path} @ {off}')


def _references():
    """响度脚本按事件中文媒体顺序匹配。共享 Hash 也要为每个事件保留对应序号。"""
    offsets = pack.read_offsets(dict(pack.BATTLE_CONTAINERS)[SHARED])
    for ev, hashes in _load('battle_hash_map.json').items():
        if '_hurt' not in ev.lower():
            continue
        langs = _load(f'events/{ev}.json')[0]['EventCookedData']['EventLanguageMap']
        media = next((x['Value']['Media'] for x in langs if x['Key']['LanguageName'] == 'Chinese'), [])
        if not set(map(int, hashes)).issubset({m['PackagedFile']['Hash'] for m in media}):
            raise ValueError(f'{ev} 中文 Media 与战斗槽位不符')
        for idx, m in enumerate(media):
            tag = PureWindowsPath(m['DebugName']).stem
            wav = ORIG_BATTLE / ev / 'wav' / f'{idx:03d}_{tag} (Chinese).wav'
            yield wav, offsets[m['PackagedFile']['Hash']]


def _validate_wav(path):
    import soundfile as sf
    if not path.is_file():
        raise FileNotFoundError(f'缺少原版受创参考 {path}')
    with sf.SoundFile(str(path)) as sound:
        if (sound.format, sound.subtype, sound.channels, sound.samplerate) != ('WAV', 'PCM_16', 1, 48000) or not sound.frames:
            raise ValueError(f'原版参考格式错误或无采样 {path}')


def validate_originals(battle: bool, plot: bool, extra: bool | set[str] = False) -> list[str]:
    """只读检查。extra 可为 True（全部）或已备好音频的补充事件名集合。"""
    errors = []
    try:
        for rel, checks in _containers(battle, plot, extra).items():
            for dst in _destinations(rel, battle, plot):
                try:
                    _validate_file(dst, *checks)
                except (OSError, ValueError) as e:
                    errors.append(str(e))
        if battle:
            refs = dict(_references())
            for dst in refs:
                try:
                    _validate_wav(dst)
                except (OSError, ValueError, RuntimeError, ImportError) as e:
                    errors.append(str(e))
            for folder in {x.parent for x in refs}:
                for wav in folder.glob('*(Chinese).wav'):
                    if wav not in refs:
                        errors.append(f'多余受创参考会影响媒体排序: {wav}')
    except (OSError, ValueError, KeyError, IndexError) as e:
        errors.append(f'原版清单读取失败: {e}')
    return errors


def _sha256(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def _extract(plan, battle, plot, tmp):
    # 首次提取只挂载一次。重跑时比对游戏中同名文件的完整 SHA-256，绝不改写旧文件。
    existing, missing = {}, []
    for rel, checks in plan.items():
        for path in _destinations(rel, True, True):
            if path.exists():
                _validate_file(path, *checks)
                existing.setdefault(rel, []).append(path)
        if rel not in existing:
            missing.append(rel)
    exe = extractor()
    for keys, mode in ((existing, 'verify'), (missing, 'extract')):
        if not keys:
            continue
        listing = tmp / f'{mode}.txt'
        listing.write_text('\n'.join(keys), encoding='utf-8')
        report = tmp / f'{mode}.tsv'
        cmd = [exe, 'batch-raw', '--list', listing, '--manifest', report]
        if mode == 'extract':
            cmd.extend(['--out', tmp])
        subprocess.run(cmd, check=True)
        with report.open(encoding='utf-8') as f:
            digests = {x['path']: x['sha256'] for x in csv.DictReader(f, delimiter='\t')}
        for rel in keys:
            paths = existing.get(rel, [tmp / rel.replace('/', '_')])
            for path in paths:
                if _sha256(path) != digests[rel]:
                    raise ValueError(f'文件与当前游戏不符: {path}。请核实游戏版本并备份旧文件')
            if mode == 'extract':
                _validate_file(paths[0], *plan[rel])
    RAW.mkdir(parents=True, exist_ok=True)
    for rel in plan:
        src = existing[rel][0] if rel in existing else None
        for dst in _destinations(rel, battle, plot):
            if src is None:
                (tmp / rel.replace('/', '_')).rename(dst)
                src = dst
            elif not dst.exists():
                try:
                    os.link(src, dst)
                except OSError as e:
                    print(f'硬链接创建失败 {e}，改为复制 {dst.name}')
                    with src.open('rb') as inp, dst.open('xb') as out:
                        shutil.copyfileobj(inp, out)
    print(f'容器已校验，新提取 {len(missing)}，已有 {len(existing)}')


def _decode_refs(refs, tmp):
    # 同一份 VO_CN 可以直接按 offsets 取出所有受创 WEM，不必多次重新挂载游戏。
    with (RAW / Path(SHARED).name).open('rb') as f:
        for wav, (off, n) in refs.items():
            if wav.exists():
                _validate_wav(wav)
                continue
            f.seek(off)
            data = f.read(n)
            pack.riff_check(data, wav)
            wem = tmp / 'reference.wem'
            decoded = tmp / 'reference.wav'
            wem.write_bytes(data)
            subprocess.run([VGM, '-o', decoded, wem], stdout=subprocess.DEVNULL, check=True)
            _validate_wav(decoded)
            wav.parent.mkdir(parents=True, exist_ok=True)
            decoded.rename(wav)
    print(f'已准备 {len(refs)} 条原版受创参考音频')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--character', help='兼容已有命令，原版资源由所有角色共享')
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--all', action='store_true', help='提取战斗、原版受创参考和基础剧情')
    g.add_argument('--battle-only', action='store_true', help='提取战斗容器和原版受创参考')
    g.add_argument('--plot-only', action='store_true', help='提取基础剧情容器')
    ap.add_argument('--include-extra', action='store_true', help='同时提取已登记的补充剧情容器')
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument('--dry-run', action='store_true', help='只预览目标清单，不读取游戏或写文件')
    mode.add_argument('--check-only', action='store_true', help='只检查已有容器及原版参考，不挂载游戏')
    args = ap.parse_args()
    if args.battle_only and args.include_extra:
        ap.error('--include-extra 需要 --plot-only 或 --all')
    battle, plot = not args.plot_only, not args.battle_only
    plan = _containers(battle, plot, args.include_extra)
    refs = dict(_references()) if battle else {}
    print(f'需准备 {len(plan)} 个独立容器、{len(refs)} 条原版参考音频')
    if args.dry_run:
        for rel in plan:
            print('[dry]', rel, '->', ', '.join(p.name for p in _destinations(rel, battle, plot)))
        for wav in refs:
            print('[dry]', wav.relative_to(ROOT))
        return
    if not args.check_only:
        require_env()
        if any(not p.exists() for p in refs) and not VGM.is_file():
            raise FileNotFoundError(f'准备受创参考需要 vgmstream: {VGM}')
        (ROOT / '.tmp').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / '.tmp', prefix='originals_') as work:
            _extract(plan, battle, plot, Path(work))
            if battle:
                _decode_refs(refs, Path(work))
    errors = validate_originals(battle, plot, args.include_extra)
    if errors:
        raise ValueError(f'发现 {len(errors)} 个问题，前 10 项如下\n' + '\n'.join(errors[:10]))
    print('原版资源检查通过')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, IndexError, RuntimeError, ImportError, subprocess.CalledProcessError) as e:
        sys.exit(f'提取或检查失败: {e}')
