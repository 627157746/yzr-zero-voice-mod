"""从已提取的游戏容器测量每个战斗 Hash。仅输出 CSV 到标准输出。"""
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
import soundfile as sf

if __package__:
    from .battle_timing import active_samples
    from .build_plot_mod import BATTLE_CONTAINERS, ROOT, read_offsets, riff_check
else:
    from battle_timing import active_samples
    from build_plot_mod import BATTLE_CONTAINERS, ROOT, read_offsets, riff_check


def measure():
    meta = ROOT / 'work/metadata'
    mapping = json.loads((meta / 'battle_hash_map.json').read_text(encoding='utf8'))
    wanted = {int(h) for hashes in mapping.values() for h in hashes}
    scratch = ROOT / '.tmp'
    scratch.mkdir(exist_ok=True)
    rows = {}
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        wem = Path(tmp) / 'audio.wem'
        wav = Path(tmp) / 'audio.wav'
        for rel, table in BATTLE_CONTAINERS:
            with (meta / 'raw_ubulks' / Path(rel).name).open('rb') as f:
                for h, (off, size) in read_offsets(table).items():
                    if h not in wanted:
                        continue
                    if h in rows:
                        raise ValueError(f'重复的媒体位置 {h}')
                    f.seek(off)
                    data = f.read(size)
                    riff_check(data, h)
                    wem.write_bytes(data)
                    subprocess.run([ROOT / 'tools/vgmstream/vgmstream-cli.exe', '-o', wav, wem],
                                   stdout=subprocess.DEVNULL, check=True)
                    audio, sr = sf.read(wav)
                    wav.unlink()
                    if audio.ndim != 1 or not np.any(audio):
                        raise ValueError(f'请核对原版媒体格式或静音 {h}')
                    # 10 ms 帧，末帧按实际样本数计算。仅估计发声占用时间。
                    active = active_samples(audio, sr)
                    rows[h] = (sr, len(audio), int(active))
    if rows.keys() != wanted:
        raise ValueError(f'缺少媒体 {wanted - rows.keys()}')
    out = csv.writer(sys.stdout, lineterminator='\n')
    out.writerow(['hash', 'sample_rate', 'total_samples', 'active_samples'])
    for hashes in mapping.values():
        for h in hashes:
            out.writerow([h, *rows[int(h)]])


if __name__ == '__main__':
    measure()
