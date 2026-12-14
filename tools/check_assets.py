"""只读检查 voice_bank 素材、原版资源及会参与打包的工作文件。"""
import argparse
import json
from pathlib import Path
import sys
if __package__:
    from . import build_guard as guard, battle_timing
else:
    import build_guard as guard
    import battle_timing

if __name__ == '__main__':
    sys.dont_write_bytecode = True
if __package__:
    from .extract_originals import validate_originals
else:
    from extract_originals import validate_originals

ROOT = Path(__file__).resolve().parents[1]
META = ROOT / 'work/metadata'


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def names(items):
    return f'{len(items)} 项（{", ".join(sorted(items)[:5])}{"…" if len(items) > 5 else ""}）'


def valid_riff(path, *, streaming=False):
    # TTS 流式 WAV 可能用未知长度（0xffffffff 或 data=0xffffff00），另由 soundfile 检查样本。
    with path.open('rb') as f:
        header = f.read(44)
    declared = int.from_bytes(header[4:8], 'little')
    actual = path.stat().st_size
    unknown = declared == 0xffffffff or (declared == 0xffffff24 and header[36:44] == b'data\x00\xff\xff\xff')
    return (actual > 12 and header[:4] == b'RIFF' and header[8:12] == b'WAVE'
            and (declared + 8 == actual or (streaming and unknown)))


def check_wav(path, *, mono=True, strict=False):
    import soundfile as sf
    try:
        if not valid_riff(path, streaming=True):
            return f'文件头或 WAV 长度无效：{path.relative_to(ROOT)}'
        info = sf.info(path)
    except (OSError, RuntimeError) as exc:
        return f'无法读取 {path.relative_to(ROOT)}：{exc}'
    if info.format not in ('WAV', 'WAVEX') or info.frames <= 0:
        return f'不是有效的 WAV 或没有样本：{path.relative_to(ROOT)}'
    if (mono and info.channels != 1) or (strict and (info.samplerate != 48000 or info.subtype != 'PCM_16')):
        expected = '48 kHz PCM 16 位单声道' if strict else '单声道'
        return (f'{path.relative_to(ROOT)} 需为{expected}，'
                f'实际 {info.samplerate} Hz / {info.subtype} / {info.channels} 声道')


def check_wems(directory, expected, errors, *, required):
    files = {p.stem: p for p in directory.glob('*.wem')}
    if required and (missing := expected - files.keys()):
        errors.append(f'{directory.relative_to(ROOT)} 缺少 WEM {names(missing)}，请重新构建')
    if stale := files.keys() - expected:
        errors.append(f'{directory.relative_to(ROOT)} 有旧 WEM {names(stale)}，请先备份移出')
    if required:
        for path in files.values():
            if not valid_riff(path):
                errors.append(f'无效或不完整的 WEM：{path.relative_to(ROOT)}')


def check_battle(bank, work, combined, errors):
    mapping = guard.battle_map()
    refs = battle_timing.references(META, mapping)
    source = bank / 'battle'
    print(f'[战斗] 清单共 {len(mapping)} 类、{sum(map(len, mapping.values()))} 个槽位')
    if not source.is_dir():
        errors.append(f'缺少战斗音色目录 {source.relative_to(ROOT)}')
    else:
        warnings = 0
        for event, slots in mapping.items():
            files = sorted((source / event).glob('*.wav'))
            if len(files) != len(slots):
                errors.append(f'{event} 需要 {len(slots)} 条，实际 {len(files)} 条')
            for i, path in enumerate(files):
                if error := check_wav(path, strict=True):
                    errors.append(error)
                elif len(files) == len(slots):
                    ref = refs[str(slots[i])]
                    timing = battle_timing.measure(path, ref['max_duration_sec'])
                    if timing['duration_over_sec'] > .001:
                        warnings += 1
                        print(f"[注意] {event} #{i:03d} Hash {slots[i]} 总长 {timing['actual_duration_sec']}s，"
                              f"估计发声 {timing['actual_active_sec']}s，超过 MaximumDuration "
                              f"{timing['duration_over_sec']}s，引用 {ref['shared_events'] or event}")
        if warnings:
            print(f'[注意] {warnings} 条超过事件参考时长 1ms 以上。请复听尾音，未阻止构建。')
        if combined:
            try:
                guard.verified_battle(bank.name)
            except (OSError, ValueError) as exc:
                errors.append(str(exc))


def check_cutscene(source, work, character, lang, errors):
    registered = load(META / 'cutscene_lines.json')
    keys = {line['key'] for line in registered['lines']}
    wavs = {p.stem: p for p in source.glob('*.wav')}
    directory = work / 'cutscene_wem'
    if wavs:
        if missing := keys - wavs.keys():
            errors.append(f'过场音频缺少 {names(missing)}，请核对 --export-lines 导出的清单')
        for key in keys & wavs.keys():
            if error := check_wav(wavs[key]):
                errors.append(error)
        if extra := wavs.keys() - keys:
            print(f'[可选] 未登记过场音频将忽略 {names(extra)}')
    if not any(directory.glob('*.wem')):
        if wavs:
            errors.append('过场 WAV 尚未生成切片，请先执行 build_cutscene_voice.py，或移出本次不替换的过场素材')
        else:
            print('[可选] 未提供过场素材，保留过场原声')
        return
    report_path = work / 'cutscene_report.json'
    if not report_path.is_file():
        errors.append('检测到将自动打包的过场 WEM，缺少 cutscene_report.json，请重新生成切片')
        return
    report = load(report_path)
    expected = {str(s['hash']) for s in report['slices']}
    allowed = {str(s['hash']) for s in load(META / 'cutscene_slices.json')['slices']}
    if (report['character'] != character or report['lang'] != lang or not expected <= allowed
            or len(report['blocks']) != len(registered['blocks']) or len(report['mutes']) != len(registered['mutes'])):
        errors.append('过场报告与角色、语言或当前登记表不符，请重新生成切片')
    check_wems(directory, expected, errors, required=True)
    if not wavs:
        errors.append('工作目录有过场 WEM 但没有对应源音频，请核实并移出旧切片或重新生成')
    elif (keys <= wavs.keys() and report.get('inputs') != guard.cutscene_sources(source, keys)):
        errors.append('过场源文件与报告不一致或报告版本过旧，请重新生成切片')
    for row in report['slices']:
        p = directory / f"{row['hash']}.wem"
        if p.exists() and row.get('sha256') != guard.sha(p):
            errors.append('过场 WEM 与报告不一致或缺少指纹，请重新生成切片')
            break
    print(f'[过场] 报告登记 {len(expected)} 个切片，打包器会自动带上')


def check_plot(bank, work, character, lang, errors):
    source = bank / 'plot' / lang
    staging = work / 'plot' / lang
    rows = load(META / 'master_manifest_837.json')
    names_in_pack = {row['name'] for row in rows}
    template = load(ROOT / 'voice_bank/_template/plot_manifest.json')
    if (len(rows) != len(names_in_pack) or len(template) != len(rows)
            or {row['event_name'] for row in template} != names_in_pack):
        errors.append('剧情台词模板与打包清单的事件名不一致或存在重复')
    wavs = {p.stem: p for p in source.glob('*.wav')}
    print(f'[剧情 {lang}] 匹配 {len(wavs.keys() & names_in_pack)} / {len(rows)} 条')
    if missing := names_in_pack - wavs.keys():
        errors.append(f'{source.relative_to(ROOT)} 缺少主剧情 {names(missing)}')
    if extra := wavs.keys() - names_in_pack:
        print(f'[可选] 主目录未登记的 WAV 将忽略 {names(extra)}')
    for name in names_in_pack & wavs.keys():
        if error := check_wav(wavs[name]):
            errors.append(error)
    untranslated = {x['event_name'] for x in template if x['zh_text'] and not x[f'{lang}_text']}
    if untranslated:
        print(f'[未验证] 以下事件无官方译文，请试听核对自译音频 {names(untranslated)}')
    print('[未验证] 按事件名匹配台词，声音内容和空台词静音需另行试听核实')
    check_cutscene(source / 'cutscene', staging, character, lang, errors)
    lines = {x['name'] for x in load(META / 'extra_plot_lines.json')['lines']}
    extras = {p.stem: p for p in (source / 'extra').glob('*.wav')}
    if unknown := extras.keys() - lines:
        print(f'[可选] 补充台词中未登记的 WAV 将忽略 {names(unknown)}')
    selected = lines & extras.keys()
    print(f'[可选] 补充台词 {len(selected)} / {len(lines)} 条，其余保留原声')
    for name in selected:
        if error := check_wav(extras[name], mono=False):
            errors.append(error)
    return selected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--character', required=True, help='voice_bank 下的角色目录名')
    parser.add_argument('--type', required=True, choices=['battle', 'plot', 'plotbattle'])
    parser.add_argument('--lang', choices=['zh', 'ja'], default='ja', help='剧情语言，默认 ja')
    args = parser.parse_args()
    guard.check_character(args.character)
    bank = ROOT / 'voice_bank' / args.character
    work = ROOT / 'work' / args.character
    errors = []
    if args.type != 'plot':
        check_battle(bank, work, args.type == 'plotbattle', errors)
    extra = check_plot(bank, work, args.character, args.lang, errors) if args.type != 'battle' else False
    errors.extend(validate_originals(args.type != 'plot', args.type != 'battle', extra))
    for error in errors[:40]:
        print(f'[异常] {error}')
    if len(errors) > 40:
        print('仅显示前 40 项，请先处理以上问题。')
    if errors:
        print(f'共 {len(errors)} 个问题，请修正后再打包。')
        return 1
    print('[通过] 素材及原版资源检查通过。WEM 容量和注入结果仍需打包验证。')
    return 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, ImportError) as exc:
        sys.exit(f'[异常] 检查中断，请核对依赖、文件及清单：{exc}')
