"""剧情和战斗脚本共用的可选语音生成接口。只执行命令行明确指定的本地脚本。"""
from pathlib import Path
import runpy


class AdapterError(RuntimeError):
    """中断当前批次，避免对失败的外部工具反复发起请求。"""


def validate_output(output):
    import soundfile as sf
    if not output.is_file() or output.is_symlink():
        raise ValueError('适配器没有生成指定的 WAV 文件')
    info = sf.info(output)
    if info.format not in ('WAV', 'WAVEX') or info.channels != 1 or info.frames <= 0:
        raise ValueError('适配器应输出非空的单声道 WAV')


def load_adapter(parser, args):
    if args.backend != 'custom':
        if args.adapter:
            parser.error('--adapter 需要同时指定 --backend custom')
        return None
    path = Path(args.adapter or '')
    if path.suffix.lower() != '.py' or not path.is_file():
        parser.error('--backend custom 需要 --adapter 指向可信的 Python 文件')
    if args.ref_audio and not Path(args.ref_audio).is_file():
        parser.error('--ref-audio 指定的文件不存在')
    try:
        generate = runpy.run_path(str(path.resolve())).get('generate')
    except Exception as exc:
        parser.error(f'加载语音适配器失败：{exc}')
    if not callable(generate):
        parser.error('语音适配器缺少 generate(request, output) 函数')

    def synthesize(output, **request):
        request.setdefault('lang', args.lang)
        request.update(character=args.character,
                       ref_audio=str(Path(args.ref_audio).resolve()) if args.ref_audio else None,
                       ref_text=args.ref_text)
        try:
            generate(request, output)
            validate_output(output)
        except Exception as exc:
            raise AdapterError(f'自定义语音工具失败：{exc}') from exc

    return synthesize
