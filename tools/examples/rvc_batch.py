"""适用于提供 infer.cli 的 RVC 版本。配置从当前进程的环境变量读取。"""
import os
from pathlib import Path
import subprocess


def convert(jobs):
    if jobs[0]['ref_audio']:
        raise ValueError('本示例用已训练的模型和索引指定音色，不支持 --ref-audio')
    paths = {}
    for key in ('PBZ_RVC_ROOT', 'PBZ_RVC_PYTHON', 'PBZ_RVC_MODEL', 'PBZ_RVC_INDEX'):
        value = os.environ.get(key)
        if not value or not Path(value).is_absolute() or not Path(value).exists():
            raise ValueError(f'请在 env.ps1 设置 {key} 的完整路径')
        paths[key] = Path(value)
    root = paths['PBZ_RVC_ROOT']
    if not (root / 'infer/cli.py').is_file():
        raise ValueError('请核实 RVC 版本是否提供 infer.cli')
    # 每批只加载一次模型。临时目录中只包含本次选中的事件和槽位。
    src = jobs[0]['source'].parents[1]
    out = jobs[0]['output'].parents[1]
    subprocess.run([paths['PBZ_RVC_PYTHON'], '-B', '-m', 'infer.cli', '--model', paths['PBZ_RVC_MODEL'],
                    '--index', paths['PBZ_RVC_INDEX'], '--input', src, '--output', out,
                    '--pitch', '0', '--f0-method', 'rmvpe', '--recursive'],
                   cwd=root, env=dict(os.environ, PYTHONPATH=str(root)), check=True)
