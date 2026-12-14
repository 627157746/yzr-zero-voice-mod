# -*- coding: utf-8 -*-
"""
影之刃零 · 全量 837 条剧情对白批量语音生成工具 (TTS / 声音克隆)
读取 voice_bank/_template/plot_manifest.json，串行生成，支持断点续传和保音高加速。
"""
import argparse, json, os, sys, subprocess, tempfile, math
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

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)

MANIFEST_FILE = ROOT / 'voice_bank/_template/plot_manifest.json'

def get_audio_duration(file_path):
    probe = subprocess.run([os.environ.get('PBZ_FFPROBE', 'ffprobe'), '-v', 'error',
                            '-select_streams', 'a:0', '-show_entries', 'stream=duration:format=format_name',
                            '-of', 'json', str(file_path)], capture_output=True, text=True,
                           encoding='utf-8', errors='replace')
    if probe.returncode or probe.stderr.strip():
        raise ValueError(f'FFprobe 读取失败 {file_path.name}: {probe.stderr.strip()}')
    info = json.loads(probe.stdout)
    if info['format']['format_name'] != 'wav' or not info.get('streams'):
        raise ValueError(f'无效 WAV: {file_path.name}')
    duration = float(info['streams'][0]['duration'])
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError(f'无效时长: {file_path.name}')
    return duration

def align_audio(file_path, target_sec, tolerance=0.3):
    """仅对过长候选保音高加速，超限仍须重做。"""
    dur = get_audio_duration(file_path)
    if dur <= target_sec + tolerance:
        return
    
    speed_factor = dur / target_sec
    speed_factor = min(1.4, max(1.02, speed_factor))
    
    tmp_path = file_path.with_suffix('.tmp.wav')
    cmd = [
        os.environ.get('PBZ_FFMPEG', 'ffmpeg'), '-v', 'error', '-y', '-i', str(file_path),
        '-filter:a', f'atempo={speed_factor:.3f}',
        '-ar', '48000', '-ac', '1', str(tmp_path)
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if result.returncode:
        raise RuntimeError(f'FFmpeg 加速失败: {result.stderr.strip()}')
    if get_audio_duration(tmp_path) > target_sec + tolerance:
        raise ValueError('加速后仍然过长，请缩短台词或重新生成')
    tmp_path.replace(file_path)

def gen_voxcpm(text, ref_audio, ref_text, api_url, out_wav):
    """调用本地 VoxCPM 2 WebUI (Gradio Client) 生成语音"""
    from gradio_client import Client, handle_file
    client = Client(api_url, download_files=str(out_wav.parent), verbose=False)
    ref_file = handle_file(str(ref_audio))
    result = client.predict(
        text=text,
        control_instruction='',
        ref_wav=ref_file,
        use_prompt_text=bool(ref_text),
        prompt_text_value=ref_text or '',
        cfg_value=2.0,
        do_normalize=False,
        denoise=False,
        dit_steps=12,
        seed_value=42,
        api_name='/generate'
    )
    import shutil
    # 新版 WebUI 同时返回音频路径和随机种子。
    shutil.copy2(result[0] if isinstance(result, tuple) else result, out_wav)

def gen_fishaudio(text, api_key, reference_id, out_wav):
    """调用 Fish Audio 官方 Cloud API 生成高质量母语语音"""
    import requests
    url = "https://api.fish.audio/v1/tts"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }
    payload = {
        "text": text,
        "reference_id": reference_id,
        "format": "wav"
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=60, allow_redirects=False)
    if resp.status_code != 200:
        raise requests.HTTPError(response=resp)
    out_wav.write_bytes(resp.content)

def main():
    parser = argparse.ArgumentParser(description="影之刃零 837 条全剧情语音批量生成工具")
    parser.add_argument('--character', type=character_arg, required=True, help="角色名，对应 voice_bank/{character}/")
    parser.add_argument('--lang', choices=['ja', 'zh'], default='ja', help="语言：ja (日文) 或 zh (中文)")
    parser.add_argument('--backend', choices=['voxcpm', 'fishaudio', 'custom'], default='voxcpm', help='语音生成工具，默认 voxcpm')
    parser.add_argument('--adapter', help='custom 使用的可信 Python 文件，提供 generate(request, output)')
    parser.add_argument('--api-url', default=os.environ.get('VOXCPM_API_URL', 'http://127.0.0.1:8808/'), help="本地 VoxCPM 2 WebUI 地址 (默认 8808)")
    parser.add_argument('--api-key', default=os.environ.get('FISH_AUDIO_API_KEY', ''), help="Fish Audio API Key")
    parser.add_argument('--reference-id', default=os.environ.get('FISH_AUDIO_REF_ID', ''), help="Fish Audio 的模型 Reference ID")
    parser.add_argument('--ref-audio', help='参考音频路径，VoxCPM 必填，custom 按需提供')
    parser.add_argument('--ref-text', help='参考音频台词文本，供 VoxCPM 或 custom 使用')
    parser.add_argument('--ja-translations', type=Path, help='补充缺失日文的 UTF-8 JSON，键为事件名，值为译文')
    parser.add_argument('--skip-existing', action='store_true', default=True, help="跳过已生成的音频 (断点续传)")
    parser.add_argument('--auto-align', action='store_true', default=True, help="生成后自动按照游戏原版时长对齐防截断")
    parser.add_argument('--start-id', type=int, default=1, help="起始事件 ID (1-837)")
    parser.add_argument('--end-id', type=int, default=837, help="结束事件 ID (1-837)")
    args = parser.parse_args()

    manifest = json.loads(MANIFEST_FILE.read_text(encoding='utf-8'))
    if not 1 <= args.start_id <= args.end_id <= len(manifest):
        parser.error(f'事件范围须在 1 至 {len(manifest)} 内，起点不得大于终点')
    translations = {}
    if args.ja_translations:
        try:
            translations = json.loads(args.ja_translations.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError) as exc:
            parser.error(f'无法加载日文译文: {exc}')
        if args.lang != 'ja' or not isinstance(translations, dict) or not all(
                isinstance(v, str) and v.strip() for v in translations.values()):
            parser.error('--ja-translations 仅适用于 ja，文件应为事件名到非空译文的 JSON 对象')

    adapter = load_adapter(parser, args)
    out_dir = ROOT / 'voice_bank' / args.character / 'plot' / args.lang
    out_dir.mkdir(parents=True, exist_ok=True)

    scratch = ROOT / '.tmp'
    scratch.mkdir(exist_ok=True)
    print(f"=== 开始为角色 [{args.character}] 批量生成 {args.lang.upper()} 剧情语音 ===")
    print(f"目标目录: {out_dir}")
    print(f"后端类型: {args.backend}")
    print(f"范围: 事件 ID {args.start_id} -> {args.end_id}")

    success_cnt = 0
    skip_cnt = 0
    failures = []

    for item in manifest:
        item_id = item['id']
        if item_id < args.start_id or item_id > args.end_id:
            continue
            
        ev_name = item['event_name']
        out_wav = out_dir / f'{ev_name}.wav'
        target_sec = item['target_duration_sec']
        
        try:
            if args.skip_existing and (out_wav.exists() or out_wav.is_symlink()):
                get_audio_duration(out_wav)  # 损坏时保留原件并报错
                validate_wav(out_wav)
                skip_cnt += 1
                continue
            if target_sec <= 0:
                raise ValueError('目标时长无效')
            silent = not item['zh_text'] and item['is_dialogue'] == '动作呼喊/喘息'
            if ev_name == 'Vo_Plot_End_Seqs021_Hun':
                raise ValueError('长轨含对白，需分段重建后放入同名 WAV，见剧情语音第六节')
            text = item['zh_text'] if args.lang == 'zh' else item['ja_text'] or translations.get(ev_name)
            if not silent and not text:
                raise ValueError('缺少日文翻译，请提供 --ja-translations 或同名 WAV' if args.lang == 'ja' else '缺少中文台词')
            print(f"[{item_id}/{len(manifest)}] {ev_name} ({target_sec:.2f}s)")
            with tempfile.TemporaryDirectory(dir=scratch) as tmp:
                candidate = Path(tmp) / 'voice.wav'
                if silent:
                    import numpy as np
                    import soundfile as sf
                    sf.write(candidate, np.zeros(round(target_sec * 48000), dtype=np.int16), 48000)
                elif adapter:
                    adapter(candidate, kind='plot', event_name=ev_name, text=text,
                            id=item_id, target_duration_sec=target_sec)
                    validate_wav(candidate)
                elif args.backend == 'voxcpm':
                    if not args.ref_audio or not Path(args.ref_audio).is_file():
                        parser.error(f'{ev_name} 需要可读取的 --ref-audio 参考音频')
                    synthesize('VoxCPM', candidate, gen_voxcpm, text, args.ref_audio, args.ref_text, args.api_url)
                elif args.backend == 'fishaudio':
                    if not args.api_key.strip() or not args.reference_id.strip():
                        parser.error(f'{ev_name} 需要 Fish Audio 的 API Key 和参考音色 ID')
                    synthesize('Fish Audio', candidate, gen_fishaudio, text, args.api_key, args.reference_id)
                if args.auto_align:
                    align_audio(candidate, target_sec)
                else:
                    get_audio_duration(candidate)
                # 候选通过校验后才入库，避免断点续传跳过未完成的文件。
                os.link(candidate, out_wav)
            success_cnt += 1
        except Exception as e:
            print(f"  [失败] {ev_name}: {e}")
            failures.append(ev_name)
            break  # 失败后停止，避免继续请求后续事件。已通过的 WAV 可断点续传。

    print(f"\n==========================================")
    print(f"批量生成结束！成功: {success_cnt}, 跳过: {skip_cnt}, 失败: {len(failures)}")
    print(f"音频输出目录: {out_dir}")
    if failures:
        sys.exit('失败事件: ' + ', '.join(failures))
    print('请先试听并用 tools/check_assets.py 核对整套素材。')
    print(f"==========================================")

if __name__ == '__main__':
    main()
