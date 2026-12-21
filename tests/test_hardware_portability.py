import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from model_radar import plugin_cli, settings
from model_radar.config import load_config


class HardwareTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.data = Path(scratch.name)
        self.conf = load_config()

    def cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = plugin_cli.run(['hardware', *args], self.data)
        return code, out.getvalue()

    def test_kind_defaults_follow_the_origin_of_the_size(self):
        s = settings.defaults(self.conf)
        s['boxes']['mine'] = dict(label='My machine', usable_gb=16, weights_gb=12)
        self.assertEqual(settings.validate(s, self.conf), [])
        boxes = settings.effective(self.conf, s)['radar']['boxes']
        self.assertEqual({k: v.get('kind') for k, v in boxes.items()},
                         dict.fromkeys(self.conf['radar']['boxes'], 'nvidia') | {'mine': 'other'})
        self.assertNotIn('kind', s['boxes']['mine'])

    def test_cli_sets_kind_displays_it_and_refuses_unknown_kind(self):
        code, text = self.cli('set', 'mine', 'label=My Mac', 'usable=16', 'weights=12', 'kind=apple')
        self.assertEqual(code, 0, text)
        self.assertIn('apple', next(line for line in self.cli('list')[1].splitlines() if 'My Mac' in line))
        code, text = self.cli('set', 'mine', 'kind=quantum')
        self.assertEqual(code, 2, text)
        self.assertIn('boxes.mine.kind: must be one of nvidia, apple, cpu, other', text)
        self.assertIn('apple', self.cli('list')[1])
