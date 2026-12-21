"""Offline daily fixtures for one-machine profiles, through collection, grading and publication."""
import json
import tempfile
import unittest
from pathlib import Path

from model_radar import cli, daily, settings, surface
from model_radar.config import load_config
from tests.test_hardware_recipe_scope import payloads, shipped_fetch
from tests.test_pipeline import NOW

PROFILES = {
    'apple': ('MacBook Pro 16 GB', 16, 12, 'Fixture-4B-MLX'),
    'cpu': ('CPU laptop 8 GB', 8, 6, 'Fixture-4B-GGUF'),
    'nvidia': ('RTX 4090 workstation', 24, 20, 'Fixture-4B-GGUF'),
}


def prepare(kind, state):
    label, usable, weights, _ = PROFILES[kind]
    state.mkdir(parents=True, exist_ok=True)
    conf = load_config()
    s = settings.defaults(conf)
    s['machines'] = {m['id']: {'removed': True} for m in conf['slots']}
    s['boxes']['mine'] = dict(label=label, kind=kind, usable_gb=usable, weights_gb=weights)
    s['machines']['my-machine'] = dict(label=label, box='mine', modality='llm', purposes={'overall': 1.0})
    if kind == 'nvidia':
        s['boxes']['mine']['match'] = ['RTX 4090', '4090']
    settings.update(state / 'settings.json', conf, lambda _: s)
    recs = [dict(source='aa', purpose='overall', name='Fixture 4B', value=70, lower_better=False)]
    (state / 'bench-cache.json').write_text(json.dumps({'at': NOW.timestamp(), 'records': recs}))
    (state / 'bench-pages.json').write_text('{}')


def replies(kind):
    name = PROFILES[kind][3]
    fmt = name.rsplit('-', 1)[-1].lower()
    fetch = shipped_fetch()
    item = {'id': f'example/{name}', 'createdAt': '2026-12-16T00:00:00Z', 'pipeline_tag': 'text-generation',
            'likes': 700, 'safetensors': {'total': 4_000_000_000}, 'tags': ['license:apache-2.0', fmt]}
    too_big = dict(item, id='example/Too-Large-35B', likes=10, safetensors={'total': 35_000_000_000},
                   tags=['license:apache-2.0'])
    files = [{'rfilename': 'fixture-Q6_K.gguf', 'size': 4_000_000_000},
             {'rfilename': 'fixture-Q4_K_M.gguf', 'size': 3_000_000_000}]
    fetch.json_routes.update({'author=Qwen&': [item, too_big], 'author=unsloth&': [],
                              '/api/models/example/': {'siblings': files if fmt == 'gguf' else []}})
    f = payloads(['RTX 4090', 'RTX 5090'])
    for build in f['rigbase']['builds']:
        build['title'] = f"Fixture 4B on {build['gpus']}"
        build['results'][0]['model'] = 'Fixture 4B'
    fetch.json_routes.update({'getrigbase.com': f['rigbase'], '/search/repositories': {'items': []}})
    return fetch


class HardwareDailyTests(unittest.TestCase):
    def test_apple_and_cpu_only_daily_runs_publish_the_matching_build(self):
        for kind in ('apple', 'cpu'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                state, dest = root / 'state', root / 'review'
                prepare(kind, state)
                dest.mkdir()
                fetch = replies(kind)
                status, code = daily.daily(state, dest, lambda s, fetch: cli.run_radar(s, fetch=fetch, now=NOW),
                                           fetch=fetch)
                self.assertEqual((code, status['step']), (0, 'done'), status)
                page = surface.read_data(dest)
                self.assertEqual([m['id'] for m in page['slots']], ['my-machine'])
                self.assertEqual([m['title'] for m in page['tests']], [f'example/{PROFILES[kind][3]}'])
                row, = page['tests']
                self.assertEqual(row['slots'], ['my-machine'])
                self.assertEqual(list(row['fit']), ['mine'])
                if kind == 'cpu':
                    self.assertIn('Q4_K_M (3.0 GB) — fits, speed unknown', row['fit']['mine'])
                    oversized, = [v for v in page['variants'] if v['id'] == 'example/Too-Large-35B']
                    self.assertEqual(oversized['verdict'], 'ignore')
                self.assertFalse(any('/v1/models' in url for url in fetch.calls), fetch.calls)
