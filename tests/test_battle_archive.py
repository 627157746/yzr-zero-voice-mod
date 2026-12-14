"""用隔离的战斗任务表验证预览、补缺和回滚。"""
import csv
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import soundfile as sf

from tools.battle_archive import publish

ROOT = Path(__file__).resolve().parents[1]


class BattleArchive(unittest.TestCase):
    def setUp(self):
        (ROOT / '.tmp').mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=ROOT / '.tmp')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for pattern in ('tools/*.py', 'voice_bank/_template/battle_*.csv', 'work/metadata/offsets/*.csv',
                        'work/metadata/battle_hash_map.json', 'work/metadata/events/*.json'):
            for path in ROOT.glob(pattern):
                dest = self.root / path.relative_to(ROOT)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, dest)
        self.event = 'SFX_Combat_Vo_Hun_Break'
        self.work = self.root / 'work/test'
        self.bank = self.root / 'voice_bank/test/battle' / self.event
        self.cli('battle_tasks', '--event', self.event, '--tts', 'zh')
        self.table, = self.work.rglob('tasks.csv')
        with self.table.open(encoding='utf-8-sig', newline='') as f:
            self.rows = list(csv.DictReader(f))
        self.assertTrue(all(row['candidate'] == '' for row in self.rows))
        name = json.loads(self.table.with_name('tts_zh.json').read_text(encoding='utf8'))[0]['name']
        self.tts = self.work / 'battle_tts' / name / self.event / f'{name}_01.wav'
        self.vc = self.work / 'battle_vc/batch_test/battle' / self.event / '001.wav'
        self.tts.parent.mkdir(parents=True)
        self.vc.parent.mkdir(parents=True)
        sf.write(self.tts, np.repeat([-.25, 0.], 4800), 48000)
        sf.write(self.vc, np.full((4000, 2), .125), 40000, subtype='PCM_24')

    def cli(self, name, *args, ok=True):
        result = subprocess.run([sys.executable, '-B', f'tools/{name}.py', '--character', 'test', *args],
                                cwd=self.root, capture_output=True, env=dict(os.environ, PYTHONUTF8='1'),
                                encoding='utf8', timeout=30)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result.stdout if ok else result.stderr

    def save(self, rows):
        with self.table.open('w', encoding='utf-8-sig', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=rows[0])
            writer.writeheader()
            writer.writerows(rows)

    def test_preview_write_and_no_overwrite(self):
        self.rows[0]['candidate'] = self.tts.relative_to(self.root)
        self.rows[1]['candidate'] = self.vc
        self.save(self.rows)
        sources = [p.read_bytes() for p in (self.tts, self.vc)]
        before = set(self.root.rglob('*'))
        output = self.cli('battle_archive', '--tasks', self.table)
        self.assertEqual(before, set(self.root.rglob('*')))
        self.assertIn('发声 0.10000s / 原版', output)
        self.assertIn('总长 0.20000s / 原版', output)
        self.assertIn('预览 2 条', output)
        self.cli('battle_archive', '--tasks', self.table, '--write')
        self.assertEqual(sources, [p.read_bytes() for p in (self.tts, self.vc)])
        paths = sorted(self.bank.iterdir())
        self.assertEqual([p.name for p in paths], ['000.wav', '001.wav'])
        for path, length in zip(paths, [9600, 4800]):
            info = sf.info(path)
            self.assertEqual((info.samplerate, info.channels, info.subtype, info.frames), (48000, 1, 'PCM_16', length))
        before = [(p.read_bytes(), p.stat().st_mtime_ns) for p in paths]
        self.assertIn('仅允许补缺', self.cli('battle_archive', '--tasks', self.table, '--write', ok=False))
        self.assertEqual(before, [(p.read_bytes(), p.stat().st_mtime_ns) for p in paths])

    def test_invalid_selection_never_publishes_first_clip(self):
        first = dict(self.rows[0], candidate=self.tts)
        second = dict(self.rows[1], candidate=self.vc)
        silent = self.root / '静音.wav'
        sf.write(silent, np.zeros(2048), 48000)
        bad = self.root / 'bad.wav'
        bad.write_bytes(b'bad')
        for rows, error in [
            (self.rows, '未选择'),
            ([first, first], '重复选择'),
            ([first, dict(second, hash='0')], '映射'),
            ([first, dict(second, target='../bad.wav')], '映射'),
            ([first, dict(second, active_sec='0')], '映射'),
            ([first, dict(second, candidate=self.tts)], 'TTS 候选编号'),
            ([dict(first, candidate=self.vc)], '换声候选编号'),
            ([first, dict(second, candidate=silent)], '没有有效发声'),
            ([first, dict(second, candidate=bad)], '有效 WAV'),
        ]:
            with self.subTest(error=error):
                self.save(rows)
                self.assertIn(error, self.cli('battle_archive', '--tasks', self.table, '--write', ok=False))
                self.assertFalse(self.bank.exists())
                self.assertEqual(list((self.root / '.tmp').iterdir()), [])

    def test_conflict_at_publish_rolls_back_only_this_batch(self):
        other = self.root / 'other.wav'
        other.write_bytes(b'keep')
        with self.assertRaises(FileExistsError):
            publish([(self.tts, self.bank / '000.wav'), (self.vc, other)])
        self.assertFalse(self.bank.parent.exists())
        self.assertEqual(other.read_bytes(), b'keep')
        self.assertTrue(self.tts.is_file() and self.vc.is_file())
