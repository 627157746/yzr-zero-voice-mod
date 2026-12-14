# -*- coding: utf-8 -*-
"""
战斗语气词批量生成（VoxCPM 2 或自定义适配器）。

与 generate_plot_voice.py 的区别：
  1. 驱动源是 battle 词表（按分类的手写语气词），不是 plot_manifest；
  2. 支持"抽卡"：同一词生成 N 条（不同 seed），交给下游筛选；
  3. 输出到 work/{character}/battle_tts/{expr}/{event_name}/。

用法：
  # 用内置词表抽卡。以下命令还须加 --ref-audio 指定 VoxCPM 参考音频，
  # 或加 --backend custom --adapter 指定可信的本地 Python 文件。
  python tools/battle_tts_gen.py --character <角色标识> --expr ha --takes 5
  python tools/battle_tts_gen.py --character <角色标识> --event <事件名> --takes 5

  # 自己指定台词（推荐：抽卡是创作环节，内容由你定）
  python tools/battle_tts_gen.py --character <角色标识> \
    --text "くっ！" --style "咬牙发力，短促有力" \
    --event SFX_Combat_VO_Hun_BiQi_01_DuanCu --takes 8 --name ku

  # 批量：从 JSON 文件读多组台词
  python tools/battle_tts_gen.py --character <角色标识> --script my_lines.json

my_lines.json 格式（数组，每项一组；event 可选，仅用于归档目录名）：
  [
    {"name": "ku",   "text": "くっ！",       "style": "咬牙发力", "event": "SFX_Combat_VO_Hun_BiQi_01_DuanCu"},
    {"name": "hah",  "text": "はぁっ！",     "style": "吐气发力", "event": "SFX_Combat_VO_Hun_BiQi_02_Long"},
    {"name": "ugh",  "text": "うっ……",     "style": "痛哼，压抑", "event": "SFX_Combat_VO_Hun_Hurt"}
  ]

内置 EXPRESSIONS 只是起点，其他事件可自行指定台词。
"""
import argparse
import json
import os
import shutil
import sys
import time
import tempfile
from pathlib import Path

if __package__:
    from .build_guard import character_arg
    from .voice_adapter import load_adapter
    from .tts_backend import synthesize, validate_wav
else:
    from build_guard import character_arg
    from voice_adapter import load_adapter
    from tts_backend import synthesize, validate_wav

try: sys.stdout.reconfigure(encoding='utf-8')
except Exception: pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

# 战斗语气词表：expr -> (日语文本, 中文释义, 风格指令, 适用分类)
EXPRESSIONS = {
    'ha':   ('はっ！',   '哈！（短促吐气）', '剣を振り下ろす力強い掛け声', 'SFX_Combat_Vo_Hun_Attack_Short'),
    'ku':   ('くっ！',   '咕！（咬牙发力）', '短く鋭く斬りつける気合い', 'SFX_Combat_Vo_Hun_Attack_Short'),
    'fu':   ('ふっ！',   '呼！（锐利吐气）', '息を鋭く切って斬り込む', 'SFX_Combat_Vo_Hun_Attack_Short'),
    'sei':  ('せいっ！', '嘿！（踏进发力）', '踏み込んで攻撃する力強い掛け声', 'SFX_Combat_VO_Hun_ChuZhao_01_DuanCu'),
    'ya':   ('やっ！',   '呀！（挥砍）', '敵を斬りつける鋭い気合い', 'SFX_Combat_VO_Hun_ChuZhao_02'),
    'toh':  ('とうっ！', '喝！（诀技）', '決め技の瞬間、短く鋭く放つ声', 'SFX_Combat_Vo_Hun_Execute_Attack_Heavy'),
    'ura':  ('うらぁっ！', '呜哇！（爆发）', '怒りを込めて打ち込む叫び', 'SFX_Combat_Vo_Hun_Break'),
    'hurt_ah': ('あぅっ！', '啊呜！（被打中）', '攻撃を受けた瞬間の短い痛みの声', 'SFX_Combat_VO_Hun_Hurt'),
    'hurt_gu': ('ぐぅっ！', '咕呜！（吃重击）', '重い一撃を受けて息が詰まる声', 'SFX_Combat_Vo_Hun_Hurt_Heavy'),
}


def gen(text, style, ref_wav, api_url, out_wav, seed):
    from gradio_client import Client, handle_file
    client = Client(api_url, download_files=str(out_wav.parent), verbose=False)
    result = client.predict(
        text=text,
        control_instruction=style,
        ref_wav=handle_file(str(ref_wav)),
        use_prompt_text=False,
        prompt_text_value='',
        cfg_value=2.0,
        do_normalize=False,
        denoise=False,
        dit_steps=12,
        seed_value=seed,
        api_name='/generate',
    )
    # 新版 WebUI 同时返回音频路径和随机种子。
    shutil.copy2(result[0] if isinstance(result, tuple) else result, out_wav)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--character', type=character_arg, default='default')
    ap.add_argument('--backend', choices=['voxcpm', 'custom'], default='voxcpm')
    ap.add_argument('--adapter', help='custom 使用的可信 Python 文件，提供 generate(request, output)')
    ap.add_argument('--lang', choices=['zh', 'ja'], help='传给自定义工具的语种，不翻译原词表')
    ap.add_argument('--api-url', default=os.environ.get('VOXCPM_API_URL', 'http://127.0.0.1:8808/'))
    ap.add_argument('--ref-audio', help='参考音色 WAV，VoxCPM 必填，custom 按需提供')
    ap.add_argument('--ref-text', help='自定义工具使用的参考台词')
    ap.add_argument('--expr', help='语气词键名，如 ha / ku / sei')
    ap.add_argument('--event', help='直接指定战斗事件名，用默认表达式')
    ap.add_argument('--takes', type=int, default=5, help='每个词抽几条')
    ap.add_argument('--seed-base', type=int, default=1000)
    # --- 自定义台词（抽卡由用户决定内容） ---
    ap.add_argument('--text', help='自定义台词（与 --style 配对使用）')
    ap.add_argument('--style', help='风格指令，描述语气/情绪/力度')
    ap.add_argument('--name', help='输出子目录名（默认从 --text 取；建议给英文短名）')
    ap.add_argument('--script', help='JSON 文件，批量多组台词（格式见文件头注释）')
    args = ap.parse_args()

    if args.backend == 'voxcpm':
        if not args.ref_audio or not os.path.isfile(args.ref_audio):
            ap.error('VoxCPM 需要 --ref-audio 指向参考音频')
        if args.ref_text or args.lang:
            ap.error('战斗脚本的 --ref-text 和 --lang 仅适用于 custom')

    targets = []
    slot_info = {}
    if args.script:
        if args.expr or args.event or args.text or args.name or args.style:
            ap.error('--script 会执行清单中的全部任务，请先用 battle_tasks.py 筛选事件和槽位')
        # 批量模式：从 JSON 读多组台词
        if not os.path.exists(args.script):
            print('错误: 找不到脚本文件 %s' % args.script)
            sys.exit(1)
        with open(args.script, encoding='utf-8-sig') as f:
            items = json.load(f)
        if not isinstance(items, list):
            print('错误: %s 应为数组，格式见文件头注释' % args.script)
            sys.exit(1)
        mapping = None
        for it in items:
            if not isinstance(it, dict):
                ap.error('语气词脚本每项应为 JSON 对象')
            text = (it.get('text') or '').strip()
            if not text:
                continue
            name = it.get('name') or ('t%d' % len(targets))
            style = it.get('style') or ''
            event = it.get('event') or 'default'
            takes = it.get('takes', args.takes)
            if 'hash' in it:
                if mapping is None:
                    mapping = json.loads(Path('work/metadata/battle_hash_map.json').read_text(encoding='utf8'))
                slot = it.get('slot')
                if (event not in mapping or not isinstance(slot, int) or not 0 <= slot < len(mapping[event])
                        or str(mapping[event][slot]) != str(it['hash']) or it.get('lang') not in ('zh', 'ja')
                        or not {'active_sec', 'total_sec', 'capacity_bytes'} <= it.keys()):
                    ap.error(f'槽位清单与当前工程不一致：{event} #{slot}，请重新导出')
                if args.lang and args.lang != it.get('lang'):
                    ap.error('--lang 与任务清单的语种不一致')
                if (name, event) in slot_info:
                    ap.error(f'候选目录重复：{name} {event}')
                slot_info[name, event] = {k: it[k] for k in ('slot', 'hash', 'active_sec', 'total_sec', 'capacity_bytes', 'lang')}
            targets.append((name, text, style, event, takes))
        if not targets:
            print('错误: %s 中没有有效条目' % args.script)
            sys.exit(1)
    elif args.text:
        # 单组自定义台词
        if not args.style:
            print('提示: 未给 --style，建议描述语气（如“短促发力”“压抑痛呼”）以提升效果', file=sys.stderr)
        name = args.name or 'default'
        targets.append((name, args.text, args.style or '', args.event or 'default', args.takes))
    elif args.expr:
        if args.expr not in EXPRESSIONS:
            print('错误: 未知表达式 %s，可选: %s' % (args.expr, list(EXPRESSIONS)))
            sys.exit(1)
        k = args.expr
        v = EXPRESSIONS[k]
        targets.append((k, v[0], v[2], v[3], args.takes))
    elif args.event:
        matched = [(k, v) for k, v in EXPRESSIONS.items() if v[3].casefold() == args.event.casefold()]
        if not matched:
            print('错误: 内置词表未覆盖事件: %s' % args.event)
            print('提示: 内置词表只有 %d 条，覆盖有限；请用 --text/--style 自己写台词' % len(EXPRESSIONS))
            print('     或 --script 批量指定（格式见文件头注释）')
            sys.exit(1)
        for k, v in matched:
            targets.append((k, v[0], v[2], v[3], args.takes))
    else:
        for k, v in EXPRESSIONS.items():
            targets.append((k, v[0], v[2], v[3], args.takes))

    for expr, _, _, event, takes in targets:
        for part in (expr, event):
            if not part or part in ('.', '..') or any(c in part for c in '<>:"/\\|?*') or part.endswith((' ', '.')):
                ap.error('角色、候选名称和事件名必须是单个有效目录名')
        if not isinstance(takes, int) or takes < 1:
            ap.error('候选数量必须为正整数')
    adapter = load_adapter(ap, args)
    scratch = Path(ROOT) / '.tmp'
    scratch.mkdir(exist_ok=True)
    for expr, text, style, event, takes in targets:
        # 归档目录：work/<角色>/battle_tts/<name>/<event>/
        out_dir = os.path.join(ROOT, 'work', args.character, 'battle_tts', expr, event)
        os.makedirs(out_dir, exist_ok=True)
        print('=== %s  「%s」  -> %s' % (expr, text, event))
        for t in range(takes):
            info = slot_info.get((expr, event), {})
            seed = args.seed_base + t + info.get('slot', 0) * takes
            out_wav = Path(out_dir) / ('%s_%02d.wav' % (expr, t + 1))
            t0 = time.time()
            try:
                if out_wav.exists() or out_wav.is_symlink():
                    validate_wav(out_wav)
                    print('   [跳过] %s' % out_wav.name)
                    continue
                with tempfile.TemporaryDirectory(dir=scratch) as tmp:
                    candidate = Path(tmp) / 'voice.wav'
                    if adapter:
                        adapter(candidate, kind='battle', event_name=event, text=text,
                                style=style, seed=seed, name=expr, **info)
                        validate_wav(candidate)
                    else:
                        synthesize('VoxCPM', candidate, gen, text, style, args.ref_audio, args.api_url, seed=seed)
                    os.link(candidate, out_wav)
                print('   [OK] %s  seed=%d  %.1fs' % (out_wav.name, seed, time.time() - t0))
            except Exception as e:
                print(f'   [失败] {event} {out_wav.name}: {e}')
                sys.exit(1)


if __name__ == '__main__':
    main()
