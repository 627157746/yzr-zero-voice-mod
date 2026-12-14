"""内置 TTS 离线测试。替换网络入口，真实读写临时 WAV，保留原始项目数据。"""
from contextlib import redirect_stdout
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, call, patch

import requests
import soundfile as sf

from tools import battle_tts_gen as battle, generate_plot_voice as plot


def response(status, content=b'', retry=None):
    result = requests.Response()
    result.status_code = status
    result._content = content
    if retry is not None:
        result.headers['Retry-After'] = retry
    return result


class TtsErrors(unittest.TestCase):
    def setUp(self):
        scratch = Path(__file__).resolve().parents[1] / '.tmp'
        scratch.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.audio = self.root / 'short.wav'
        sf.write(self.audio, [0.1, -0.1] * 240, 48000)
        self.predict = Mock()
        gradio = Mock()
        gradio.Client.return_value.predict = self.predict
        self.enterContext(patch.dict(sys.modules, gradio_client=gradio))
        self.post = self.enterContext(patch('requests.post'))
        self.sleep = self.enterContext(patch('tools.tts_backend.time.sleep'))
        self.enterContext(patch.object(plot, 'ROOT', self.root))
        self.enterContext(patch.object(battle, 'ROOT', self.root))
        self.plot_dir = self.root / 'voice_bank/test/plot/zh'
        self.battle_dir = self.root / 'work/test/battle_tts/ha' / battle.EXPRESSIONS['ha'][3]

    def run_batch(self, tool, *options, fail=True):
        args = ['tts', '--character', 'test']
        if tool is plot:
            args.extend(['--lang', 'zh', '--end-id', '3'])
        else:
            args.extend(['--expr', 'ha', '--takes', '3'])
        if 'fishaudio' in options:
            args.extend(['--api-key', 'test', '--reference-id', 'test'])
        else:
            args.extend(['--ref-audio', str(self.audio)])
        log = io.StringIO()
        with patch.object(sys, 'argv', [*args, *options]), redirect_stdout(log):
            if fail:
                with self.assertRaises(SystemExit) as exit_code:
                    tool.main()
                self.assertNotEqual(exit_code.exception.code, 0)
            else:
                tool.main()
        self.assertFalse(list((self.root / '.tmp').iterdir()))
        return log.getvalue()

    def test_fish_stops_on_error_without_replaying_or_leaking(self):
        for error in (response(401), response(403), response(503), response(200, b'bad'),
                      response(200, self.audio.read_bytes()[:460]),
                      requests.Timeout('sensitive'), requests.ConnectionError('sensitive')):
            with self.subTest(error=type(error).__name__):
                self.post.reset_mock()
                self.post.side_effect = [error]
                log = self.run_batch(plot, '--backend', 'fishaudio')
                self.assertNotIn('sensitive', log)
                self.post.assert_called_once()
                self.sleep.assert_not_called()
                self.assertFalse(list(self.plot_dir.glob('*.wav')))

    def test_fish_retries_only_current_event_and_resumes(self):
        ok = response(200, self.audio.read_bytes())
        self.post.side_effect = [response(429, retry='3'), ok, response(401)]
        self.assertIn('401', self.run_batch(plot, '--backend', 'fishaudio'))
        self.sleep.assert_called_once_with(3)
        attempts = [entry.kwargs['json']['text'] for entry in self.post.call_args_list]
        self.assertEqual(attempts[0], attempts[1])
        self.assertNotEqual(attempts[1], attempts[2])
        saved, = self.plot_dir.glob('*.wav')
        stamp = saved.stat().st_mtime_ns
        self.post.side_effect = [ok, ok]
        self.run_batch(plot, '--backend', 'fishaudio', fail=False)
        self.assertEqual(saved.stat().st_mtime_ns, stamp)
        self.assertEqual(self.post.call_count, 5)
        self.assertEqual(len(list(self.plot_dir.glob('*.wav'))), 3)

    def test_fish_backoff_is_bounded(self):
        self.post.return_value = response(429)
        self.assertIn('429', self.run_batch(plot, '--backend', 'fishaudio'))
        self.assertEqual(self.post.call_count, 3)
        self.assertEqual(self.sleep.call_args_list, [call(2), call(4)])
        self.post.reset_mock()
        self.sleep.reset_mock()
        self.post.return_value = response(429, retry='120')
        self.run_batch(plot, '--backend', 'fishaudio')
        self.post.assert_called_once()
        self.sleep.assert_not_called()

    def test_voxcpm_stops_both_batches_and_keeps_completed_wav(self):
        for tool, folder in ((plot, self.plot_dir), (battle, self.battle_dir)):
            with self.subTest(tool=tool.__name__):
                self.predict.reset_mock()
                self.predict.side_effect = [(str(self.audio), 42), RuntimeError('sensitive')]
                log = self.run_batch(tool)
                self.assertIn('VoxCPM', log)
                self.assertNotIn('sensitive', log)
                self.assertEqual(self.predict.call_count, 2)
                saved, = folder.glob('*.wav')
                self.assertEqual(saved.read_bytes(), self.audio.read_bytes())
                self.sleep.assert_not_called()

    def test_battle_skips_short_wav_and_preserves_invalid_existing_file(self):
        self.battle_dir.mkdir(parents=True)
        valid = self.battle_dir / 'ha_01.wav'
        valid.write_bytes(self.audio.read_bytes())
        invalid = self.battle_dir / 'ha_02.wav'
        invalid.write_bytes(b'bad')
        self.assertIn('跳过', self.run_batch(battle))
        self.assertEqual(invalid.read_bytes(), b'bad')
        self.predict.assert_not_called()

    def test_truncated_plot_wav_prevents_resume_without_overwriting(self):
        self.post.side_effect = [response(200, self.audio.read_bytes()), response(401)]
        self.run_batch(plot, '--backend', 'fishaudio')
        saved, = self.plot_dir.glob('*.wav')
        partial = saved.read_bytes()[:460]
        saved.write_bytes(partial)
        self.post.reset_mock()
        self.assertIn('长度', self.run_batch(plot, '--backend', 'fishaudio'))
        self.assertEqual(saved.read_bytes(), partial)
        self.post.assert_not_called()

    def test_battle_rate_limit_preserves_seed_and_rejects_invalid_audio(self):
        bad = self.root / 'bad.wav'
        bad.write_bytes(b'bad')
        self.predict.side_effect = [requests.HTTPError(response=response(429)), str(bad)]
        self.run_batch(battle)
        self.assertEqual([x.kwargs['seed_value'] for x in self.predict.call_args_list], [1000, 1000])
        self.sleep.assert_called_once_with(2)
        self.assertFalse(list(self.battle_dir.glob('*.wav')))
