# -*- coding: utf-8 -*-
"""
影之刃零 · voice_bank 标准化音色库一键编译工具
支持根据指定的角色音色名称与类型（battle / plot）自动转码并打包出 Mod
"""
import argparse, json, os, sys, subprocess, shutil, hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.sax.saxutils import escape
if __package__:
    from . import build_guard as guard
else:
    import build_guard as guard

try: sys.stdout.reconfigure(encoding='utf-8')
except: pass

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)

# 子进程统一 UTF-8 输出，否则 Windows 默认 GBK 解码会报 UnicodeDecodeError 或吞掉输出
# PYTHONUNBUFFERED：否则子进程输出会被父进程缓冲吞掉，看不到容量校准结果
CHILD_ENV = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1')

# 读取环境配置（由 env.ps1 导出；缺失时 require_env() 直接报错，不回退本机路径）
UE_ROOT = os.environ.get('PBZ_UE_ROOT', '')
UP = os.environ.get('PBZ_UNREALPAK') or (os.path.join(UE_ROOT, r"Engine\Binaries\Win64\UnrealPak.exe") if UE_ROOT else '')
WCONSOLE = os.environ.get('WWISE_CONSOLE', '')
GAME_PAKS = os.environ.get('PBZ_PAKS', '')


def require_env():
    """打包前校验外部依赖，缺什么直说，不猜本机路径。"""
    miss = []
    if not WCONSOLE or not os.path.exists(WCONSOLE):
        miss.append('WWISE_CONSOLE（WwiseConsole.exe 路径）')
    if not UP or not os.path.exists(UP):
        miss.append('PBZ_UNREALPAK 或 PBZ_UE_ROOT（UnrealPak.exe 路径）')
    if not GAME_PAKS or not os.path.exists(GAME_PAKS):
        miss.append('PBZ_PAKS（游戏 Paks 目录）')
    if miss:
        print('错误: 缺少必需的环境变量或路径无效：')
        for m in miss:
            print('  - ' + m)
        print('')
        print('请先执行: . .\\env.ps1')
        print('（env.ps1 由 env.example.ps1 复制，需填写本机路径）')
        sys.exit(1)

UPROJ = os.path.abspath("UEProject/ProjectPBZ/ProjectPBZ.uproject")
COOKED = os.path.abspath("UEProject/ProjectPBZ/Saved/Cooked/Windows")
META = os.path.abspath("UEProject/ProjectPBZ/Saved/Cooked/Windows/ProjectPBZ/Metadata")
WPROJ = os.path.abspath('WwiseProject/PBZVoice/PBZVoice.wproj')
MANIFEST_PATH = ROOT / 'work/metadata/master_manifest_837.json'

# 环境变量：优先使用 env.ps1 已设置的，缺失时才用仓库内相对路径兜底。
# 注意：不得覆盖用户配置，否则 env.ps1 形同虚设。
os.environ.setdefault('PBZ_PAKS', GAME_PAKS)
os.environ.setdefault('PBZ_USMAP', os.path.abspath(r'deps\ProjectPBZ-5.7.4-302256-full.usmap'))
os.environ.setdefault('PBZ_AES', os.path.abspath(r'deps\aes.txt'))

def build_plot(character, lang, scratch, with_battle=False):
    char_dir = ROOT / 'voice_bank' / character / 'plot' / lang
    if not char_dir.exists():
        print(f"错误: 找不到角色音色目录: {char_dir}")
        sys.exit(1)
        
    wav_files = list(char_dir.glob('*.wav'))
    print(f"=== [1/4] 载入角色 [{character}] 剧情音频库 ({lang.upper()}) ===")
    print(f"音频文件数量: {len(wav_files)} / 837 条")
    # 1. 生成 Wwise 外部源转码清单
    manifest = json.loads(MANIFEST_PATH.read_text(encoding='utf-8'))
    ws_path = scratch / 'plot.wsources'
    wem_dir = scratch / 'wem'
    wem_dir.mkdir(parents=True, exist_ok=True)
    
    low_conv_names = {
        'Vo_Plot_DDSD_Seq_LiuYi_Hun', 'Vo_Plot_End_Seq152_Hun_p2', 'Vo_Plot_HFZ_Seq100_Hun',
        'Vo_Plot_Prologue_04_GuanDao_Hun_17_1', 'Vo_Plot_XiMeng_Seq123_1_1_Hun', 'Vo_Plot_XSSL_Seq111_Hun'
    }
    
    missing_audios = []
    lines = ['<?xml version="1.0" encoding="utf-8"?>', '<ExternalSourcesList SchemaVersion="1">']
    for x in manifest:
        name = x['name']
        wav_p = char_dir / f'{name}.wav'
        if not wav_p.exists():
            missing_audios.append(name)
        conv = 'Vorbis Quality Low' if name in low_conv_names else 'Default Conversion Settings'
        lines.append(f'<Source Path="{escape(str(wav_p.resolve()))}" Conversion="{conv}" Destination="{x["hash"]}" />')
    lines.append('</ExternalSourcesList>')
    
    if missing_audios:
        print(f"错误: 角色 [{character}] 的 {lang.upper()} 剧情库缺少 {len(missing_audios)} 条音频！")
        print(f"缺失示例: {missing_audios[:5]}")
        sys.exit(1)
        
    ws_path.write_text('\n'.join(lines), encoding='utf-8')
    
    # 2. 调用 Wwise 官方转码
    print(f"\n=== [2/4] 调用 Wwise 官方转码引擎转码 Vorbis WEM ===")
    cmd_wwise = [WCONSOLE, 'convert-external-source', WPROJ, '--source-file', str(ws_path), '--platform', 'Windows', '--output', 'Windows', str(wem_dir)]
    subprocess.run(cmd_wwise, check=True)
    print("Wwise 转码全部完成！")
    
    # 3. 生成校验报告
    hashes = {}
    for x in manifest:
        h = x['hash']
        p = wem_dir / f'{h}.wem'
        if p.exists():
            hashes[str(h)] = hashlib.sha256(p.read_bytes()).hexdigest()
            
    val_report = scratch / 'validation.json'
    edition = 'jp' if lang == 'ja' else 'cn'
    val_report.write_text(json.dumps({'edition': edition, 'verified_events': len(hashes), 'blockers': [], 'wem_sha256': hashes}), encoding='utf-8')
    
    # 4. 调用原生打包器生成 IoStore 容器
    print(f"\n=== [3/4] 执行容器分层就地注入与 IoStore 打包 ===")
    cmd_pack = [sys.executable, 'tools/build_plot_mod.py', edition, '--character', character, '--wem-dir', str(wem_dir), '--stage', '--pack', '--validation-report', str(val_report)]
    stage = scratch / 'stage'
    cmd_pack += ['--work-dir', str(stage)]
    if with_battle:
        # 剧情+战斗合一包：战斗语音来自本角色的 work/<角色>/battle/wem，缺失时打包器直接报错退出
        cmd_pack.append('--with-battle')
    # 可选：过场对白轨里魂台词的替换切片（文件名 = 切片 Hash）。目录不存在则保持原行为。
    cut_dir = ROOT / f'work/{character}/plot/{lang}/cutscene_wem'
    if cut_dir.is_dir() and list(cut_dir.glob('*.wem')):
        print(f"检测到过场替换切片: {cut_dir}（{len(list(cut_dir.glob('*.wem')))} 个），一并写入")
        cmd_pack += ['--cutscene-wem-dir', str(cut_dir)]
    else:
        print(f"未检测到过场替换切片目录 {cut_dir}，过场动画中魂的台词保持原声")
    # 可选：837 条之外的补充台词（work/metadata/extra_plot_lines.json）。
    # 音频放 voice_bank/<角色>/plot/<lang>/extra/<事件名>.wav，缺几条就只换几条，其余保持原声。
    extra_src = char_dir / 'extra'
    extra_meta = ROOT / 'work/metadata/extra_plot_lines.json'
    if extra_src.is_dir() and extra_meta.exists():
        extra_lines = json.loads(extra_meta.read_text(encoding='utf-8'))['lines']
        have = [x for x in extra_lines if (extra_src / f"{x['name']}.wav").exists()]
        if have:
            extra_wem = scratch / 'extra'
            extra_wem.mkdir()
            ews = scratch / 'extra.wsources'
            ews.write_text('\n'.join(['<?xml version="1.0" encoding="utf-8"?>', '<ExternalSourcesList SchemaVersion="1">'] +
                [f'<Source Path="{escape(str((extra_src / (x["name"] + ".wav")).resolve()))}" Conversion="Default Conversion Settings" Destination="{x["hash"]}" />' for x in have] +
                ['</ExternalSourcesList>']), encoding='utf-8')
            subprocess.run([WCONSOLE, 'convert-external-source', WPROJ, '--source-file', str(ews), '--platform', 'Windows',
                            '--output', 'Windows', str(extra_wem)], check=True)
            if {p.stem for p in extra_wem.glob('*.wem')} != {str(x['hash']) for x in have}:
                raise ValueError('补充台词转码结果与本次输入不一致')
            print(f"检测到补充台词: {len(have)} / {len(extra_lines)} 条，一并写入（其余保持原声）")
            cmd_pack += ['--extra-wem-dir', str(extra_wem)]
        else:
            print(f"补充台词目录 {extra_src} 里没有登记过的音频，补充台词保持原声")
    else:
        print(f"未检测到补充台词目录 {extra_src}，837 条之外魂的台词保持原声")
    subprocess.run(cmd_pack, check=True, env=CHILD_ENV)
    
    # 5. 归档发布包
    kind = 'plotbattle' if with_battle else 'plot'
    out_rel = ROOT / 'release' / f'{character}_{kind}_{lang}'
    suffix = '_battle' if with_battle else ''
    c_name = f"zzzz_{'PBZPlotBattle' if with_battle else 'PBZPlot'}_{character.capitalize()}_{lang.upper()}_P"
    print('=== [4/4] 核对共享预读与封装容器 ===')
    subprocess.run([sys.executable, 'tools/build_shared_prefetch.py', '--verify', stage], check=True, env=CHILD_ENV)
    sources = {p.relative_to(stage / 'Cooked').as_posix(): p for p in (stage / 'Cooked').rglob('*.ubulk')}
    artifacts = stage / 'artifacts'
    guard.verify_package(artifacts, c_name, sources, scratch)
    previous = ROOT / f'.tmp/{character.lower()}_build/{edition}{suffix}'
    guard.publish([guard.release_change(artifacts, out_rel, c_name), (stage, previous)])
    label = '剧情+战斗合一' if with_battle else '剧情'
    print(f"\n>>> 恭喜！[{character}] {lang.upper()} {label} Mod 编译完成！<<<")
    print(f"发布包路径: {out_rel}")

# 不做响度增强、改为与游戏原版同分类响度对齐的战斗分类
NO_BOOST_EVENTS = [
    'SFX_Combat_VO_Hun_Hurt',
    'SFX_Combat_VO_Hun_Hurt_Heavy_Mix',
    'SFX_Combat_VO_Hun_Hurt_BiXian',
    'SFX_Combat_Vo_Hun_Hurt_Heavy',
]

def build_battle(character, scratch):
    hash_map = guard.battle_map()
    char_dir = ROOT / 'voice_bank' / character / 'battle'
    if not char_dir.exists():
        print(f"错误: 找不到角色的战斗音色目录: {char_dir}")
        print(f"提示: 战斗音色请存放在 voice_bank/{character}/battle/ 下的 {len(hash_map)} 个动作分类文件夹中。")
        sys.exit(1)
        
    print(f"=== [1/5] 载入角色 [{character}] 战斗音色库 ===")
    wav_files = list(char_dir.glob('*/*.wav'))
    print(f"战斗音频文件数量: {len(wav_files)} 条 (分布于 {len(list(char_dir.iterdir()))} 个动作类别)")
    
    battle = ROOT / 'work' / character / 'battle'
    final_vox = scratch / 'wav'
    for event in hash_map:
        folder = final_vox / event
        folder.mkdir(parents=True)
        for f in (char_dir / event).glob('*.wav'):
            shutil.copyfile(f, folder / f.name)
    inputs = guard.battle_sources(final_vox)

    # 2. 采样率对齐 + 响度最大化
    print(f"\n=== [2/5] 采样率对齐 48kHz + 人声响度最大化与动态穿透力增强 ===")
    # 工作副本统一为 48 kHz 标准 PCM WAV。
    # 不先对齐会丢 20k~24k 高频，且不符合原版资源规范。
    subprocess.run([sys.executable, 'tools/normalize_sr.py', '--character', character, '--dir', str(final_vox), '--sr', '48000'], check=True, env=CHILD_ENV)
    # 受创类不做响度增强：原版受创本就偏轻（发声 RMS 约 -23 dB），统一拉到 -6.3 dB 峰值后
    # 实测比原版响约 6 dB，听感突兀。改为整类加固定增益，使发声 RMS 与游戏原版同分类一致。
    no_boost = ','.join(NO_BOOST_EVENTS)
    subprocess.run([sys.executable, 'tools/boost_loudness.py', '--character', character, '--dir', str(final_vox),
                    '--match-orig', no_boost], check=True, env=CHILD_ENV)
    
    # 3. 动态生成转码清单并转码
    print(f"\n=== [3/5] 调用 Wwise 官方转码引擎转码 Vorbis WEM ===")
    # 所有角色统一动态生成 wsources，不读旧文件（旧文件可能指向已变更的路径）
    ws_lines = ['<?xml version="1.0" encoding="utf-8"?>', '<ExternalSourcesList SchemaVersion="1">']
    for ev_name, hashes in hash_map.items():
        wav_candidates = sorted((final_vox / ev_name).glob('*.wav'))
        for wav_target, h in zip(wav_candidates, hashes, strict=True):
            ws_lines.append(f'<Source Path="{escape(str(wav_target.resolve()))}" Conversion="Default Conversion Settings" Destination="{h}" />')
    ws_lines.append('</ExternalSourcesList>')
    ws_battle = scratch / 'battle.wsources'
    ws_battle.write_text('\n'.join(ws_lines), encoding='utf-8')
    wem_battle = scratch / 'wem'
    wem_battle.mkdir()
    cmd_wwise = [WCONSOLE, 'convert-external-source', WPROJ, '--source-file', str(ws_battle), '--platform', 'Windows', '--output', 'Windows', str(wem_battle)]
    subprocess.run(cmd_wwise, check=True)
    
    # 容量校验：只检测、不修剪。超容量直接失败，必须回素材阶段处理。
    subprocess.run([sys.executable, 'tools/auto_fit_wems.py', '--character', character, '--wem-dir', str(wem_battle)], check=True, env=CHILD_ENV)
    
    # 4. 全量 9 个 ubulk 就地注入
    print(f"\n=== [4/5] 执行 9 个 ubulk 容器就地注入 ===")
    subprocess.run([sys.executable, 'tools/apply_inplace_patch_all.py', '--character', character, '--build-dir', str(scratch)], check=True, env=CHILD_ENV)
    
    # 5. IoStore 打包
    print(f"\n=== [5/5] 执行 UnrealPak IoStore 封装 ===")
    out_rel = ROOT / 'release' / f'{character}_battle'
    artifacts = scratch / 'artifacts'
    artifacts.mkdir()
    container = f"zzz_PBZVoice_{character.capitalize()}_P"
    pak_tmp = scratch

    # 构建 response
    tasks_json = json.loads((scratch / 'all_ubulk_manifest_list.json').read_text(encoding='utf-8'))
    resp_lines = [f'"{ROOT / t[2]}" "../../../{t[1]}"' for t in tasks_json]
    resp_p = pak_tmp / 'response.txt'
    resp_p.write_text('\n'.join(resp_lines), encoding='utf-8')
    
    cmds_p = pak_tmp / 'commands.txt'
    utoc_out = (artifacts / f'{container}.utoc').as_posix()
    cmds_p.write_text(f'-Output="{utoc_out}" -ContainerName={container} -ResponseFile="{resp_p.as_posix()}"', encoding='utf-8')
    
    manifest_p = ROOT / 'UEProject/ProjectPBZ/Saved/Cooked/Windows/ProjectPBZ/Metadata/packagestore_pure_bulk10.manifest'
    global_utoc = pak_tmp / 'global.utoc'
    script_obj = ROOT / 'UEProject/ProjectPBZ/Saved/Cooked/Windows/ProjectPBZ/Metadata/scriptobjects.bin'
    
    cmd_iostore = [
        UP, UPROJ, f'-CreateGlobalContainer={global_utoc}', f'-CookedDirectory={scratch / "Cooked"}',
        f'-Commands={cmds_p}', f'-PackageStoreManifest={manifest_p}', f'-ScriptObjects={script_obj}',
        '-TargetPlatform=Windows', '-unattended'
    ]
    subprocess.run(cmd_iostore, check=True)
    
    # 伴生 pak
    marker = pak_tmp / 'marker.txt'
    marker.write_text(f"{character} 42 combat events mod", encoding='utf-8')
    marker_resp = pak_tmp / 'marker_resp.txt'
    marker_resp.write_text(f'"{marker.as_posix()}" "../../../ProjectPBZ/Content/marker.txt"\n', encoding='utf-8')
    pak_out = artifacts / f'{container}.pak'
    if pak_out.exists():
        pak_out.unlink()
    subprocess.run([UP, str(pak_out), f'-Create={marker_resp}'], check=True)
    
    sources = {rel: Path(src) for _, rel, src in tasks_json}
    guard.verify_package(artifacts, container, sources, scratch)
    record = guard.battle_receipt(char_dir, wem_battle)
    if inputs != record['wav']:
        raise ValueError('构建过程中源文件有变动，请重新构建')
    receipt = scratch / 'battle_sha256.json'
    receipt.write_text(json.dumps(record, indent=1), encoding='utf8')
    guard.publish([(wem_battle, battle / 'wem'), (receipt, battle / receipt.name),
                   guard.release_change(artifacts, out_rel, container)])
    print(f"\n>>> 恭喜！[{character}] 战斗 Mod 编译完成！<<<")
    print(f"发布包路径: {out_rel}")

def main():
    parser = argparse.ArgumentParser(description="影之刃零 voice_bank 一键自动编译工具")
    parser.add_argument('--character', required=True, help="音色名称（对应 voice_bank/ 下的子目录，如 my_hero）")
    parser.add_argument('--type', choices=['plot', 'battle', 'plotbattle'], default='plot',
                        help="编译类型：plot（纯剧情）/ battle（纯战斗）/ plotbattle（剧情+战斗合一，需先构建 battle）。三种包只装一个")
    parser.add_argument('--lang', choices=['zh', 'ja'], default='ja', help="语言：zh 或 ja（仅剧情模式生效）")
    args = parser.parse_args()

    guard.check_character(args.character)
    require_env()
    subprocess.run([sys.executable, '-B', 'tools/check_assets.py', '--character', args.character,
                    '--type', args.type, '--lang', args.lang], check=True, env=CHILD_ENV)
    (ROOT / '.tmp').mkdir(exist_ok=True)
    with TemporaryDirectory(dir=ROOT / '.tmp', prefix='build_') as tmp:
        if args.type == 'battle':
            build_battle(args.character, Path(tmp))
        else:
            build_plot(args.character, args.lang, Path(tmp), with_battle=args.type == 'plotbattle')

if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f'构建失败：{exc}')
