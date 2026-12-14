"""仅在 .tmp 的一次性工作目录内验证打包边界。"""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import soundfile as sf

from tools import build_guard as guard, build_plot_mod

ROOT = guard.ROOT


class BuildGuardTests(unittest.TestCase):
    def setUp(self):
        (ROOT / '.tmp').mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=ROOT / '.tmp')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / '.tmp').mkdir()
        change = patch.object(guard, 'ROOT', self.root)
        change.start()
        self.addCleanup(change.stop)
        meta = Path('work/metadata/battle_hash_map.json')
        (self.root / meta).parent.mkdir(parents=True)
        shutil.copyfile(ROOT / meta, self.root / meta)
        self.wem = self.root / 'work/test/battle/wem'
        self.wem.mkdir(parents=True)

    def test_one_wem_blocks_capacity_and_combined(self):
        h = next(iter(guard.battle_map().values()))[0]
        (self.wem / f'{h}.wem').write_bytes(b'RIFF\x06\0\0\0WAVE00')
        result = subprocess.run([sys.executable, '-B', 'tools/auto_fit_wems.py', '--wem-dir', self.wem],
                                cwd=ROOT, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'269', result.stderr)
        with self.assertRaisesRegex(ValueError, '269'):
            build_plot_mod.load_battle_wems('test')

    def test_replaced_source_or_wem_fails_even_with_same_length(self):
        bank = self.root / 'voice_bank/test/battle'
        for event, group in guard.battle_map().items():
            (bank / event).mkdir(parents=True)
            for i, slot in enumerate(group):
                wav = bank / event / f'{i:03}.wav'
                wav.write_bytes(b'old')
                wem = self.wem / f'{slot}.wem'
                wem.write_bytes(b'RIFF\x06\0\0\0WAVE00')
        (self.wem.parent / 'battle_sha256.json').write_text(json.dumps(guard.battle_receipt(bank, self.wem)))
        self.assertEqual(len(guard.verified_battle('test')), 269)
        wav.write_bytes(b'new')
        with self.assertRaises(ValueError):
            guard.verified_battle('test')
        wav.write_bytes(b'old')
        wem.write_bytes(b'RIFF\x06\0\0\0WAVE01')
        with self.assertRaises(ValueError):
            guard.verified_battle('test')
        (self.wem / '01.wem').write_bytes(wem.read_bytes())
        with self.assertRaises(ValueError):
            guard.battle_files(self.wem)

    def test_invalid_release_and_rollback(self):
        original = self.root / 'release'
        original.mkdir()
        (original / 'pack.pak').write_bytes(b'original')
        new = self.root / 'new'
        new.mkdir()
        with self.assertRaises(ValueError):
            guard.verify_package(new, 'pack', {}, self.root)
        with self.assertRaises(OSError):
            guard.publish([(new, original), (self.root / 'missing', self.root / 'work')])
        self.assertEqual((original / 'pack.pak').read_bytes(), b'original')
        self.assertTrue((self.root / 'work/metadata/battle_hash_map.json').is_file())
        (original / 'notes.txt').write_text('keep')
        with self.assertRaises(ValueError):
            guard.release_change(new, original, 'pack')

    def test_cutscene_preserves_foreign_and_modified_outputs(self):
        from tools import build_cutscene_voice as cut
        folder = self.root / 'cutscene_wem'
        folder.mkdir()
        report = self.root / 'cutscene_report.json'
        path = folder / '1.wem'
        path.write_bytes(b'old')
        def check():
            cut.check_destination(folder, report, 'test', 'zh')
        with self.assertRaises(ValueError):
            check()
        report.write_text(json.dumps({'character':'test', 'lang':'zh',
                                     'slices':[{'hash':1, 'sha256':guard.sha(path)}]}))
        check()
        new = self.root / 'ready'
        new.mkdir()
        with self.assertRaises(OSError):
            guard.publish([(new, folder), (self.root / 'missing', report)])
        check()
        self.assertEqual(path.read_bytes(), b'old')
        path.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            check()

    def test_reserved_character_names(self):
        for name in ['_REFS','_template','metadata','orig_battle','..','dir/name','a:b','a.', 'a[1]']:
            with self.subTest(name=name), self.assertRaises(ValueError):
                guard.check_character(name)

    def test_wavex_normalize_and_boost(self):
        path = self.root / 'wav/event/000.wav'
        path.parent.mkdir(parents=True)
        sf.write(path, [.15, -.15] * 2400, 48000, format='WAVEX', subtype='PCM_16')
        for tool in ['normalize_sr', 'boost_loudness']:
            subprocess.run([sys.executable, '-B', f'tools/{tool}.py', '--dir', path.parent.parent],
                           check=True, cwd=ROOT, stdout=subprocess.PIPE)
        info = sf.info(path)
        self.assertEqual((info.format, info.subtype, info.channels, info.samplerate, info.frames),
                         ('WAV', 'PCM_16', 1, 48000, 4800))
