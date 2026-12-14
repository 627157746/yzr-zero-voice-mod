# -*- coding: utf-8 -*-
"""剧情容器构建：只读原始底包，分版本暂存，逐条回读验证。

默认只做输入检查。--stage 生成隔离的容器数据；--pack 需要已通过的音频验收报告。
不会修改 UEProject/Saved/Cooked，也不自动安装到游戏或覆盖旧发布包。
"""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
if __package__:
    from . import build_guard as guard
else:
    import build_guard as guard

try: sys.stdout.reconfigure(encoding='utf-8')
except Exception: pass

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL_MANIFEST = ROOT/'work/metadata/original_manifest.json'
# 过场对白轨（DxStem）切片表：837 条之外、过场动画里魂的台词所在的媒体。
CUTSCENE_SLICES = ROOT/'work/metadata/cutscene_slices.json'
# 补充台词表：837 条之外、魂的单句（事件自带音频）。
EXTRA_LINES = ROOT/'work/metadata/extra_plot_lines.json'
# 共享资源库（VO_CN / VO_CN_Seq）里媒体的 Prefetch 副本表：游戏先读这段开头副本，再从主流接着读。
# 只换主流不换副本，游戏拿到的是“原版开头 + 新数据”，整段解坏、整片无声。
SHARED_PREFETCH = ROOT/'work/metadata/shared_prefetch.json'
SHARED_LOCS = ('VO_CN', 'VO_CN_Seq')
_shared_prefetch = None


def shared_prefetch(loc, h):
    """返回共享库媒体的 Prefetch 副本记录；PrefetchSize=0 的媒体返回 None。表缺失直接报错，不静默跳过。"""
    global _shared_prefetch
    if loc not in SHARED_LOCS:
        return None
    if _shared_prefetch is None:
        if not SHARED_PREFETCH.exists():
            raise SystemExit(f'错误: 缺少 Prefetch 副本表 {SHARED_PREFETCH}')
        meta = json.loads(SHARED_PREFETCH.read_text(encoding='utf-8'))
        _shared_prefetch = {(x['loc'], x['hash']): x for x in meta['entries']}
        _shared_prefetch['_pf0'] = {(x[0], x[1]) for x in meta['no_prefetch']}
    rec = _shared_prefetch.get((loc, h))
    if rec is None and (loc, h) not in _shared_prefetch['_pf0']:
        raise ValueError(f'Media not in shared_prefetch.json: {loc}:{h}')
    return rec

# --with-battle 时一并写入的战斗容器：(容器相对路径, Hash→Offset/Size 表)。
# 与 tools/apply_inplace_patch_all.py 的 9 个容器一致：VO_CN 225 条（含 Snort 5 条）+ 8 个战斗事件 44 条。
BATTLE_DIR = 'ProjectPBZ/Content/Wwise/Events/VO/Int/Hun/Battle'
BATTLE_CONTAINERS = [
    ('ProjectPBZ/Content/Wwise/VO_CN.ubulk', 'vo_cn_offsets.csv'),
    (f'{BATTLE_DIR}/SFX_Combat_VO_Hun_Break.ubulk', 'break_offsets.csv'),
    (f'{BATTLE_DIR}/SFX_Combat_Vo_Hun_Charge_Release_Light.ubulk', 'crl_offsets.csv'),
    (f'{BATTLE_DIR}/SFX_Combat_Vo_Hun_Cough.ubulk', 'cough_offsets.csv'),
    (f'{BATTLE_DIR}/SFX_Combat_Vo_Hun_Charge_Long.ubulk', 'charge_long_offsets.csv'),
    (f'{BATTLE_DIR}/SFX_Combat_VO_Hun_Burp_Short.ubulk', 'burp_short_offsets.csv'),
    (f'{BATTLE_DIR}/SFX_Combat_Vo_Hun_Heavy_Release.ubulk', 'heavy_release_offsets.csv'),
    (f'{BATTLE_DIR}/SFX_Combat_VO_Hun_Burp.ubulk', 'burp_offsets.csv'),
    (f'{BATTLE_DIR}/SFX_Combat_VO_Hun_Stand.ubulk', 'stand_offsets.csv'),
]


def container_name(character, edition, with_battle=False):
    """纯剧情包 zzzz_PBZPlot_*；剧情+战斗合一包 zzzz_PBZPlotBattle_*。"""
    tag = 'JA' if edition == 'jp' else 'ZH'
    kind = 'PBZPlotBattle' if with_battle else 'PBZPlot'
    return f'zzzz_{kind}_{character.capitalize()}_{tag}_P'


def raw_container(rel):
    """原版底包：剧情容器用完整路径下划线名，战斗事件容器用短名。"""
    base = ROOT/'work/metadata/raw_ubulks'
    long_name = base/rel.replace('/', '_')
    return long_name if long_name.exists() else base/Path(rel).name


def load_battle_wems(character):
    return guard.verified_battle(character)


def read_offsets(csv_name):
    with open(ROOT/'work/metadata/offsets'/csv_name, encoding='utf-8') as f:
        return {int(r['Hash']): (int(r['Offset']), int(r['Size'])) for r in csv.DictReader(f)}

UE_ROOT = os.environ.get('PBZ_UE_ROOT', '')
UP = Path(os.environ.get('PBZ_UNREALPAK') or (os.path.join(UE_ROOT, 'Engine', 'Binaries', 'Win64', 'UnrealPak.exe') if UE_ROOT else ''))
GAME_PAKS = os.environ.get('PBZ_PAKS', '')


def require_env():
    """打包前校验外部依赖，缺什么直说。"""
    miss = []
    if not UP.is_file():
        miss.append('PBZ_UNREALPAK 或 PBZ_UE_ROOT（UnrealPak.exe 路径）')
    if not GAME_PAKS or not os.path.exists(GAME_PAKS):
        miss.append('PBZ_PAKS（游戏 Paks 目录）')
    if miss:
        print('错误: 缺少必需的环境变量或路径无效：')
        for m in miss:
            print('  - ' + m)
        print('')
        print('请先执行: . .\\env.ps1')
        sys.exit(1)

UPROJ = ROOT/'UEProject/ProjectPBZ/ProjectPBZ.uproject'
COOKED = ROOT/'UEProject/ProjectPBZ/Saved/Cooked/Windows'
META = ROOT/'UEProject/ProjectPBZ/Saved/Cooked/Windows/ProjectPBZ/Metadata'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def riff_check(data, label):
    if len(data)<12 or data[:4]!=b'RIFF' or data[8:12]!=b'WAVE':
        raise ValueError(f'Invalid RIFF/WAVE: {label}')
    size=struct.unpack_from('<I',data,4)[0]+8
    if size != len(data):
        raise ValueError(f'RIFF length mismatch: {label}: {size} != {len(data)}')


def environment():
    env = os.environ.copy()
    # 只补默认值，不覆盖 env.ps1 已设的项（否则换机器改 env.ps1 会失效）。
    env.setdefault('PBZ_PAKS', GAME_PAKS)
    env.setdefault('PBZ_USMAP', str(ROOT/'deps/ProjectPBZ-5.7.4-302256-full.usmap'))
    env.setdefault('PBZ_AES', str(ROOT/'deps/aes.txt'))
    return env


def load_inputs(edition, wem_dir):
    rows=json.loads(ORIGINAL_MANIFEST.read_text(encoding='utf-8'))
    if len(rows)!=837 or len({x['name'] for x in rows})!=837:
        raise ValueError('Expected exactly 837 unique event names')
    plan=defaultdict(list)
    errors=[]
    for x in rows:
        p=wem_dir/f'{x["hash"]}.wem'
        try:
            new=p.read_bytes()
            riff_check(new, str(p))
            if len(new)>x['size']:
                raise ValueError(f'WEM exceeds capacity: {len(new)} > {x["size"]}')
            if x['loc']=='event':
                rel=x['pkg'].replace('.uasset','.ubulk')
            elif x['loc'] in ('VO_CN','VO_CN_Seq'):
                rel=f'ProjectPBZ/Content/Wwise/{x["loc"]}.ubulk'
            else:
                raise ValueError(f'Unknown media location: {x["loc"]}')
            source = ROOT / 'work/metadata/raw_ubulks' / rel.replace('/', '_')
            if source.stat().st_size!=x['original_container_size']:
                raise ValueError(f'Original container size changed: {source}')
            with source.open('rb') as stream:
                stream.seek(x['offset']); original=stream.read(x['size'])
            riff_check(original,x['name'])
            if digest(original)!=x['original_wem_sha256']:
                raise ValueError('Original source hash changed')
            pf=x.get('prefetch',0)
            if pf and x['loc']=='event':
                start=x['offset']-pf
                if start<0:
                    raise ValueError('Prefetch starts before container')
                with source.open('rb') as stream:
                    stream.seek(start);prefix=stream.read(pf)
                if prefix!=original[:pf]:
                    raise ValueError('Prefetch does not match original stream prefix')
            if x['offset']<0 or x['offset']+x['size']>source.stat().st_size:
                raise ValueError('Original media offset outside container')
            plan[rel].append((x,p,new))
        except (OSError,ValueError) as exc:
            errors.append({'name':x['name'],'error':str(exc)})
    return rows,plan,errors


def load_cutscene(plan, cut_dir):
    """读取替换好的过场切片 wem（文件名 = 切片 Hash），校验后并入 plan。
    只接受 cutscene_slices.json 里登记过的切片；大小不得超过原切片。"""
    meta=json.loads(CUTSCENE_SLICES.read_text(encoding='utf-8'))
    by_hash={s['hash']:s for s in meta['slices']}
    errors=[];count=0
    files=sorted(cut_dir.glob('*.wem'))
    if not files:
        errors.append({'name':str(cut_dir),'error':'no .wem files in cutscene dir'})
    for p in files:
        try:
            h=int(p.stem)
            if h not in by_hash:
                raise ValueError(f'Not a known cutscene slice hash: {p.name}')
            s=by_hash[h]
            new=p.read_bytes()
            riff_check(new,str(p))
            if len(new)>s['size']:
                raise ValueError(f'WEM exceeds capacity: {len(new)} > {s["size"]}')
            rel=f'ProjectPBZ/Content/Wwise/{s["loc"]}.ubulk'
            source=ROOT/'work/metadata/raw_ubulks'/rel.replace('/','_')
            if source.stat().st_size!=meta['original_container_size'][s['loc']]:
                raise ValueError(f'Original container size changed: {source}')
            with source.open('rb') as stream:
                stream.seek(s['offset']);original=stream.read(s['size'])
            if digest(original)!=s['original_wem_sha256']:
                raise ValueError('Original source hash changed')
            x={'name':s['name'],'hash':h,'loc':s['loc'],'offset':s['offset'],'size':s['size'],'prefetch':0,'cutscene':True}
            plan[rel].append((x,p,new));count+=1
        except (OSError,ValueError) as exc:
            errors.append({'name':p.name,'error':str(exc)})
    return count,errors


def load_extra(plan, extra_dir):
    """读取补充台词 wem（文件名 = 媒体 Hash），校验方式与 837 条相同：
    只接受 extra_plot_lines.json 里登记过的条目；大小不超原版；原版容器与媒体指纹必须对得上；Prefetch 前缀一致。"""
    lines=json.loads(EXTRA_LINES.read_text(encoding='utf-8'))['lines']
    by_hash={x['hash']:x for x in lines}
    errors=[];count=0
    files=sorted(extra_dir.glob('*.wem'))
    if not files:
        errors.append({'name':str(extra_dir),'error':'no .wem files in extra dir'})
    for p in files:
        try:
            h=int(p.stem)
            if h not in by_hash:
                raise ValueError(f'Not a known extra line hash: {p.name}')
            x=dict(by_hash[h]);x['extra']=True
            new=p.read_bytes()
            riff_check(new,str(p))
            if len(new)>x['size']:
                raise ValueError(f'WEM exceeds capacity: {len(new)} > {x["size"]}')
            if x['loc']!='event':
                raise ValueError(f'Unsupported extra media location: {x["loc"]}')
            rel=x['pkg'].replace('.uasset','.ubulk')
            source=ROOT/'work/metadata/raw_ubulks'/rel.replace('/','_')
            if source.stat().st_size!=x['original_container_size']:
                raise ValueError(f'Original container size changed: {source}')
            if x['offset']<0 or x['offset']+x['size']>x['original_container_size']:
                raise ValueError('Original media offset outside container')
            with source.open('rb') as stream:
                stream.seek(x['offset']);original=stream.read(x['size'])
            riff_check(original,x['name'])
            if digest(original)!=x['original_wem_sha256']:
                raise ValueError('Original source hash changed')
            pf=x.get('prefetch',0)
            if pf:
                if x['offset']-pf<0:
                    raise ValueError('Prefetch starts before container')
                with source.open('rb') as stream:
                    stream.seek(x['offset']-pf);prefix=stream.read(pf)
                if prefix!=original[:pf]:
                    raise ValueError('Prefetch does not match original stream prefix')
            plan[rel].append((x,p,new));count+=1
        except (OSError,ValueError) as exc:
            errors.append({'name':p.name,'error':str(exc)})
    return count,errors


def stage(plan, cooked, character='default', with_battle=False):
    """with_battle=False：纯剧情，VO_CN 里只换 59 条剧情媒体，战斗媒体保持原版。
    with_battle=True：剧情+战斗合一，额外写入全部战斗媒体（VO_CN + 8 个战斗事件容器）。"""
    coverage=[]
    battle_wems=load_battle_wems(character) if with_battle else {}
    battle_tables=dict(BATTLE_CONTAINERS) if with_battle else {}
    battle_done=set()
    for rel in sorted(set(plan)|set(battle_tables)):
        items=plan.get(rel,[])
        source=raw_container(rel)
        data=bytearray(source.read_bytes())
        original_size=len(data)
        ranges=[]
        battle_items=[]
        if rel in battle_tables:
            offsets=read_offsets(battle_tables[rel])
            for h,p in sorted(battle_wems.items()):
                if h not in offsets:
                    continue
                off,cap=offsets[h]
                new=p.read_bytes()
                riff_check(new,str(p))
                if len(new)>cap:
                    raise ValueError(f'Battle WEM exceeds capacity: {p.name}: {len(new)} > {cap}')
                if off<0 or off+cap>original_size:
                    raise ValueError(f'Battle media offset outside container: {p.name} in {rel}')
                if any(off<b and a<off+cap for a,b in ranges):
                    raise ValueError(f'Overlapping battle media in {rel}: {p.name}')
                data[off:off+cap]=new+bytes(cap-len(new))
                ranges.append((off,off+cap))
                battle_items.append((h,off,cap,new))
                battle_done.add(h)
        for x,p,new in items:
            off,capacity=x['offset'],x['size']
            if any(off<b and a<off+capacity for a,b in ranges):
                raise ValueError(f'Overlapping media replacements in {rel}')
            ranges.append((off,off+capacity))
            data[off:off+capacity]=new+bytes(capacity-len(new))
            pf=x.get('prefetch',0)
            if pf and x['loc']=='event':
                data[off-pf:off]=new[:pf].ljust(pf,b'\0')
            sp=shared_prefetch(x['loc'],x['hash'])
            if sp:
                a,n=sp['prefetch_offset'],sp['prefetch']
                if any(a<b and c<a+n for c,b in ranges):
                    raise ValueError(f'Prefetch copy overlaps another replacement in {rel}: {x["name"]}')
                if digest(bytes(data[a:a+n]))!=sp['prefetch_sha256']:
                    raise ValueError(f'Original prefetch copy changed: {x["name"]}')
                ranges.append((a,a+n))
                data[a:a+n]=new[:n].ljust(n,b'\0')
        if len(data)!=original_size:
            raise ValueError(f'Container length changed: {rel}')
        dest=cooked/rel
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes(data)
        # 从落盘数据回读每个媒体和 Prefetch，禁止计数代替验证。
        with dest.open('rb') as stream:
            for x,p,new in items:
                stream.seek(x['offset'])
                actual=stream.read(x['size'])
                if actual!=new+bytes(x['size']-len(new)):
                    raise ValueError(f'Post-write stream mismatch: {x["name"]}')
                pf=x.get('prefetch',0)
                if pf and x['loc']=='event':
                    stream.seek(x['offset']-pf)
                    if stream.read(pf)!=new[:pf].ljust(pf,b'\0'):
                        raise ValueError(f'Post-write prefetch mismatch: {x["name"]}')
                sp=shared_prefetch(x['loc'],x['hash'])
                if sp:
                    stream.seek(sp['prefetch_offset'])
                    if stream.read(sp['prefetch'])!=new[:sp['prefetch']].ljust(sp['prefetch'],b'\0'):
                        raise ValueError(f'Post-write shared prefetch mismatch: {x["name"]}')
                coverage.append({'name':x['name'],'container':rel,'offset':x['offset'],
                                 'capacity':x['size'],'wem_size':len(new),'wem_sha256':digest(new),
                                 'cutscene':bool(x.get('cutscene')),'extra':bool(x.get('extra'))})
            for h,off,cap,new in battle_items:
                stream.seek(off)
                if stream.read(cap)!=new+bytes(cap-len(new)):
                    raise ValueError(f'Post-write battle stream mismatch: {h}')
                coverage.append({'name':f'battle:{h}','container':rel,'offset':off,'capacity':cap,
                                 'wem_size':len(new),'wem_sha256':digest(new),'battle':True})
    missing=sorted(set(battle_wems)-battle_done)
    if missing:
        raise ValueError(f'{len(missing)} battle wems have no slot in the battle containers: {missing[:5]}')
    plot=[c for c in coverage if not c.get('cutscene') and not c.get('battle') and not c.get('extra')]
    if len(plot)!=837:
        raise ValueError(f'Incomplete staged coverage: {len(plot)}')
    return coverage


def pack(edition,plan,cooked,work,validation,character='default',with_battle=False):
    checks=json.loads(validation.read_text(encoding='utf-8'))
    if checks.get('edition')!=edition or checks.get('verified_events')!=837 or checks.get('blockers')!=[]:
        raise ValueError('Audio validation must verify all 837 events with zero blockers')
    # 验收结果必须绑定每个音频/WEM，不能复用另一个版本或旧快照。
    for items in plan.values():
        for x,p,new in items:
            if x.get('cutscene') or x.get('extra'):
                continue  # 过场切片与补充台词不在 837 条验收报告里；已在 load_cutscene/load_extra/stage 中校验并回读
            if checks.get('wem_sha256',{}).get(str(x['hash']))!=digest(new):
                raise ValueError(f'Audio validation missing/current hash mismatch: {x["name"]}')
    env=environment()
    base=META/'packagestore_pure_bulk10.manifest'
    base_bytes=base.read_bytes()
    records=[]
    rels=set(plan)|({rel for rel,_ in BATTLE_CONTAINERS} if with_battle else set())
    for rel in sorted(rels):
        pkg=rel.removesuffix('.ubulk').replace('ProjectPBZ/Content','/Game',1)
        records.append((pkg,rel,cooked/rel))
    pairs=work/'pairs.txt'
    # manifestgen 继承底表；已存在的 VO_CN 不能重复追加。
    appended=[(pkg,rel) for pkg,rel,_ in records if pkg.encode()+b'\x84' not in base_bytes and pkg.encode() not in base_bytes]
    pairs.write_text(''.join(f'{pkg}\t{rel}\n' for pkg,rel in appended),encoding='utf-8')
    output_manifest=work/'packagestore.manifest'
    manifestgen_exe = ROOT/'tools/manifestgen/bin/Release/net10.0/manifestgen.exe'
    if not manifestgen_exe.is_file():
        raise FileNotFoundError('请先按教程编译 tools/manifestgen 的 Release 版本')
    subprocess.run([str(manifestgen_exe),str(base),str(output_manifest),str(pairs)],env=env,check=True)
    ids={}
    for start in range(0,len(records),50):
        result=subprocess.run([str(ROOT/'tools/PbzExtract/bin/Release/net10.0/PbzExtract.exe'),'pkgid']+
                              [r[0] for r in records[start:start+50]],capture_output=True,text=True,encoding='utf-8',env=env,check=True)
        for line in result.stdout.splitlines():
            if ' -> ' in line:
                pkg,value=line.split(' -> ',1);ids[pkg.strip()]=value.strip()
    if len(ids)!=len(records):
        raise ValueError('Package ID calculation incomplete')
    binary=bytearray(output_manifest.read_bytes())
    plan_pkgs={rel.removesuffix('.ubulk').replace('ProjectPBZ/Content','/Game',1) for rel in plan}
    for pkg,_,_ in records:
        if pkg not in plan_pkgs:
            # 只为战斗写入的 9 个事件容器：底表里已有正确的 bulk ID（战斗包就是原样使用底表），不改。
            # 也不能用 find 去定位：Burp 是 Burp_Short 的前缀，Break/Cough 等在底表里各有两条记录。
            continue
        pos=binary.find(pkg.encode())
        marker=binary.find(b'\x94\x02id',pos)
        if pos<0 or marker<0 or marker>pos+400:
            raise ValueError(f'Cannot locate package bulk ID: {pkg}')
        binary[marker+4:marker+16]=bytes.fromhex(ids[pkg])+bytes.fromhex('00000002')
    output_manifest.write_bytes(binary)
    response=work/'response.txt'
    response.write_text(''.join(f'"{full.as_posix()}" "../../../{rel}"\n' for _,rel,full in records),encoding='utf-8')
    name=container_name(character,edition,with_battle)
    output=work/'artifacts'
    output.mkdir(exist_ok=True)
    commands=work/'commands.txt'
    commands.write_text(f'-Output="{(output/(name+".utoc")).as_posix()}" -ContainerName={name} -ResponseFile="{response.as_posix()}"',encoding='utf-8')
    result=subprocess.run([str(UP),str(UPROJ),f'-CreateGlobalContainer={work/"global.utoc"}',
                           f'-CookedDirectory={cooked}',f'-Commands={commands}',f'-PackageStoreManifest={output_manifest}',
                           f'-ScriptObjects={META/"scriptobjects.bin"}','-TargetPlatform=Windows','-unattended'],
                          capture_output=True,text=True,encoding='utf-8',errors='replace',env=env)
    (work/'unrealpak.log').write_text(result.stdout+'\n'+result.stderr,encoding='utf-8')
    result.check_returncode()
    kind='837 events + battle' if with_battle else '837 events'
    marker=work/'marker.txt';marker.write_text(f'{character.capitalize()} {edition.upper()} {kind}',encoding='utf-8')
    marker_response=work/'marker_response.txt'
    marker_response.write_text(f'"{marker.as_posix()}" "../../../ProjectPBZ/Content/{character.lower()}_{edition}.txt"\n',encoding='utf-8')
    pak_file = output / (name + '.pak')
    if pak_file.exists():
        pak_file.unlink()
    subprocess.run([str(UP),str(pak_file),f'-Create={marker_response}'],env=env,check=True)
    for extension in ('.pak','.utoc','.ucas'):
        target=output/(name+extension)
        if not target.exists() or target.stat().st_size==0:
            raise ValueError(f'UnrealPak did not produce {target}')
    print(f'Container artifacts prepared at {output}; game mounting/playback remains unverified.',flush=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('edition',choices=['jp','cn'])
    parser.add_argument('--character',default='default',help="音色角色标识")
    parser.add_argument('--wem-dir',type=Path)
    parser.add_argument('--stage',action='store_true')
    parser.add_argument('--pack',action='store_true')
    parser.add_argument('--validation-report',type=Path)
    parser.add_argument('--cutscene-wem-dir',type=Path,
                        help='可选：替换好的过场对白轨切片 wem 目录（文件名=切片 Hash），一并写入容器')
    parser.add_argument('--extra-wem-dir',type=Path,
                        help='可选：837 条之外的补充台词 wem 目录（文件名=媒体 Hash，见 extra_plot_lines.json），一并写入容器')
    parser.add_argument('--with-battle',action='store_true',
                        help='剧情+战斗合一包：额外写入 work/<角色>/battle/wem 的全部战斗语音（默认纯剧情）')
    parser.add_argument('--work-dir', type=Path, help='本轮独立暂存目录，必须是 .tmp 下的新目录')
    args=parser.parse_args()
    guard.check_character(args.character)
    require_env()
    if args.pack and not args.validation_report:
        parser.error('--pack requires --validation-report')
    wem=args.wem_dir or ROOT/f'work/{args.character}/plot/{args.edition}/wem'
    rows,plan,errors=load_inputs(args.edition,wem)
    cut_count=0
    if args.cutscene_wem_dir:
        cut_count,cut_errors=load_cutscene(plan,args.cutscene_wem_dir)
        errors+=cut_errors
    extra_count=0
    if args.extra_wem_dir:
        extra_count,extra_errors=load_extra(plan,args.extra_wem_dir)
        errors+=extra_errors
    suffix='_battle' if args.with_battle else ''
    work=ROOT/f'.tmp/{args.character.lower()}_build/{args.edition}{suffix}'
    if args.work_dir:
        work = args.work_dir.resolve()
        if not work.is_relative_to(ROOT / '.tmp'):
            parser.error('暂存目录必须位于项目 .tmp 内')
    work.mkdir(parents=True,exist_ok=args.work_dir is None)
    result={'edition':args.edition,'character':args.character,'with_battle':args.with_battle,
            'events':len(rows),'containers':len(plan),
            'locations':dict(Counter(x['loc'] for x in rows)),'cutscene_slices':cut_count,'extra_lines':extra_count,'errors':errors}
    (work/'input_check.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False),flush=True)
    if errors:
        raise SystemExit(1)
    if args.stage or args.pack:
        cooked=work/'Cooked'
        if cooked.exists():
            shutil.rmtree(cooked)  # 纯剧情与合一包共用逻辑，旧暂存不能残留到本次
        coverage=stage(plan,cooked,character=args.character,with_battle=args.with_battle)
        (work/'coverage.json').write_text(json.dumps(coverage,ensure_ascii=False,indent=2),encoding='utf-8')
        n_battle=sum(1 for c in coverage if c.get('battle'))
        print(f'All {len(coverage)} staged stream/prefetch replacements verified '
              f'({cut_count} cutscene slices, {extra_count} extra lines, {n_battle} battle medias); originals unchanged.',flush=True)
        if args.pack:
            pack(args.edition,plan,cooked,work,args.validation_report,character=args.character,
                 with_battle=args.with_battle)


if __name__=='__main__':
    main()
