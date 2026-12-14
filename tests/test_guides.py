"""离线核对公开文档、CLI 参数和游戏事件，不执行教程命令。"""
import ast
import json
from pathlib import Path
import re
import subprocess
import unittest
from urllib.parse import unquote

from tools import build_guard, check_release

ROOT = build_guard.ROOT


def options(path):
    tree = ast.parse(path.read_text(encoding='utf-8-sig'))
    return {arg.value for call in ast.walk(tree) if isinstance(call, ast.Call)
            and getattr(call.func, 'attr', '') == 'add_argument'
            for arg in call.args if isinstance(arg, ast.Constant)}


class Guides(unittest.TestCase):
    def test_links_and_examples(self):
        docs = {ROOT / name: (ROOT / name).read_text(encoding='utf-8-sig')
                for name in check_release.entries(False) if name.endswith('.md')}
        code = re.compile(r'^```([^\n]*)\n(.*?)^```', re.M | re.S)
        blocks = []
        for path, text in docs.items():
            for dest in re.findall(r'\]\(([^)\n]+)\)', code.sub('', text)):
                if dest.startswith(('https://', 'http://')):
                    continue
                name, _, anchor = unquote(dest).partition('#')
                target = (path.parent / name).resolve() if name else path
                self.assertTrue(target.is_relative_to(ROOT) and target.exists(), (path, dest))
                if anchor and target in docs:
                    headings = re.findall(r'^#+\s+(.+)$', code.sub('', docs[target]), re.M)
                    ids = {re.sub(r'[^\w -]', '', h.lower()).replace(' ', '-') for h in headings}
                    self.assertIn(anchor, ids, (path, dest))
            for lang, body in code.findall(text):
                if lang.strip().lower() not in ('powershell', 'pwsh'):
                    continue
                blocks.append(body)
                for script, args in re.findall(r'(?m)^\s*&\s+\$PbzPython\s+(tools/[\w/]+\.py)(.*)$', body):
                    allowed = options(ROOT / script)
                    if script == 'tools/battle_vc.py':
                        allowed.update(options(ROOT / 'tools/battle_tasks.py'))
                    for flag in re.findall(r'--[\w-]+', args.split('#')[0]):
                        self.assertIn(flag, allowed, (path, script, flag))
        self.assertTrue(blocks)
        parser = '''
        $blocks = [Console]::In.ReadToEnd() | ConvertFrom-Json
        foreach ($block in $blocks) {
            $issues = $null
            $null = [System.Management.Automation.Language.Parser]::ParseInput($block,[ref]$null,[ref]$issues)
            if ($issues) { throw "$block $issues" }
        }
        '''
        subprocess.run(['pwsh', '-NoProfile', '-NonInteractive', '-Command', parser],
                       input=json.dumps(blocks), text=True, check=True, timeout=30)

    def test_metadata(self):
        events = list((ROOT / 'work/metadata/events').glob('*.json'))
        self.assertEqual(len(events), 42)
        for path in events:
            event = json.loads(path.read_text(encoding='utf8'))[0]
            h = 2166136261
            for b in event['Name'].lower().encode():
                h = (h * 16777619 & 0xffffffff) ^ b
            self.assertEqual(h, event['EventCookedData']['EventId'], path)
        master = json.loads((ROOT / 'work/metadata/master_manifest_837.json').read_text(encoding='utf8'))
        template = json.loads((ROOT / 'voice_bank/_template/plot_manifest.json').read_text(encoding='utf8'))
        self.assertEqual(len(master), 837)
        self.assertEqual(len(template), 837)
        self.assertEqual(len({r['name'] for r in master}), 837)
        self.assertEqual({r['name'] for r in master}, {r['event_name'] for r in template})
