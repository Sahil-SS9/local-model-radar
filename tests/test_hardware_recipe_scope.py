"""Phase 8 fixtures: exercise the real collectors and the offline run that calls them."""
import inspect
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from model_radar import recipes, settings
from model_radar.config import load_config
from model_radar.ledger import Ledger
from model_radar.pipeline import run_once
from tests.test_pipeline import NOW, make_fetch

FIXTURE = Path(__file__).with_name('fixtures') / 'phase8-recipes-base.json'
MATCH = {'my-4090': {'match': ['rtx 4090', '4090']}}


def payloads(cards):
    return {
        'rigbase': {'builds': [
            {'slug': str(i), 'title': 'Example 4B benchmark', 'gpus': card,
             'results': [{'model': 'Example 4B', 'engine': 'llama.cpp', 'tps': 42, 'quant': 'Q4_K_M'}]}
            for i, card in enumerate(cards)
        ]},
        'github': {'items': [
            {'name': f'example-4b-{i}', 'full_name': f'fixture/example-4b-{i}',
             'description': f'Example 4B running llama.cpp on {card}'} for i, card in enumerate(cards)
        ]},
    }


def offline_run(conf, fetch):
    with tempfile.TemporaryDirectory() as root, closing(Ledger(Path(root) / 'ledger.db')) as ledger:
        return run_once(conf, ledger, fetch, NOW, Path(root) / 'reports', bench_records=[])


def shipped_fetch():
    fetch = make_fetch()
    fields = payloads(['RTX 3090', 'RTX 4090', 'RTX 5090'])
    fetch.json_routes.update({'getrigbase.com': fields['rigbase'], '/search/repositories': fields['github'],
                              'forums.developer.nvidia.com': {'topic_list': {'topics': []}}})
    fetch.text_routes.update({'sparkbench.dev': '', 'gpuwerk.com': ''})
    return fetch


def capture_base():
    """Run under 657d47e to (re)generate the pinned request list and source rows."""
    fields = payloads(['RTX 3090', 'RTX 4090', 'RTX 5090'])
    conf = load_config()
    fetch = shipped_fetch()
    offline_run(settings.effective(conf, settings.defaults(conf)), fetch)
    return {'requests': fetch.calls, 'rigbase': recipes.rigbase(fields['rigbase']),
            'github': recipes.github_repos(fields['github'])}


def read_rows(read, payload, boxes):
    # The positive test must exercise the parser, not fail because the base has no optional argument.
    return read(payload, boxes) if 'hardware' in inspect.signature(read).parameters else read(payload)


class HardwareRecipeTests(unittest.TestCase):
    def test_near_matches_are_not_evidence_from_either_collector(self):
        fields = payloads(['2x RTX 4090', 'RTX 4090 x2', 'dual NVIDIA GeForce RTX 4090',
                           'RTX 4080', 'RTX 5090', 'RTX 4090 Laptop GPU', 'mobile RTX 4090',
                           'RTX 4090D', 'RTX 4090 D', 'RTX 40900', 'RTX 4090 and RTX 5090',
                           'RTX 4090 + RTX 4090', '2 4090', 'RTX4090+4090', 'RTX 4090 with TP=2'])
        self.assertEqual(read_rows(recipes.rigbase, fields['rigbase'], MATCH), [])
        self.assertEqual(read_rows(recipes.github_repos, fields['github'], MATCH), [])

    def test_custom_match_is_opt_in_exact_and_not_limited_to_nvidia(self):
        fields = payloads(['a single RTX-4090', 'Apple M2 Max', 'AMD Ryzen 7840U', 'RTX 3090'])
        boxes = MATCH | {'mac': {'kind': 'apple', 'match': ['m2 max']},
                         'laptop': {'kind': 'cpu', 'match': ['ryzen 7840u']}}
        for name, read in [('rigbase', recipes.rigbase), ('github', recipes.github_repos)]:
            with self.subTest(source=name):
                rows = read_rows(read, fields[name], boxes)
                self.assertEqual([r['boxes'] for r in rows], [['my-4090'], ['mac'], ['laptop'], ['rig_single']])
                self.assertTrue(all(r['fits_us'] for r in rows))
                self.assertEqual(rows[0]['measured'], name == 'rigbase')

    def test_shipped_rows_and_ordered_requests_equal_the_pinned_base(self):
        expected = json.loads(FIXTURE.read_text())
        self.assertEqual(capture_base(), expected)
        fields = payloads(['RTX 3090', 'RTX 4090', 'RTX 5090'])
        no_terms = {'local': {'kind': 'apple', 'match': []}}
        self.assertEqual(read_rows(recipes.rigbase, fields['rigbase'], no_terms), expected['rigbase'])
        self.assertEqual(read_rows(recipes.github_repos, fields['github'], no_terms), expected['github'])
        conf = load_config()
        s = settings.defaults(conf)
        s['boxes']['local'] = dict(label='Mac', kind='apple', usable_gb=16, weights_gb=12)
        fetch = shipped_fetch()
        offline_run(settings.effective(conf, s), fetch)
        self.assertEqual(fetch.calls, expected['requests'])

    def test_extra_searches_are_capped_and_recipe_reaches_matching_fit(self):
        from tests.test_hardware_portability import HardwareTests

        profile = HardwareTests()
        profile.conf = load_config()
        conf = profile.profile('nvidia')
        boxes = conf['radar']['boxes']
        boxes['nvidia'].update(MATCH['my-4090'])
        for key, term in [('mac', 'm2 max'), ('laptop', 'ryzen 7840u'), ('spare', 'rtx 5090')]:
            boxes[key] = {'match': [term], 'usable_gb': 16, 'weights_gb': 8}
        fields = payloads(['RTX 4090', 'RTX 3090'])
        fields['rigbase']['builds'][1]['results'][0]['model'] = 'Separate 8B'
        fetch = shipped_fetch()
        fetch.json_routes['getrigbase.com'] = fields['rigbase']
        fetch.json_routes['/api/models?author='] = []
        fetch.json_routes['author=Qwen&'] = [
            {'id': f'fixture/{name}', 'createdAt': '2026-12-16T00:00:00Z', 'pipeline_tag': 'text-generation',
             'likes': 700, 'safetensors': {'total': size}, 'tags': ['license:apache-2.0']}
            for name, size in [('Example-4B', 4_000_000_000), ('Separate-8B', 8_000_000_000)]
        ]
        run = offline_run(conf, fetch)
        calls = [parse_qs(urlsplit(u).query) for u in fetch.calls if '/search/repositories?' in u]
        self.assertEqual(len(calls), 6, calls)
        day = calls[0]['q'][0].split(' pushed:>=')[1]
        self.assertEqual(calls[3:], [{'q': [f'{term} in:name,description pushed:>={day}'], 'sort': ['stars'],
                                     'per_page': ['30']} for term in ('rtx 4090', 'm2 max', 'ryzen 7840u')])
        rows = {r['title']: r for r in run['tests'] + run['watch']}
        self.assertIn('recipe', rows['fixture/Example-4B']['fit']['nvidia'])
        self.assertIn('proven-fit', rows['fixture/Example-4B']['flags'])
        self.assertNotIn('proven-fit', rows['fixture/Separate-8B']['flags'])

    def test_settings_and_cli_validate_match_terms(self):
        from tests.test_hardware_portability import HardwareTests

        p = HardwareTests()
        p.setUp()
        self.addCleanup(p.doCleanups)
        code, text = p.cli('set', 'pc', 'label=Gaming PC', 'usable=24', 'weights=20', 'kind=nvidia',
                           'match=RTX 4090,4090')
        self.assertEqual(code, 0, text)
        self.assertIn('RTX 4090, 4090', p.cli('list')[1])
        code, text = p.cli('set', 'pc', 'match=RTX 4090 pushed:today')
        self.assertEqual(code, 2, text)
        self.assertIn('boxes.pc.match', text)
