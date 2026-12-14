"""离线回归测试。使用临时工程和真实台词表，不写入角色音色库。"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import soundfile as sf

from tools import check_release

ROOT = Path(__file__).resolve().parents[1]


class PublicWorkflow(unittest.TestCase):
    def setUp(self):
        scratch = ROOT / '.tmp'
        scratch.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for filename in ['tools/generate_plot_voice.py', 'tools/battle_tts_gen.py', 'tools/voice_adapter.py',
                         'tools/build_guard.py', 'tools/tts_backend.py', 'voice_bank/_template/plot_manifest.json']:
            dest = self.root / filename
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / filename, dest)
        manifest = self.root / 'voice_bank/_template/plot_manifest.json'
        self.events = {row['id']: row for row in json.loads(manifest.read_text(encoding='utf-8'))}

    def generate(self, event, *args, lang='zh'):
        env = dict(os.environ, FISH_AUDIO_API_KEY='', FISH_AUDIO_REF_ID='', PYTHONUTF8='1')
        return subprocess.run([sys.executable, '-B', 'tools/generate_plot_voice.py', '--character', 'test',
                               '--lang', lang, '--start-id', str(event), '--end-id', str(event), *args],
                              cwd=self.root, env=env, capture_output=True, encoding='utf-8', timeout=30)

    def test_silent_and_resume(self):
        result = self.generate(29)
        self.assertEqual(result.returncode, 0, result.stderr)
        event = self.events[29]
        path = self.root / 'voice_bank/test/plot/zh' / (event['event_name'] + '.wav')
        audio, rate = sf.read(path, dtype='int16')
        self.assertEqual((rate, audio.ndim, sf.info(path).subtype), (48000, 1, 'PCM_16'))
        self.assertEqual(len(audio), round(rate * event['target_duration_sec']))
        self.assertFalse(audio.any())
        stamp = path.stat().st_mtime_ns
        result = self.generate(29, '--skip-existing')
        self.assertEqual(result.returncode, 0)
        self.assertIn('跳过: 1', result.stdout)
        self.assertEqual(stamp, path.stat().st_mtime_ns)

    def test_missing_translation_and_long_track(self):
        for event, reason in [(207, '缺少日文翻译'), (171, '长轨含对白')]:
            with self.subTest(event=event):
                result = self.generate(event, lang='ja')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(reason, result.stdout)
                self.assertIn(self.events[event]['event_name'], result.stderr)
        self.assertFalse(list(self.root.rglob('*.wav')))

    def test_translation_and_missing_voice(self):
        path = self.root / 'translations.json'
        path.write_text(json.dumps({self.events[207]['event_name']: 'テスト'}), encoding='utf-8-sig')
        result = self.generate(207, '--ja-translations', str(path), '--backend', 'fishaudio', lang='ja')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('参考音色 ID', result.stderr)
        self.assertNotEqual(self.generate(0).returncode, 0)

    def test_invalid_existing_file_is_preserved(self):
        dest = self.root / 'voice_bank/test/plot/zh' / (self.events[1]['event_name'] + '.wav')
        dest.parent.mkdir(parents=True)
        dest.write_bytes(b'invalid')
        result = self.generate(1)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('FFprobe', result.stdout)
        self.assertEqual(dest.read_bytes(), b'invalid')

    def test_release_filter(self):
        sample = self.root / 'sample.txt'
        for contents in [b'RIFF' + bytes(40), b'api_key=' + b'x' * 32, b'C' + b':/local/private']:
            sample.write_bytes(contents)
            self.assertTrue(check_release.inspect(sample.relative_to(ROOT).as_posix(), None))
        for name in ['sample.WAV', 'voice_bank/user/data.json', 'env.ps1', 'game.pak', 'voice.pth']:
            self.assertIn('素材', check_release.inspect(name, None))

    def test_custom_voice(self):
        script = self.root / '自定义 工具.py'
        script.write_text('''
import json, soundfile
def generate(request, output):
    with open('calls.jsonl', 'a', encoding='utf8') as f:
        print(json.dumps(request), file=f)
    soundfile.write(output, [0.1, -0.1] * 1200, 48000)
''', encoding='utf8')
        options = ['--backend', 'custom', '--adapter', str(script)]
        for _ in range(2):
            result = self.generate(1, *options, lang='ja')
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        result = subprocess.run([sys.executable, '-B', 'tools/battle_tts_gen.py', *options,
                                 '--character', 'test', '--lang', 'zh', '--text', '哈！', '--name', 'ha',
                                 '--style', '短促', '--takes', '2'], cwd=self.root, timeout=30,
                                capture_output=True, encoding='utf8')
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        calls = [json.loads(line) for line in (self.root / 'calls.jsonl').read_text().splitlines()]
        self.assertEqual([x['kind'] for x in calls], ['plot', 'battle', 'battle'])
        self.assertEqual(calls[0]['text'], self.events[1]['ja_text'])
        self.assertEqual(calls[0]['target_duration_sec'], self.events[1]['target_duration_sec'])
        self.assertEqual([x['seed'] for x in calls[1:]], [1000, 1001])
        self.assertEqual(calls[1]['style'], '短促')
        self.assertEqual(len(list(self.root.rglob('*.wav'))), 3)

    def test_custom_voice_rejects_bad_output(self):
        script = self.root / 'adapter.py'
        for body in ['pass', 'output.write_bytes(b"bad")', 'raise RuntimeError("failed")']:
            script.write_text(f'def generate(request, output): {body}', encoding='utf8')
            result = self.generate(1, '--backend', 'custom', '--adapter', str(script))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('自定义语音工具失败', result.stdout)
        self.assertFalse(list(self.root.rglob('*.wav')))
