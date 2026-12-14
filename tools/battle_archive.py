"""按 tasks.csv 中用户选定的 candidate 归档战斗语音。默认只读，--write 仅补缺。"""
import argparse
import csv
import hashlib
import math
import os
from pathlib import Path
import re
import sys
import tempfile

if __name__ == '__main__':
    sys.dont_write_bytecode = True

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

if __package__:
    from .battle_timing import active_samples
    from .battle_tasks import ROOT, tasks
    from .check_assets import check_wav, valid_riff
else:
    from battle_timing import active_samples
    from battle_tasks import ROOT, tasks
    from check_assets import check_wav, valid_riff

RATE = 48000


def normalize(path):
    """只转换采样率、声道及位深，保留原节奏和全部静音。"""
    if path.suffix.lower() != '.wav' or not valid_riff(path, streaming=True):
        raise ValueError(f'需要有效 WAV：{path}')
    samples, rate = sf.read(path, always_2d=True)
    if not len(samples) or not np.isfinite(samples).all() or samples.shape[1] not in (1, 2):
        raise ValueError(f'需要非空、采样值正常的单声道或立体声 WAV：{path}')
    mono = samples.mean(axis=1)
    if rate != RATE:
        divisor = math.gcd(rate, RATE)
        mono = resample_poly(mono, RATE // divisor, rate // divisor)
    # 避免重采样造成的过载，不对低电平候选加增益。按归档后的 PCM 估计发声时间。
    peak = max(1.0, np.max(np.abs(mono)))
    pcm = np.rint(mono * (32768 / peak)).clip(-32768, 32767).astype('int16')
    data = pcm.astype('float64')
    active = active_samples(data, RATE)
    if not active:
        raise ValueError(f'转为单声道后没有有效发声，请检查静音或声道相消：{path}')
    return pcm, active / RATE


def verify_source(path, character, row):
    """本项目导出的候选携带角色、事件及部分槽位信息，发现错行即拒绝。"""
    if not path.is_relative_to(ROOT / 'work'):
        return
    parts = path.relative_to(ROOT / 'work').parts
    if len(parts) < 2 or parts[1].lower() not in ('battle_vc', 'battle_tts'):
        return
    if parts[0].casefold() != character.casefold() or path.parent.name.casefold() != row['event'].casefold():
        raise ValueError('候选角色或事件与任务行不符')
    if parts[1].lower() == 'battle_vc':
        if path.name.lower() != f"{row['slot']:03d}.wav":
            raise ValueError('换声候选编号与槽位不符')
    else:
        for name in (path.parent.parent.name, path.stem):
            match = re.match(r'^(?:zh|ja)_(\d{3})_(\d+)(?:_|$)', name)
            if match and (int(match[1]), match[2]) != (row['slot'], row['hash']):
                raise ValueError('TTS 候选编号或 Hash 与槽位不符')


def selected(args):
    current = {(r['event'], r['slot']): r for r in tasks(args)}
    seen = set()
    with args.tasks.open(encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f, strict=True)
        fields = reader.fieldnames or []
        required = {'candidate', 'event', 'slot', 'hash', 'target', 'active_sec', 'total_sec', 'capacity_bytes'}
        if len(set(fields)) != len(fields) or not required.issubset(fields):
            raise ValueError('需要 battle_tasks.py 导出的无重复列任务表，请确认有 candidate 列')
        for record in reader:
            if None in record or None in record.values():
                raise ValueError(f'第 {reader.line_num} 行列数不符，请核对 CSV')
            candidate = record['candidate'].strip()
            if not candidate:
                continue
            try:
                key = record['event'], int(record['slot'])
                if key not in current or key in seen:
                    raise ValueError('槽位不存在或重复选择')
                seen.add(key)
                row = current[key]
                if (record['hash'] != row['hash'] or record['target'] != row['target']
                        or int(record['capacity_bytes']) != row['capacity_bytes']
                        or any(float(record[k]) != row[k] for k in ('active_sec', 'total_sec'))):
                    raise ValueError('任务与当前槽位映射、目标路径、时长或容量不符，请重新导出')
                target = ROOT / row['target']
                if row['status'] != '缺失' or target.resolve() != target or target.exists() or target.is_symlink():
                    raise ValueError(f'仅允许补缺，目标已存在、顺序不明或路径重定向：{target}')
                path = (ROOT / candidate).resolve(strict=True)
                verify_source(path, args.character, row)
                pcm, active = normalize(path)
            except (ValueError, OSError, RuntimeError) as exc:
                raise ValueError(f'第 {reader.line_num} 行：{exc}') from exc
            delta = active - row['active_sec']
            print(f"{row['event']} #{row['slot']:03d} Hash {row['hash']}  {path} -> {row['target']}\n"
                  f"  发声 {active:.5f}s / 原版 {row['active_sec']:.5f}s（差 {delta:+.5f}s），"
                  f"总长 {len(pcm) / RATE:.5f}s / 原版 {row['total_sec']:.5f}s，容量 {row['capacity_bytes']} B")
            if delta > 0 or len(pcm) / RATE > row['total_sec'] + 0.5 / RATE:
                print('  [注意] 发声或总长超过原版，请先试听核实，转码后另验容量')
            if len(pcm) / RATE > row['max_duration_sec'] + .001:
                print(f"  [注意] 超过事件参考时长 {row['max_duration_sec']}s，请复听：{row['shared_events'] or row['event']}")
            yield target, pcm
    if not seen:
        raise ValueError('未选择任何候选，请在 candidate 列填写试听通过的 WAV 路径')


def publish(ready):
    """在同一文件系统上独占创建目标，错误时只回收本批创建且未被改写的文件。"""
    created, folders = [], []
    try:
        for src, dst in ready:
            if dst.resolve() != dst:
                raise ValueError(f'目标路径发生重定向：{dst}')
            for parent in reversed(dst.parents):
                if not parent.exists():
                    parent.mkdir()
                    folders.append(parent)
            digest = hashlib.sha256(src.read_bytes()).digest()
            os.link(src, dst)
            created.append((src, dst, digest))
    except BaseException:
        for src, dst, digest in reversed(created):
            try:
                if (dst.resolve() == dst and dst.samefile(src)
                        and hashlib.sha256(dst.read_bytes()).digest() == digest):
                    dst.unlink()
                else:
                    print(f'目标已变化，未回滚，请核对：{dst}', file=sys.stderr)
            except OSError as exc:
                print(f'回滚失败，请核对：{exc}', file=sys.stderr)
        for folder in reversed(folders):
            try:
                folder.rmdir()
            except OSError:
                pass  # 已有其他文件或已被移走，保留现状。
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--character', required=True)
    parser.add_argument('--tasks', type=Path, required=True, help='填写 candidate 列后的 tasks.csv')
    parser.add_argument('--write', action='store_true', help='全部检查通过后才写入缺失槽位')
    parser.set_defaults(event=None, slot=None)
    args = parser.parse_args()
    if not args.write:
        count = sum(1 for _ in selected(args))
        print(f'预览 {count} 条，未写入。确认后加 --write')
        return
    scratch = ROOT / '.tmp'
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as temp:
        ready = []
        for target, pcm in selected(args):
            staged = Path(temp) / f'{len(ready)}.wav'
            sf.write(staged, pcm, RATE, subtype='PCM_16')
            if error := check_wav(staged, strict=True):
                raise ValueError(error)
            ready.append((staged, target))
        publish(ready)
        print(f'已归档 {len(ready)} 条，请重新导出任务检查缺口')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf8')
    try:
        main()
    except (OSError, RuntimeError, ValueError, KeyError, csv.Error) as exc:
        sys.exit(f'战斗归档失败：{exc}')
