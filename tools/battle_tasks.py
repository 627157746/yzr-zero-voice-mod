"""按战斗打包顺序列出素材状态，并为缺失槽位导出 TTS 任务。"""
import argparse
from collections import Counter
import csv
import json
import math
from pathlib import Path
import sys
from tempfile import mkdtemp

if __package__:
    from . import build_guard as guard, battle_timing
    from .build_plot_mod import BATTLE_CONTAINERS, ROOT, read_offsets
    from .check_assets import check_wav
else:
    import build_guard as guard
    import battle_timing
    from build_plot_mod import BATTLE_CONTAINERS, ROOT, read_offsets
    from check_assets import check_wav


def add_selection(parser):
    parser.add_argument('--character', required=True)
    parser.add_argument('--event', help='完整的战斗分类名')
    parser.add_argument('--slot', type=int, help='从 0 开始，配合 --event 使用')


def table(name, key):
    with (ROOT / 'voice_bank/_template' / name).open(encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f))
    indexed = {row[key]: row for row in rows}
    if len(rows) != len(indexed) or any(not all(row.values()) for row in rows):
        raise ValueError(f'{name} 有重复键或空字段')
    return indexed


def inventory(event_dir, count):
    """完整分类遵循打包器排序。部分分类只接受显式编号，避免中间缺口导致错位。"""
    files = sorted(event_dir.glob('*.wav'))
    if len(files) == count:
        return dict(enumerate(files))
    expected = {f'{i:03d}.wav': i for i in range(count)}
    if any(p.name not in expected for p in files):
        raise ValueError(f'{event_dir} 文件数量不符，不能推断顺序，请核对 000.wav 起的连续编号')
    return {expected[p.name]: p for p in files}


def tasks(args):
    character = args.character
    guard.check_character(character)
    mapping = guard.battle_map()
    refs = battle_timing.references(ROOT / 'work/metadata', mapping)
    usage = {k: int(v['static_refs']) for k, v in table('battle_usage.csv', 'event').items()}
    total_refs = sum(usage.values())
    if usage.keys() != mapping.keys() or min(usage.values()) < 0 or not total_refs:
        raise ValueError('静态引用统计与战斗分类不符')
    prompts = table('battle_prompts.csv', 'event')
    timing = table('battle_timing.csv', 'hash')
    hashes = [str(h) for group in mapping.values() for h in group]
    if mapping.keys() != prompts.keys() or set(hashes) != timing.keys() or len(set(hashes)) != len(hashes):
        raise ValueError('分类或媒体 Hash 与战斗槽位表不一致，请核实模板版本')
    capacities = {}
    for _, filename in BATTLE_CONTAINERS:
        for h, (_, size) in read_offsets(filename).items():
            if str(h) in timing:
                if str(h) in capacities:
                    raise ValueError(f'重复媒体位置 {h}')
                capacities[str(h)] = size
    if capacities.keys() != timing.keys():
        raise ValueError('战斗偏移表缺少槽位，请核对游戏版本')
    if args.event is not None and args.event not in mapping:
        raise ValueError('未知分类，请按 battle_hash_map.json 填写完整事件名')
    if args.slot is not None and (not args.event or not 0 <= args.slot < len(mapping[args.event])):
        raise ValueError('--slot 需要有效的 --event，编号从 0 开始且不能超出分类')
    for event, group in mapping.items():
        if args.event and event != args.event:
            continue
        directory = ROOT / 'voice_bank' / character / 'battle' / event
        conflict = None
        try:
            files = inventory(directory, len(group))
        except ValueError as exc:
            conflict = str(exc)
            files = {}
        for i, h in enumerate(group):
            if args.slot is not None and i != args.slot:
                continue
            h = str(h)
            p = files.get(i, directory / f'{i:03d}.wav')
            error = check_wav(p, strict=True) if i in files else conflict
            status = '缺失' if i not in files else ('格式异常' if error else '格式通过')
            if conflict:
                status = '待核对顺序'
            sr, total, active = (int(timing[h][k]) for k in ('sample_rate', 'total_samples', 'active_samples'))
            if sr <= 0 or not 0 < active <= total or capacities[h] <= 0:
                raise ValueError(f'时长或容量异常 {h}')
            yield dict(event=event, slot=i, hash=h, status=status, target=p.relative_to(ROOT).as_posix(),
                       static_refs=usage[event], static_percent=round(100 * usage[event] / total_refs, 2),
                       **refs[h], **battle_timing.measure(p if i in files and not error else None, refs[h]['max_duration_sec']),
                       active_sec=round(active / sr, 5), total_sec=round(total / sr, 5),
                       capacity_bytes=capacities[h], **{k: v for k, v in prompts[event].items() if k != 'event'},
                       issue=error or '')


def tts_job(row, lang):
    variants = row[lang].split('|')
    return dict(name=f"{lang}_{row['slot']:03d}_{row['hash']}", event=row['event'],
                text=variants[row['slot'] % len(variants)], lang=lang,
                style='，'.join([row['voice'], row['emotion'], '力度' + row['intensity'], row['delivery']]),
                **{k: row[k] for k in ('slot', 'hash', 'active_sec', 'total_sec', 'capacity_bytes')})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_selection(parser)
    parser.add_argument('--sort', choices=['slot', 'usage'], default='slot', help='默认槽位顺序，usage 按静态引用降序')
    parser.add_argument('--hurt-only', action='store_true', help='只列受创四类')
    parser.add_argument('--min-duration', type=float, help='筛选原版总长和最短事件参考时长都足够的槽位，单位秒')
    parser.add_argument('--tts', choices=['zh', 'ja'], help='额外导出缺失槽位的语气词脚本')
    parser.add_argument('--all-routes', action='store_true', help='也导出建议换声、录音或切片的缺失槽位')
    args = parser.parse_args()
    if args.all_routes and not args.tts:
        parser.error('--all-routes 需要 --tts')
    rows = list(tasks(args))
    if args.hurt_only:
        rows = [r for r in rows if '_hurt' in r['event'].lower()]
    if args.min_duration is not None:
        if not math.isfinite(args.min_duration) or args.min_duration <= 0:
            parser.error('--min-duration 需要正的有限秒数')
        rows = [r for r in rows if min(r['total_sec'], r['max_duration_sec']) >= args.min_duration]
    if not rows:
        parser.error('没有符合筛选条件的槽位，请调整条件')
    if args.sort == 'usage':
        rows.sort(key=lambda r: -r['static_refs'])
    directory = ROOT / 'work' / args.character / 'battle_tasks'
    directory.mkdir(parents=True, exist_ok=True)
    # 每次产生新文件，避免覆盖用户编辑过的脚本或在空结果时误用旧清单。
    folder = Path(mkdtemp(prefix='plan_', dir=directory))
    with (folder / 'tasks.csv').open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=[*rows[0], 'candidate'])
        writer.writeheader()
        writer.writerows(rows)
    print(f'共 {len(rows)} 个槽位，{dict(Counter(row["status"] for row in rows))}')
    progress = Counter(r['event'] for r in rows if r['status'] == '格式通过')
    for event, count in Counter(r['event'] for r in rows).items():
        print(f'{event} 本次筛选格式通过 {progress[event]}/{count}')
    print(folder / 'tasks.csv')
    if args.tts:
        jobs = [tts_job(row, args.tts) for row in rows if row['status'] == '缺失'
                and (args.all_routes or row['route'] == 'TTS')]
        print(f'待合成 {len(jobs)} 条，未调用任何语音服务')
        if jobs:
            script = folder / f'tts_{args.tts}.json'
            script.write_text(json.dumps(jobs, indent=2, ensure_ascii=False), encoding='utf8')
            print(script)
    return int(any(row['issue'] for row in rows))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf8')
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError) as exc:
        sys.exit(f'战斗清单生成失败：{exc}')
