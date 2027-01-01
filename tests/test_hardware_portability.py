import contextlib
import io
import json
import sys
from datetime import datetime, timezone
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'page'))
from model_radar import settings, surface, testing
from model_radar.config import load_config
from model_radar.sort import classify_model
from tests.helpers import run_cli
from tests.test_sort import model


class HardwareTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.data = Path(scratch.name)
        self.conf = load_config()

    def cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = run_cli(['hardware', *args], self.data)
            except SystemExit as exc:
                code = exc.code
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

    def test_your_own_machines_on_untouched_sizes_keep_the_original_format_rules(self):
        """Naming your machines is not new hardware: only adding or changing a size opts in to routing by kind."""
        s = settings.defaults(self.conf)
        s['machines'] = {m['id']: {'label': 'Mine ' + m['id']} for m in self.conf['slots']}
        eff = settings.effective(self.conf, s)
        for slot in eff['slots']:
            slot.pop('example', None)
        for box in eff['radar']['boxes'].values():
            box.pop('example', None)
        for item in (model(id='fixture/Voice-ONNX', pipeline_tag='text-to-speech', params=80_000_000, likes=700,
                           tags=['onnx']), model(id='fixture/Example-4B-MLX', params=4_000_000_000, tags=['mlx'])):
            with self.subTest(item=item['id']):
                want = classify_model(item, self.conf['radar'], self.conf['slots'], self.conf['watch'])
                got = classify_model(item, eff['radar'], eff['slots'], eff['watch'])
                self.assertEqual({k: got[k] for k in ('disposition', 'slots', 'fit', 'reasons')},
                                 {k: want[k] for k in ('disposition', 'slots', 'fit', 'reasons')})
        import build_data
        self.assertIsNone(build_data.custom_boxes(eff))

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

    def test_cpu_chooses_the_smallest_eligible_build_and_reports_no_speed(self):
        eff = self.profile('cpu', 'nvidia')
        eff['radar']['boxes']['cpu']['usable_gb'] = 8
        variants = {'has_gguf': True, 'variants': [
            {'label': 'Q6_K', 'gb': 4}, {'label': 'Q4_K_M', 'gb': 3}, {'label': 'Q2_K', 'gb': 1.5},
        ]}
        item = model(id='fixture/Example-4B-GGUF', params=4_000_000_000, likes=700)
        result = classify_model(item, eff['radar'], eff['slots'], eff['watch'], variants=variants,
                                proven={'example-4b': {'cpu': [{'bits': 6, 'tok_s': 99}]}})
        self.assertEqual(result['fit']['cpu'], 'Q4_K_M (3.0 GB) — fits, speed unknown')
        self.assertEqual(result['fit']['nvidia'], 'Q6_K (4.0 GB)')
        self.assertIn('fits, speed unknown', ' '.join(result['reasons']))
        self.assertNotIn('proven-fit', result['flags'])
        self.assertEqual(testing.fit_variant(result['fit']['cpu']), 'Q4_K_M')

        row = dict(result, title=item['id'])
        page = self.data / 'page'
        page.mkdir()
        (page / 'data.js').write_text('window.DATA = ' + json.dumps({
            'generated_at': datetime.now(timezone.utc).isoformat(), 'tests': [row], 'slots': eff['slots'],
        }) + ';')
        self.assertIn('fits, speed unknown', surface.model_detail(page, 'Example')['found'][0]['why'])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(run_cli(['status'], self.data), 0)
        self.assertIn('fits, speed unknown', out.getvalue())

    def test_cpu_does_not_fit_a_35b_model_in_8_gb(self):
        eff = self.profile('cpu')
        eff['radar']['boxes']['cpu']['usable_gb'] = 8
        item = model(id='fixture/Example-35B', params=35_000_000_000, likes=10)
        result = classify_model(item, eff['radar'], eff['slots'], eff['watch'])
        self.assertEqual((result['disposition'], result['slots'], result['fit']), ('ignore', [], {}))

    def test_presets_are_listed_and_adding_never_replaces_a_size_or_machine(self):
        code, text = self.cli('presets')
        self.assertEqual(code, 0, text)
        self.assertEqual([int(line.split()[0]) for line in text.splitlines()[1:]],
                         [8, 16, 24, 32, 48, 64, 128])
        original = settings.example_setup(self.profile())['boxes']
        code, text = self.cli('add', '16', 'kind=apple')
        self.assertEqual(code, 0, text)
        path = self.data / 'state' / 'settings.json'
        saved = settings.load(path, self.conf)
        self.assertEqual(saved['boxes']['16gb'], dict(label='16 GB', kind='apple', usable_gb=16, weights_gb=12))
        self.assertEqual(saved['machines'], {})
        self.assertEqual(settings.example_setup(settings.effective(self.conf, saved))['boxes'], original)
        code, text = self.cli('add', '16', 'kind=cpu')
        self.assertEqual(code, 2, text)
        self.assertIn('16gb already exists', text)
        self.assertEqual(settings.load(path, self.conf), saved)
        code, text = self.cli('add', '17')
        self.assertEqual(code, 2, text)
        self.assertIn('hardware presets', text)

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
