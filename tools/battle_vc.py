"""按战斗槽位批量转换授权素材。只输出试听候选，不写入角色音色库。"""
import argparse
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile

if __package__:
    from .battle_tasks import ROOT, add_selection, tasks
    from .check_assets import check_wav
    from .voice_adapter import validate_output
else:
    from battle_tasks import ROOT, add_selection, tasks
    from check_assets import check_wav
    from voice_adapter import validate_output


def select_sources(args):
    if not args.source.is_dir():
        raise ValueError('请用 --source 指定按事件归档的授权 WAV 根目录')
    rows = list(tasks(args))
    paths = {Path(row['event']) / f"{row['slot']:03d}.wav": row for row in rows}
    folder = args.source / args.event if args.event else args.source
    if args.slot is None:
        unknown = [p for p in folder.rglob('*.wav') if p.relative_to(args.source) not in paths]
        if unknown:
            raise ValueError(f'来源中有 {len(unknown)} 条无法匹配的 WAV，首条 {unknown[0]}')
    selected = []
    for rel, row in paths.items():
        source = args.source / rel
        if not source.is_file():
            continue
        if row['issue']:
            raise ValueError(row['issue'])
        if row['status'] == '缺失':
            validate_output(source)
            selected.append((rel, row))
    if not selected:
        raise ValueError('没有可转换的缺失槽位，请检查来源目录、编号和已归档文件')
    return selected


def convert(args, selected):
    if not args.adapter or args.adapter.suffix.lower() != '.py' or not args.adapter.is_file():
        raise ValueError('需要 --adapter 指向可信的 Python 文件')
    if args.ref_audio:
        validate_output(args.ref_audio)
    adapter = runpy.run_path(str(args.adapter.resolve())).get('convert')
    if not callable(adapter):
        raise ValueError('换声适配器需要提供 convert(jobs) 函数')
    scratch = ROOT / '.tmp'
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        stage = Path(tmp)
        jobs = []
        for rel, row in selected:
            src, dst = stage / 'input' / rel, stage / 'output' / rel
            src.parent.mkdir(parents=True, exist_ok=True)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(args.source / rel, src)
            jobs.append(dict(row, character=args.character, source=src, output=dst,
                             ref_audio=args.ref_audio.resolve() if args.ref_audio else None))
        adapter(jobs)
        # 整批校验完毕才发布。输入输出分开，允许模型使用自身采样率。
        for rel, _ in selected:
            raw, wav = stage / 'output' / rel, stage / 'ready' / rel
            try:
                validate_output(raw)
                wav.parent.mkdir(parents=True, exist_ok=True)
                subprocess.run([os.environ.get('PBZ_FFMPEG', 'ffmpeg'), '-nostdin', '-v', 'error', '-i', raw,
                                '-ar', '48000', '-ac', '1', '-c:a', 'pcm_s16le', wav], check=True)
                if error := check_wav(wav, strict=True):
                    raise ValueError(error)
            except Exception as exc:
                raise ValueError(f'{rel} 换声输出异常：{exc}') from exc
        root = ROOT / 'work' / args.character / 'battle_vc'
        root.mkdir(parents=True, exist_ok=True)
        batch = Path(tempfile.mkdtemp(prefix='batch_', dir=root))
        (stage / 'ready').rename(batch / 'battle')
        return batch / 'battle'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_selection(parser)
    parser.add_argument('--source', type=Path, required=True, help='下含 <事件名>/000.wav 的授权音频目录')
    parser.add_argument('--adapter', type=Path, help='提供 convert(jobs) 的本地脚本')
    parser.add_argument('--ref-audio', type=Path, help='目标音色参考 WAV，按换声工具需要提供')
    parser.add_argument('--dry-run', action='store_true', help='仅列出匹配结果，不执行适配器')
    args = parser.parse_args()
    selected = select_sources(args)
    print(f'待转换 {len(selected)} 个槽位')
    if args.dry_run:
        for rel, row in selected:
            print(rel, row['hash'])
        return
    print('请逐条试听后自行归档：', convert(args, selected))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf8')
    try:
        main()
    except Exception as exc:
        sys.exit(f'战斗换声失败：{exc}')
