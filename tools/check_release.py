"""只读检查准备公开的 Git 文件。不会检查历史、上传文件或修改暂存区。"""
import argparse
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
COOKED = 'UEProject/ProjectPBZ/Saved/Cooked/Windows/ProjectPBZ/Metadata/'
USMAP = 'deps/ProjectPBZ-5.7.4-302256-full.usmap'
BINARY = {COOKED + 'scriptobjects.bin', COOKED + 'packagestore_pure_bulk10.manifest', USMAP}
REQUIRED = BINARY | {
    '.gitignore', 'README.md', 'THIRD_PARTY_NOTICES.md', 'release/README.md',
    'env.example.ps1', 'requirements.txt', 'deps/aes.txt', 'UEProject/ProjectPBZ/ProjectPBZ.uproject',
    'WwiseProject/PBZVoice/PBZVoice.wproj', 'tools/PbzExtract/Program.cs', 'tools/manifestgen/Program.cs',
    'tools/PbzExtract/PbzExtract.csproj', 'tools/manifestgen/manifestgen.csproj',
    'tools/PbzExtract/CueDependencies.targets', 'tools/build-extract.ps1',
    'tools/check_env.ps1', 'tools/check_assets.py', 'tools/extract_originals.py', 'tools/check_release.py',
    'tools/build_mod_from_voicebank.py', 'tools/build_plot_mod.py', 'tools/generate_plot_voice.py',
    'tools/battle_archive.py', 'tools/build_guard.py', 'tools/tts_backend.py', 'tools/examples/windows_sapi.py',
    'tools/auto_fit_wems.py', 'tools/apply_inplace_patch_all.py', 'tools/normalize_sr.py', 'tools/boost_loudness.py',
    'tools/build_cutscene_voice.py', 'tools/build_shared_prefetch.py',
    'tools/battle_tts_gen.py', 'tools/voice_adapter.py',
    'tools/battle_tasks.py', 'tools/battle_vc.py', 'tools/measure_battle.py', 'tools/examples/rvc_batch.py',
    'voice_bank/_template/battle_prompts.csv', 'voice_bank/_template/battle_timing.csv',
    'tools/battle_timing.py', 'voice_bank/_template/battle_usage.csv', 'tools/battle_tts_select.py',
    'tools/battle_slice_from_plot.py', 'requirements-dev.txt',
    'voice_bank/_template/plot_manifest.json', 'voice_bank/_template/battle_manifest.json',
    *('work/metadata/' + name + '.json' for name in (
        'battle_hash_map', 'original_manifest', 'master_manifest_837', 'extra_plot_lines',
        'cutscene_lines', 'cutscene_slices', 'shared_prefetch')),
}
BLOCKED = set('''wav wem flac mp3 ogg opus aac m4a aif aiff wma bank bnk mp4 webm
    pt pth ckpt index onnx safetensors gguf pkl npz pak utoc ucas ubulk uasset umap uexp
    zip rar gz tar 7z dll lib exe obj pdb pyc log bak pem key pfx'''.split())
SENSITIVE = re.compile(
    r'(?i)-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----|\b(?:gh[pousr]_|github_pat_|sk-)[\w-]{20,}'
    r'|\b(?:api[_-]?key|access[_-]?token|password|secret|fish_audio_api_key)\b["\']?\s*[:=]\s*'
    r'''["']?(?!your_|os\.|args\.)[\w./+=-]{12,}|\bBearer\s+[\w.=-]{16,}'''
    r'|https?://[^\s/@:]+:[^\s/@]+@')
LOCAL = re.compile(r'(?i)\b[a-z]:[\\/]|/(?:home|Users)/[^/\s]+/')


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT)


def entries(staged):
    result = {}
    for rec in git('ls-files', '--stage', '-z').decode().split('\0'):
        if not rec:
            continue
        info, name = rec.split('\t', 1)
        mode, oid, stage = info.split()
        if stage != '0' or mode not in ('100644', '100755'):
            raise ValueError(f'存在冲突、链接或子模块，请人工核对 {name}')
        result[name] = oid if staged else None
    if not staged:
        # 工作区按实际存在的文件核对，已删除的必需文件仍由 REQUIRED 差集报告。
        for name in git('ls-files', '--deleted', '-z').decode().split('\0'):
            result.pop(name, None)
        for name in git('ls-files', '--others', '--exclude-standard', '-z').decode().split('\0'):
            if name:
                result[name] = None
    return result


def inspect(name, oid):
    p = ROOT / name
    lower = name.lower()
    if (p.suffix.lower()[1:] in BLOCKED or p.name.lower() == 'env.ps1' or p.name.lower().startswith('.env')
            or lower.startswith(('wwiseproject/pbzvoice/originals/', 'ueproject/projectpbz/plugins/',
                                 'ueproject/projectpbz/content/', 'work/metadata/raw_ubulks/'))
            or (lower.startswith('voice_bank/') and not lower.startswith('voice_bank/_template/'))
            or (lower.startswith('work/') and not lower.startswith('work/metadata/'))
            or (lower.startswith('release/') and name != 'release/README.md')):
        return '本机配置、素材或构建产物'
    if oid:
        data = git('cat-file', 'blob', oid)
    else:
        if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(ROOT):
            return '文件缺失或链接指向其他位置'
        data = p.read_bytes()
    if not data and name in REQUIRED:
        return '必需文件为空'
    if data.startswith((b'RIFF', b'OggS', b'fLaC', b'ID3', b'PK\x03\x04', b'MZ')):
        return '检测到音频、压缩包或程序文件头'
    if name in BINARY:
        return
    try:
        text = data.decode('utf-8-sig')
    except UnicodeError:
        return '未登记的二进制或非 UTF-8 文本'
    if '\0' in text:
        return '含二进制数据'
    for pattern, description in [(SENSITIVE, '疑似凭据'), (LOCAL, '本机绝对路径')]:
        match = pattern.search(text)
        if match:
            return f'{description}，行号 {text.count(chr(10), 0, match.start()) + 1}'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--staged', action='store_true', help='只读取 Git 索引内的完整文件快照')
    args = parser.parse_args()
    files = entries(args.staged)
    errors = {p: '缺少必需文件' for p in REQUIRED - files.keys()}
    if sum(name.startswith('work/metadata/events/') and name.endswith('.json') for name in files) != 42:
        errors['work/metadata/events/'] = '请核对 42 份战斗事件定义，缺失会导致共享时长检查失败'
    for name in git('ls-files', '-ci', '--exclude-standard', '-z').decode().split('\0'):
        if name:
            errors[name] = '忽略规则命中已跟踪文件'
    for name, oid in files.items():
        if name not in errors and (problem := inspect(name, oid)):
            errors[name] = problem
    print(f'{"暂存快照" if args.staged else "工作区候选"}共 {len(files)} 个文件，发现 {len(errors)} 项问题')
    for name in sorted(errors):
        print(f'[异常] {name}  {errors[name]}')
    print('保留 deps/aes.txt 和 usmap。请另行核实授权、敏感信息和 Git 历史。')
    return int(bool(errors))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f'[异常] 发布检查中断，{exc}')
