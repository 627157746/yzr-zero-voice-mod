"""用临时角色测试战斗槽位、批量生成与换声。"""
import csv
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]


class BattleTasks(unittest.TestCase):
    def setUp(self):
        (ROOT / '.tmp').mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=ROOT / '.tmp')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for pattern in ('tools/*.py', 'voice_bank/_template/battle_*.csv', 'work/metadata/offsets/*.csv',
                        'work/metadata/battle_hash_map.json', 'work/metadata/events/*.json'):
            for p in ROOT.glob(pattern):
                dest = self.root / p.relative_to(ROOT)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p, dest)
        self.mapping = json.loads((self.root / 'work/metadata/battle_hash_map.json').read_text(encoding='utf8'))
        self.event = 'SFX_Combat_Vo_Hun_Break'
        self.work = self.root / 'work/test'
        self.bank = self.root / 'voice_bank/test/battle' / self.event

    def cli(self, name, *args, ok=True):
        result = subprocess.run([sys.executable, '-B', f'tools/{name}.py', '--character', 'test', *args],
                                cwd=self.root, capture_output=True, env=dict(os.environ, PYTHONUTF8='1'),
                                encoding='utf8', timeout=30)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result.stdout

    def test_full_plan(self):
        self.cli('battle_tasks', '--tts', 'ja', '--all-routes')
        folder, = (self.work / 'battle_tasks').iterdir()
        with (folder / 'tasks.csv').open(encoding='utf-8-sig') as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 269)
        self.assertEqual(len({r['event'] for r in rows}), 35)
        jobs = json.loads((folder / 'tts_ja.json').read_text(encoding='utf8'))
        self.assertEqual([j['hash'] for j in jobs], [h for v in self.mapping.values() for h in v])
        for row, job in zip(rows, jobs):
            self.assertEqual(self.mapping[job['event']][job['slot']], job['hash'])
            self.assertIn(job['text'], row['ja'].split('|'))
            self.assertTrue(0 < job['active_sec'] <= job['total_sec'])
            self.assertGreater(job['capacity_bytes'], 0)

    def test_missing_and_ambiguous(self):
        self.bank.mkdir(parents=True)
        sf.write(self.bank / '001.wav', [0.1] * 2400, 48000)
        (self.bank / '002.wav').write_bytes(b'bad')
        self.cli('battle_tasks', '--tts', 'zh', '--event', self.event, ok=False)
        script, = self.work.rglob('tts_zh.json')
        slots = [j['slot'] for j in json.loads(script.read_text(encoding='utf8'))]
        self.assertEqual(slots, [0, *range(3, len(self.mapping[self.event]))])
        (self.bank / 'other.wav').touch()
        self.assertIn('待核对顺序', self.cli('battle_tasks', '--event', self.event, ok=False))
        self.cli('battle_tasks', '--slot', '0', ok=False)

    def test_timing_priority_and_filters(self):
        event = 'SFX_Combat_VO_Hun_ShouZhao_TangBlade'
        path = self.bank.parent / event / '001.wav'
        path.parent.mkdir(parents=True)
        sf.write(path, [.15] * 4800 + [0.] * 19200, 48000)
        self.cli('battle_tasks', '--sort', 'usage')
        plan, = self.work.rglob('tasks.csv')
        with plan.open(encoding='utf-8-sig') as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(rows[0]['static_refs'], '291')
        self.assertEqual(rows[0]['actual_duration_sec'], '')
        row, = [r for r in rows if r['hash'] == '2378200777']
        self.assertEqual(row['slot'], '1')
        self.assertIn('ShouZhao_LongBlade', row['shared_events'])
        self.assertAlmostEqual(float(row['max_duration_sec']), .30, delta=.005)
        self.assertEqual(float(row['actual_active_sec']), .1)
        self.assertAlmostEqual(float(row['duration_over_sec']), .2, delta=.005)
        self.cli('battle_tasks', '--hurt-only', '--min-duration', '0.5')
        selected, = set(self.work.rglob('tasks.csv')) - {plan}
        with selected.open(encoding='utf-8-sig') as f:
            subset = list(csv.DictReader(f))
        self.assertTrue(subset)
        for row in subset:
            self.assertIn('_Hurt', row['event'])
            self.assertGreaterEqual(min(float(row[k]) for k in ('total_sec', 'max_duration_sec')), .5)
        self.cli('battle_tasks', '--min-duration', 'nan', ok=False)

    def test_slice_shortfall_preserves_bank(self):
        plot = self.bank.parents[1] / 'plot/ja'
        plot.mkdir(parents=True)
        sf.write(plot / 'short.wav', [.125]*2400, 48000)
        self.bank.mkdir(parents=True)
        original = self.bank / '000.wav'
        original.write_bytes(b'preserve')
        args = ['--event', self.event, '--count', '1']
        self.cli('battle_slice_from_plot', *args, ok=False)
        self.cli('battle_slice_from_plot', *args, '--out-root', self.bank.parent, ok=False)
        self.assertEqual(original.read_bytes(), b'preserve')
        self.assertFalse(self.work.exists())

    def test_select_rejects_bad_batches_and_never_reuses_output(self):
        src, out = self.root / 'src', self.root / 'selected'
        src.mkdir()
        def select(pick, success):
            result = subprocess.run([sys.executable, '-B', 'tools/battle_tts_select.py', '--group', 'test',
                                     '--src', src, '--out', out, '--target', '0.2', '--pick', str(pick)],
                                    cwd=self.root, capture_output=True, timeout=20)
            self.assertEqual(result.returncode == 0, success, result.stderr)
        select(1, False)
        sf.write(src / 'silent.wav', [0.] * 12000, 48000)
        select(1, False)
        sf.write(src / 'good.wav', [.1] * 12000, 48000)
        select(2, False)
        self.assertFalse(out.exists())
        select(1, True)
        select(1, True)
        self.assertEqual(len(list(out.glob('batch_*/01.wav'))), 2)

    def test_tts_passes_slot(self):
        self.cli('battle_tasks', '--tts', 'zh', '--event', self.event, '--slot', '1')
        script, = self.work.rglob('tts_zh.json')
        adapter = self.root / 'tts.py'
        adapter.write_text('''
import json, soundfile
def generate(request, output):
    with open('request.json', 'w') as f:
        json.dump(request, f)
    soundfile.write(output, [0.1]*2400, 48000)
''', encoding='utf8')
        opts = ['--backend', 'custom', '--adapter', adapter, '--script', script, '--takes', '1']
        self.cli('battle_tts_gen', *opts)
        call = json.loads((self.root / 'request.json').read_text())
        self.assertEqual((call['lang'], call['hash']), ('zh', self.mapping[self.event][1]))
        self.assertIn('跳过', self.cli('battle_tts_gen', *opts))
        self.cli('battle_tts_gen', *opts, '--lang', 'ja', ok=False)
        self.cli('battle_tts_gen', *opts, '--event', self.event, ok=False)
        self.assertFalse(self.bank.exists())

    def test_conversion(self):
        src = self.root / 'input' / self.event
        src.mkdir(parents=True)
        for i in range(2):
            sf.write(src / f'{i:03d}.wav', [0.1, -0.1] * 2400, 40000)
        original = (src / '000.wav').read_bytes()
        adapter = self.root / 'vc.py'
        opts = ['--source', src.parent, '--adapter', adapter]
        self.cli('battle_vc', *opts, '--dry-run')
        self.assertFalse(self.work.exists())
        adapter.write_text('def convert(jobs): pass', encoding='utf8')
        self.cli('battle_vc', *opts, ok=False)
        self.assertFalse(self.work.exists())
        adapter.write_text('''
import shutil
def convert(jobs):
    for job in jobs:
        shutil.copyfile(job['source'], job['output'])
''', encoding='utf8')
        self.cli('battle_vc', *opts)
        clips = list(self.work.rglob('*.wav'))
        self.assertEqual(len(clips), 2)
        for path in clips:
            info = sf.info(path)
            self.assertEqual((info.samplerate, info.channels, info.subtype), (48000, 1, 'PCM_16'))
        self.assertEqual(original, (src / '000.wav').read_bytes())
        self.assertFalse(self.bank.exists())
