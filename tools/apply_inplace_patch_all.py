# -*- coding: utf-8 -*-
# 全量 42 个战斗事件就地补丁注入器
import os, sys, json, csv, argparse
from pathlib import Path
if __package__:
    from . import build_guard as guard
else:
    import build_guard as guard


try: sys.stdout.reconfigure(encoding='utf-8')
except Exception: pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

parser = argparse.ArgumentParser()
parser.add_argument('--character', default='default', help="角色标识（对应 work/{character}/battle）")
parser.add_argument('--build-dir', type=Path, help='本轮临时战斗目录')
args = parser.parse_args()
guard.check_character(args.character)
work = args.build_dir.resolve() if args.build_dir else Path(ROOT) / 'work' / args.character / 'battle'
if args.build_dir and not work.is_relative_to(Path(ROOT) / '.tmp'):
    parser.error('临时目录必须位于项目 .tmp 内')
hash_to_wem = guard.battle_files(work / 'wem') if args.build_dir else guard.verified_battle(args.character)

print(f"[{args.character}] 加载 {len(hash_to_wem)} 条唯一 Hash (目录: {work / 'wem'})")

COOKED_ROOT = os.path.join(ROOT, 'UEProject', 'ProjectPBZ', 'Saved', 'Cooked', 'Windows', 'ProjectPBZ', 'Content')

if args.build_dir:
    COOKED_ROOT = work / 'Cooked/ProjectPBZ/Content'

# 9 个目标 ubulk 配置: (原始 ubulk 来源, offset 表, 目标 ubulk 路径)
UBULK_TASKS = [
    # 核心大库 (承载绝大部分事件，包括轻攻击、出招、闭气68条、处决、受创、身法等)
    (
        'work/metadata/raw_ubulks/VO_CN.ubulk',
        'work/metadata/offsets/vo_cn_offsets.csv',
        os.path.join(COOKED_ROOT, 'Wwise', 'VO_CN.ubulk'),
        'ProjectPBZ/Content/Wwise/VO_CN.ubulk',
        '/Game/Wwise/VO_CN'
    ),
    # 8 个独立事件 ubulk（Snort 的 5 条在 2026-11-28 更新后并入 VO_CN，不再有独立容器）
    (
        'work/metadata/raw_ubulks/SFX_Combat_VO_Hun_Break.ubulk',
        'work/metadata/offsets/break_offsets.csv',
        os.path.join(COOKED_ROOT, 'Wwise', 'Events', 'VO', 'Int', 'Hun', 'Battle', 'SFX_Combat_VO_Hun_Break.ubulk'),
        'ProjectPBZ/Content/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_VO_Hun_Break.ubulk',
        '/Game/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_VO_Hun_Break'
    ),
    (
        'work/metadata/raw_ubulks/SFX_Combat_Vo_Hun_Charge_Release_Light.ubulk',
        'work/metadata/offsets/crl_offsets.csv',
        os.path.join(COOKED_ROOT, 'Wwise', 'Events', 'VO', 'Int', 'Hun', 'Battle', 'SFX_Combat_Vo_Hun_Charge_Release_Light.ubulk'),
        'ProjectPBZ/Content/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_Vo_Hun_Charge_Release_Light.ubulk',
        '/Game/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_Vo_Hun_Charge_Release_Light'
    ),
    (
        'work/metadata/raw_ubulks/SFX_Combat_Vo_Hun_Cough.ubulk',
        'work/metadata/offsets/cough_offsets.csv',
        os.path.join(COOKED_ROOT, 'Wwise', 'Events', 'VO', 'Int', 'Hun', 'Battle', 'SFX_Combat_Vo_Hun_Cough.ubulk'),
        'ProjectPBZ/Content/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_Vo_Hun_Cough.ubulk',
        '/Game/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_Vo_Hun_Cough'
    ),
    (
        'work/metadata/raw_ubulks/SFX_Combat_Vo_Hun_Charge_Long.ubulk',
        'work/metadata/offsets/charge_long_offsets.csv',
        os.path.join(COOKED_ROOT, 'Wwise', 'Events', 'VO', 'Int', 'Hun', 'Battle', 'SFX_Combat_Vo_Hun_Charge_Long.ubulk'),
        'ProjectPBZ/Content/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_Vo_Hun_Charge_Long.ubulk',
        '/Game/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_Vo_Hun_Charge_Long'
    ),
    (
        'work/metadata/raw_ubulks/SFX_Combat_VO_Hun_Burp_Short.ubulk',
        'work/metadata/offsets/burp_short_offsets.csv',
        os.path.join(COOKED_ROOT, 'Wwise', 'Events', 'VO', 'Int', 'Hun', 'Battle', 'SFX_Combat_VO_Hun_Burp_Short.ubulk'),
        'ProjectPBZ/Content/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_VO_Hun_Burp_Short.ubulk',
        '/Game/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_VO_Hun_Burp_Short'
    ),
    (
        'work/metadata/raw_ubulks/SFX_Combat_Vo_Hun_Heavy_Release.ubulk',
        'work/metadata/offsets/heavy_release_offsets.csv',
        os.path.join(COOKED_ROOT, 'Wwise', 'Events', 'VO', 'Int', 'Hun', 'Battle', 'SFX_Combat_Vo_Hun_Heavy_Release.ubulk'),
        'ProjectPBZ/Content/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_Vo_Hun_Heavy_Release.ubulk',
        '/Game/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_Vo_Hun_Heavy_Release'
    ),
    (
        'work/metadata/raw_ubulks/SFX_Combat_VO_Hun_Burp.ubulk',
        'work/metadata/offsets/burp_offsets.csv',
        os.path.join(COOKED_ROOT, 'Wwise', 'Events', 'VO', 'Int', 'Hun', 'Battle', 'SFX_Combat_VO_Hun_Burp.ubulk'),
        'ProjectPBZ/Content/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_VO_Hun_Burp.ubulk',
        '/Game/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_VO_Hun_Burp'
    ),
    (
        'work/metadata/raw_ubulks/SFX_Combat_VO_Hun_Stand.ubulk',
        'work/metadata/offsets/stand_offsets.csv',
        os.path.join(COOKED_ROOT, 'Wwise', 'Events', 'VO', 'Int', 'Hun', 'Battle', 'SFX_Combat_VO_Hun_Stand.ubulk'),
        'ProjectPBZ/Content/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_VO_Hun_Stand.ubulk',
        '/Game/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_VO_Hun_Stand'
    ),
]

total_injected = 0
injected = set()
injected_tasks_manifest = []

for raw_ubulk, csv_file, out_ubulk, rel_path, pkg_name in UBULK_TASKS:
    os.makedirs(os.path.dirname(out_ubulk), exist_ok=True)
    
    # 读 offset
    offsets = {}
    with open(csv_file, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for r in reader:
            offsets[int(r['Hash'])] = (int(r['Offset']), int(r['Size']))
            
    # 读原始数据
    ubulk_data = bytearray(open(raw_ubulk, 'rb').read())
    orig_len = len(ubulk_data)
    
    cnt = 0
    for h, wem_path in hash_to_wem.items():
        if h not in offsets:
            continue
        off, orig_sz = offsets[h]
        new_wem = open(wem_path, 'rb').read()
        new_sz = len(new_wem)
        if h in injected or off < 0 or orig_sz < new_sz or off + orig_sz > orig_len:
            sys.exit(f'Hash {h} 重复、越界或超限: {new_sz} / {orig_sz}')
        injected.add(h)
        
        # 覆写 + 补 0
        payload = new_wem + b'\x00' * (orig_sz - new_sz)
        ubulk_data[off : off + orig_sz] = payload
        cnt += 1
        total_injected += 1
        
    if len(ubulk_data) != orig_len:
        sys.exit(f'长度变动: {len(ubulk_data)} vs {orig_len}')
    open(out_ubulk, 'wb').write(ubulk_data)
    print(f"[{os.path.basename(out_ubulk)}] 成功注入 {cnt} 条媒体 (容量: {orig_len/1024/1024:.2f} MB)")
    injected_tasks_manifest.append((pkg_name, rel_path, str(out_ubulk)))

if injected != hash_to_wem.keys():
    sys.exit(f'未注入全部槽位，缺少 {sorted(hash_to_wem.keys()-injected)[:5]}')
print(f"\n=======================================================")
print(f"恭喜！全部 9 个 ubulk 容器注入完成，全量注入 {total_injected} 条媒体！")
print(f"=======================================================")

# 保存用于生成 manifest 和打包的配置
out_tasks_file = work / 'all_ubulk_manifest_list.json'
os.makedirs(os.path.dirname(out_tasks_file), exist_ok=True)
with open(out_tasks_file, 'w', encoding='utf-8') as f:
    json.dump(injected_tasks_manifest, f, ensure_ascii=False, indent=2)
