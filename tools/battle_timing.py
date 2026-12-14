"""按中文媒体 Hash 汇总各事件的参考时长，并测量替换 WAV。"""
from collections import defaultdict
import json
import math


def references(meta, mapping):
    paths = sorted((meta / 'events').glob('*.json'))
    if len(paths) != 42:
        raise ValueError(f'应有 42 份战斗事件定义，实际 {len(paths)} 份，无法核对共享媒体')
    refs = defaultdict(dict)
    for path in paths:
        event = json.loads(path.read_text(encoding='utf8'))[0]
        if event['Name'].casefold() != path.stem.casefold():
            raise ValueError(f'事件名和文件名不一致：{path}')
        for lang in event['EventCookedData']['EventLanguageMap']:
            if lang['Key']['LanguageName'] != 'Chinese':
                continue
            for media in lang['Value']['Media']:
                limit = float(event['MaximumDuration'])
                if not math.isfinite(limit) or limit <= 0:
                    raise ValueError(f'无效的 MaximumDuration：{path}')
                refs[str(media['PackagedFile']['Hash'])][event['Name']] = limit
    result = {}
    for event, hashes in mapping.items():
        for h in hashes:
            sources = refs[str(h)]
            if event not in sources:
                raise ValueError(f'{event} 中文媒体缺少 Hash {h}')
            result[str(h)] = dict(max_duration_sec=min(sources.values()),
                                  shared_events='|'.join(sorted(sources)) if len(sources) > 1 else '')
    return result


def active_samples(x, sr):
    import numpy as np
    starts = np.arange(0, len(x), sr // 100)
    lengths = np.diff(np.append(starts, len(x)))
    rms = np.sqrt(np.add.reduceat(x ** 2, starts) / lengths)
    return int(lengths[rms > np.abs(x).max() * .01].sum())


def measure(path, limit):
    if path is None:
        return dict(actual_duration_sec='', actual_active_sec='', duration_over_sec='')
    import soundfile as sf
    x, sr = sf.read(path)
    duration = len(x) / sr
    return dict(actual_duration_sec=round(duration, 6), actual_active_sec=round(active_samples(x, sr) / sr, 6),
                duration_over_sec=round(max(0, duration - limit), 6))
