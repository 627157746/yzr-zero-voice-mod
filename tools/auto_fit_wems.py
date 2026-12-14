# -*- coding: utf-8 -*-
"""
容量校验器：检查转码后的 wem 是否超出原版物理容量。

设计原则：**只检测，不修剪**。
超容量说明源音频的发声长度或响度需要调整，必须回到素材阶段处理，
不能靠截断音频蒙混过关——截断会静默丢内容，听感变差且用户无从察觉。

检测到超限时以非零码退出，构建流程随之中断。
"""
import os
import glob
import csv
import argparse
import sys
from pathlib import Path
if __package__:
    from . import build_guard as guard
else:
    import build_guard as guard

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)

parser = argparse.ArgumentParser()
parser.add_argument('--character', default='default', help="角色标识（对应 work/{character}/battle）")
parser.add_argument('--tolerance', type=int, default=0,
                    help="允许超出的字节数（默认 0，即严格判定）")
parser.add_argument('--wem-dir', type=Path, help='本轮临时转码目录')
args = parser.parse_args()
guard.check_character(args.character)

# 1. 读原版容量
offsets = {}
if not os.path.isdir('work/metadata/offsets'):
    print('错误: 缺少 work/metadata/offsets/，无法确定原版容量。')
    sys.exit(1)
for csv_path in glob.glob('work/metadata/offsets/*_offsets.csv'):
    with open(csv_path, 'r', encoding='utf-8') as f:
        for r in csv.DictReader(f):
            offsets[int(r['Hash'])] = int(r['Size'])

if not offsets:
    print('错误: 偏移表为空，无法确定原版容量。')
    sys.exit(1)

# 2. 找 wem 目录
try:
    files = guard.battle_files(args.wem_dir or ROOT / 'work' / args.character / 'battle/wem')
except (OSError, ValueError) as exc:
    sys.exit(f'战斗 WEM 检查失败：{exc}')

# 3. 逐条比对
rows = []
for h, p in files.items():
    if h not in offsets:
        sys.exit(f'偏移表缺少 Hash {h}')
    cap = offsets[h]
    size = os.path.getsize(p)
    rows.append((h, size, cap, size - cap))

oversize = [r for r in rows if r[3] > args.tolerance]

print(f'[{args.character}] 已转码 {len(rows)} 条，其中超容量 {len(oversize)} 条。')

if not oversize:
    print(f'✓ 全部 {len(rows)} 条音频均未超出原版容量。')
    sys.exit(0)

# 4. 超限：完整列出并失败退出
print('')
print(f'✗ 发现 {len(oversize)} 条音频超出原版容量：')
print('')
print('  %-12s %10s %10s %10s %8s' % ('Hash', '当前大小', '原版容量', '超出', '超出比'))
for h, size, cap, diff in sorted(oversize, key=lambda x: -x[3] / max(x[2], 1)):
    print('  %-12s %10d %10d %+10d %7.1f%%' % (h, size, cap, diff, diff / max(cap, 1) * 100))

print('')
print('处理方法（按优先级）：')
print('  1. 缩短该条音频的「发声长度」（不是总时长）——原版多为极短发声 + 长静音')
print('  2. 用 ffmpeg -filter:a atempo=1.2 做保音高加速')
print('  3. 降低该条的响度上限（boost_loudness.py --peak-db 调低）')
print('')
print('详见 docs/04-制作管线/常见问题与避坑.md 的容量章节。')
print('')
print('注意：本工具不会自动截断音频。截断会静默丢内容且听感变差。')
sys.exit(1)
