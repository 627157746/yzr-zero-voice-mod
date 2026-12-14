"""构建前验证槽位与输入指纹，发布前只挂载新产物读回。"""
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def check_character(name):
    if (not name or name.casefold() in ('metadata', 'orig_battle', '_refs', '_template')
            or name.endswith((' ', '.')) or any(c in '<>:"/\\|?*[]' or ord(c) < 32 for c in name)
            or Path(name).is_reserved()):
        raise ValueError('请使用单个有效的角色目录名，建议使用字母、数字和下划线')


def character_arg(name):
    """argparse 入口统一显示角色名错误。"""
    from argparse import ArgumentTypeError
    try:
        check_character(name)
    except ValueError as exc:
        raise ArgumentTypeError(str(exc)) from exc
    return name


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def battle_map():
    mapping = json.loads((ROOT / 'work/metadata/battle_hash_map.json').read_text(encoding='utf8'))
    slots = [str(int(h)) for group in mapping.values() for h in group]
    if len(mapping) != 35 or len(slots) != 269 or len(set(slots)) != len(slots):
        raise ValueError('战斗槽位表应有 35 个分类、269 个唯一 Hash')
    return mapping


def battle_files(directory):
    expected = {str(h) for group in battle_map().values() for h in group}
    files = list(directory.glob('*.wem'))
    names = {p.stem for p in files}
    if names != expected or len(files) != len(expected):
        raise ValueError(f'{directory} 需要 {len(expected)} 条唯一 WEM，实际 {len(files)} 条，'
                         f'缺少 {sorted(expected - names)[:5]}，多余 {sorted(names - expected)[:5]}，请重建 battle')
    for p in files:
        with p.open('rb') as f:
            head = f.read(12)
        if (head[:4] != b'RIFF' or head[8:] != b'WAVE' or p.stat().st_size <= 12
                or int.from_bytes(head[4:8], 'little') + 8 != p.stat().st_size):
            raise ValueError(f'无效或不完整的 WEM：{p}')
    return {int(p.stem): p for p in files}


def battle_sources(source):
    rows = {}
    for event, group in battle_map().items():
        paths = sorted((source / event).glob('*.wav'))
        if len(paths) != len(group):
            raise ValueError(f'{event} 需要 {len(group)} 条 WAV，实际 {len(paths)} 条')
        for slot, p in zip(group, paths):
            rows[str(slot)] = sha(p)
    return rows


def battle_receipt(source, encoded):
    return {'wav': battle_sources(source), 'wem': {str(h): sha(p) for h, p in battle_files(encoded).items()}}


def verified_battle(character):
    check_character(character)
    work = ROOT / 'work' / character / 'battle'
    source = ROOT / 'voice_bank' / character / 'battle'
    files = battle_files(work / 'wem')
    report = work / 'battle_sha256.json'
    if not report.is_file() or json.loads(report.read_text(encoding='utf8')) != battle_receipt(source, work / 'wem'):
        raise ValueError('战斗源音频或 WEM 与构建记录不一致，或旧版本没有记录，请重新构建 battle')
    return files


def cutscene_sources(directory, keys):
    return {key: sha(directory / f'{key}.wav') for key in keys} | {
        name: sha(ROOT / 'work/metadata' / name) for name in ('cutscene_lines.json', 'cutscene_slices.json')}


def publish(changes):
    """逐目录更名，出现异常时反向恢复。备份放在独立目录，恢复失败也不随本轮临时目录删除。"""
    backup = Path(tempfile.mkdtemp(dir=ROOT / '.tmp', prefix='rollback_'))
    saved = []
    installed = []
    try:
        for i, (new, target) in enumerate(changes):
            if target.is_symlink() or target.resolve() != target.absolute() or not target.resolve().is_relative_to(ROOT):
                raise ValueError(f'输出位置不是项目内普通路径：{target}')
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                old = backup / str(i)
                target.rename(old)
                saved.append((old, target))
            new.rename(target)
            installed.append((target, new))
    except BaseException:
        try:
            for current, new in reversed(installed):
                current.rename(new)
            for old, target in reversed(saved):
                old.rename(target)
        except OSError as exc:
            raise RuntimeError(f'自动恢复失败，请保留并检查 {backup}') from exc
        backup.rmdir()
        raise
    shutil.rmtree(backup, ignore_errors=True)
    if backup.exists():
        print(f'旧版本备份未清理，请检查 {backup}')


def verify_package(directory, name, sources, scratch):
    expected = {name + ext for ext in ('.pak', '.ucas', '.utoc')}
    files = list(directory.iterdir())
    if ({p.name for p in files} != expected or not sources
            or any(not p.is_file() or not p.stat().st_size for p in files)):
        raise ValueError(f'缺少有效同名三件套，或存在额外文件：{directory}')
    listing, report = scratch / 'containers.txt', scratch / 'readback.tsv'
    listing.write_text('\n'.join(sources), encoding='utf8')
    exe = ROOT / 'tools/PbzExtract/bin/Release/net10.0/PbzExtract.exe'
    subprocess.run([exe, 'batch-raw', '--list', listing, '--manifest', report], check=True,
                   env=dict(os.environ, PBZ_PAKS=str(directory.resolve())))
    with report.open(encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f, delimiter='\t'))
    if len(rows) != len(sources) or {r['path'] for r in rows} != sources.keys():
        raise ValueError('成品读回的容器清单不完整')
    for row in rows:
        src = sources[row['path']]
        if (row['container'] != name + '.utoc' or int(row['size']) != src.stat().st_size
                or row['sha256'] != sha(src)):
            raise ValueError(f'成品读回不一致：{src}')
    print(f'已从成品读回 {len(rows)} 个容器，SHA-256 全部一致')


def release_change(new, target, name):
    if target.exists():
        allowed = {name + ext for ext in ('.pak', '.ucas', '.utoc')}
        if any(p.name not in allowed or not p.is_file() for p in target.iterdir()):
            raise ValueError(f'发布目录存在其他文件，请先备份移出：{target}')
    return new, target
