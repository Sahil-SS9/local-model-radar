import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from model_radar import plugin_cli, settings
from model_radar.config import load_config
from model_radar.sort import classify_model
from tests.test_sort import model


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

    def profile(self, *kinds):
        s = settings.defaults(self.conf)
        s['machines'] = {m['id']: {'removed': True} for m in self.conf['slots']}
        for kind in kinds:
            s['boxes'][kind] = dict(label=f'My {kind}', kind=kind, usable_gb=16, weights_gb=6)
            s['machines'][f'{kind}-machine'] = dict(label=f'My {kind} machine', box=kind, modality='llm')
        return settings.effective(self.conf, s)

    def grade(self, kinds, name='Example-4B', tags=(), **kwargs):
        eff = self.profile(*kinds)
        item = model(id=f'fixture/{name}', params=4_000_000_000, likes=700, tags=list(tags))
        return classify_model(item, eff['radar'], eff['slots'], eff['watch'], **kwargs)

    def test_mlx_is_only_suggested_for_apple(self):
        for kinds in [('apple',), ('nvidia', 'apple', 'cpu', 'other')]:
            with self.subTest(kinds=kinds):
                result = self.grade(kinds, 'Example-4B-MLX', ['mlx'])
                self.assertEqual(result['disposition'], 'test')
                self.assertEqual(result['slots'], ['apple-machine'])
                self.assertEqual(list(result['fit']), ['apple'])
        result = self.grade(('nvidia',), 'Example-4B-MLX', ['mlx'])
        self.assertEqual(result['disposition'], 'ignore')
        self.assertIn('MLX builds run on Apple silicon; none of your machines is one', result['reasons'])

    def test_other_restricted_formats_are_routed_by_kind(self):
        for name, kinds in {'ONNX': ['cpu'], 'OpenVINO': ['cpu'], 'CoreML': ['apple'],
                            'bitsandbytes': []}.items():
            with self.subTest(name=name):
                for profile in [('apple', 'cpu', 'nvidia', 'other'), ('nvidia', 'other')]:
                    result = self.grade(profile, f'Example-4B-{name}', [name.lower()])
                    expected = [f'{kind}-machine' for kind in kinds if kind in profile]
                    self.assertEqual(result['slots'], expected)
                    self.assertEqual(result['disposition'], 'test' if expected else 'ignore')
                    if not expected:
                        self.assertIn(name, ' '.join(result['reasons']))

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
