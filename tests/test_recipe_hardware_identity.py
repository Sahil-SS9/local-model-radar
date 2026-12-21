"""Replay hardware changes with a single local ledger and the real page builders."""
import hashlib
import json
import tempfile
import unittest
from contextlib import closing
from datetime import timedelta
from pathlib import Path

from model_radar import recipes, settings, surface
from model_radar.config import load_config
from model_radar.ledger import Ledger
from model_radar.pipeline import _proven, run_once
from tests.test_hardware_daily import prepare, replies
from tests.test_hardware_recipe_scope import payloads, shipped_fetch
from tests.test_page_window import PROTOTYPES, _load
from tests.test_pipeline import NOW


BASE = Path(__file__).with_name('fixtures') / 'phase8-recipe-proof-base.json'


def shipped_replay(explicit_settings=False):
    """Capture with 657d47e: measured and unmeasured proofs, page bytes and all requests."""
    with tempfile.TemporaryDirectory() as tmp:
        state = Path(tmp)
        conf = load_config()
        if explicit_settings:
            (state / 'settings.json').write_text(json.dumps(settings.defaults(conf)))
        conf = settings.for_state(conf, state)
        fetch = shipped_fetch()
        scores = [dict(source='aa', purpose='overall', name='Example 4B', value=70, lower_better=False)]
        (state / 'bench-cache.json').write_text(json.dumps({'records': scores}))
        (state / 'bench-pages.json').write_text('{}')
        with closing(Ledger(state / 'ledger.db')) as ledger:
            run_once(conf, ledger, fetch, NOW, state / 'reports', bench_records=scores)
            proofs = _proven(ledger, conf['radar']['boxes'])
        builder = _load(PROTOTYPES / 'console' / 'build_console_data.py', 'recipe_parity_console')
        page = state / 'data.js'
        builder.main(str(state), str(page))
        return {'proofs': proofs, 'page_sha256': hashlib.sha256(page.read_bytes()).hexdigest(),
                'requests': fetch.calls}


class ShippedRecipeParityTests(unittest.TestCase):
    def test_default_and_explicit_no_terms_match_657d47e(self):
        expected = json.loads(BASE.read_text())
        self.assertTrue(expected['proofs']['example-4b']['rig_single'])
        for explicit in (False, True):
            with self.subTest(settings_file=explicit):
                self.assertEqual(shipped_replay(explicit), expected)


class RecipeHardwareIdentityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.conf = load_config()
        prepare('nvidia', self.root)
        self.path = self.root / 'settings.json'
        self.ledger = Ledger(self.root / 'ledger.db')
        self.addCleanup(self.ledger.close)

    def configure(self, box, label, match):
        s = settings.load(self.path, self.conf)
        s['boxes'] = {box: dict(label=label, kind='nvidia', usable_gb=24, weights_gb=20, match=match)}
        s['machines']['my-machine'].update(box=box, label=label, benchmark_family='Fixture 4B',
                                           engine='llama.cpp')
        settings.update(self.path, self.conf, lambda _: s)
        return settings.effective(self.conf, s)

    def run_profile(self, conf, day, card, *, collect=True):
        fetch = replies('nvidia')
        fetch.text_routes['mia-ai.net'] = ''
        # Each run judges a fresh upload in the same benchmark family, so a cached model
        # judgement cannot mask the current proof. Old uploads still appear on the page.
        item = fetch.json_routes['author=Qwen&'][0]
        item['id'] = f'fixture{day}/Fixture-4B-GGUF'
        fetch.json_routes['author=Qwen&'] = [item]
        rows = payloads([card])['rigbase'] if collect else {'builds': []}
        for b in rows['builds']:
            b['title'] = f'Published fixture on {card}'
            b['page_url'] = 'https://example.org/result'
            b['results'][0]['model'] = 'Fixture 4B'
        fetch.json_routes['getrigbase.com'] = rows
        run = run_once(conf, self.ledger, fetch, NOW + timedelta(days=day), self.root / 'reports',
                       bench_records=[dict(source='aa', purpose='overall', name='Fixture 4B', value=70,
                                           lower_better=False)])
        data = self.build_page()
        fresh = self.ledger.get_disposition(f'hf:{item["id"]}')
        family, = [f for f in data['families'] if f['family'] == 'fixture-4b']
        recipe, = [r for r in data['recipesAll'] if r['title'] == f'Published fixture on {card}']
        self.assertFalse(any('/v1/models' in url for url in fetch.calls), fetch.calls)
        return fresh, family, recipe, data, run

    def build_page(self):
        builder = _load(PROTOTYPES / 'console' / 'build_console_data.py', 'recipe_identity_console')
        builder.main(str(self.root), str(self.root / 'data.js'))
        return surface.read_data(self.root)

    def assert_projection(self, outcome, box, proven):
        fresh, family, recipe, page, run = outcome
        with self.subTest(surface='grader'):
            self.assertEqual('proven-fit' in fresh['flags'], proven, fresh)
        with self.subTest(surface='family speed'):
            self.assertEqual(((family['speeds'].get(box) or {}).get('one') or {}).get('tok_s'),
                             42.0 if proven else None)
        with self.subTest(surface='recipe page'):
            self.assertEqual(box in recipe['boxes'], proven, recipe)
            self.assertEqual(recipe['fits'], proven, recipe)
            self.assertEqual(recipe['tok_s'], 42.0, 'unmatched measurements remain visible as source context')
        if not proven:
            with self.subTest(surface='historical variant fit'):
                prior, = [r for r in page['variants'] if r['id'] == 'fixture0/Fixture-4B-GGUF']
                self.assertNotIn('proven-fit', prior['flags'], prior)
                self.assertNotIn('recipe', prior['fit'].get(box, ''), prior)
                self.assertFalse(family['proven'], family)
            with self.subTest(surface='engine comparison'):
                best = [e['evidence']['best'] for e in run['engine_catalogue'] if e.get('evidence')]
                self.assertFalse(any(box in b for b in best), best)

    def test_shipped_id_reused_for_4090_does_not_keep_3090_proof(self):
        box = 'rig_single'
        conf = self.configure(box, 'RTX 3090', [])
        self.assert_projection(self.run_profile(conf, 0, 'RTX 3090'), box, True)
        original, = self.ledger.items_of_kinds(('recipe',))
        conf = self.configure(box, 'RTX 4090', ['rtx 4090', '4090'])
        self.assert_projection(self.run_profile(conf, 1, 'RTX 3090'), box, False)
        self.assertEqual(self.ledger.get_item(original['key']), original)
        conf = self.configure(box, 'RTX 3090', [])
        self.assert_projection(self.run_profile(conf, 2, 'RTX 3090', collect=False), box, True)

    def test_custom_id_reused_for_5090_does_not_keep_4090_proof(self):
        box = 'mine'
        conf = self.configure(box, 'RTX 4090', ['rtx 4090', '4090'])
        self.assert_projection(self.run_profile(conf, 0, 'RTX 4090'), box, True)
        original, = self.ledger.items_of_kinds(('recipe',))
        conf = self.configure(box, 'RTX 5090', ['rtx 5090', '5090'])
        self.assert_projection(self.run_profile(conf, 1, 'RTX 4090'), box, False)
        self.assertEqual(self.ledger.get_item(original['key']), original)
        conf = self.configure(box, 'Renamed RTX', ['4090', ' RTX-4090 '])
        self.assert_projection(self.run_profile(conf, 2, 'RTX 4090', collect=False), box, True)

    def test_rebuilding_without_a_fresh_daily_run_does_not_reuse_snapshot_speeds(self):
        box = 'rig_single'
        conf = self.configure(box, 'RTX 3090', [])
        *_, before, _ = self.run_profile(conf, 0, 'RTX 3090')
        self.assertIn(box, before['recipes'][0]['boxes'])
        self.assertTrue(any(box in e['evidence']['best'] for e in before['engine_catalogue'] if e.get('evidence')))
        self.configure(box, 'RTX 4090', ['RTX 4090'])
        after = self.build_page()
        with self.subTest(surface='recent recipe summary'):
            self.assertFalse(any(box in r['boxes'] for r in after['recipes']), after['recipes'])
        with self.subTest(surface='catalogue engine speeds'):
            self.assertFalse(any(box in e['evidence']['best'] for e in after['engine_catalogue'] if e.get('evidence')))
        with self.subTest(surface='machine engine speeds'):
            self.assertNotIn('42.0', json.dumps(after['slots'][0]['engines']))

    def test_return_to_examples_does_not_reuse_custom_speed_on_a_shipped_id(self):
        box = 'rig_single'
        conf = self.configure(box, 'RTX 4090', ['RTX 4090'])
        *_, before, _ = self.run_profile(conf, 0, 'RTX 4090')
        self.assertIn(box, before['recipes'][0]['boxes'])
        self.assertTrue(any(box in e['evidence']['best'] for e in before['engine_catalogue'] if e.get('evidence')))
        self.path.unlink()
        after = self.build_page()
        self.assertNotIn('customHardware', after)
        with self.subTest(surface='recent recipe summary'):
            self.assertFalse(any(box in r['boxes'] for r in after['recipes']), after['recipes'])
        with self.subTest(surface='catalogue engine speeds'):
            self.assertFalse(any(box in e['evidence']['best'] for e in after['engine_catalogue'] if e.get('evidence')))

    def test_a_shared_alias_does_not_prove_a_changed_configuration(self):
        a = {'kind': 'nvidia', 'match': ['RTX 4090', '4090']}
        b = {'kind': 'nvidia', 'match': ['RTX 4090 Laptop', '4090']}
        card = payloads(['RTX 4090'])
        for name, read in [('rigbase', recipes.rigbase), ('github', recipes.github_repos)]:
            with self.subTest(source=name), tempfile.TemporaryDirectory() as tmp:
                row, = read(card[name], {'mine': a})
                with closing(Ledger(Path(tmp) / 'ledger.db')) as ledger:
                    ledger.upsert_item(row, NOW.timestamp())
                    self.assertTrue(_proven(ledger, {'mine': a}))
                    self.assertEqual(_proven(ledger, {'mine': b}), {})
                    self.assertTrue(_proven(ledger, {'mine': a}))

    def test_legacy_custom_and_malformed_identity_do_not_guess(self):
        conf = self.configure('mine', 'RTX 4090', ['rtx 4090'])
        row, = recipes.rigbase(payloads(['RTX 4090'])['rigbase'], conf['radar']['boxes'])
        for box, suffix, record in [('mine', 'no provenance', {}),
                                    ('rig_single', 'corrupt provenance', {'hardware_match': None})]:
            with self.subTest(case=suffix), tempfile.TemporaryDirectory() as tmp:
                with closing(Ledger(Path(tmp) / 'ledger.db')) as ledger:
                    # Build an old row with only a size tag, or a row with a corrupt explicit marker.
                    raw = {k: v for k, v in row.items() if k != 'hardware_match'}
                    ledger.upsert_item(dict(raw, boxes=[box], **record), NOW.timestamp())
                    self.assertEqual(_proven(ledger, conf['radar']['boxes']), {})

class EditedShippedSizeTests(unittest.TestCase):
    """An edited example size with no match terms describes other hardware, so the shipped card's recipes are no proof."""

    RECIPE = {"boxes": ["rig_single"], "title": "RTX 3090"}

    def boxes(self, **change):
        from model_radar import settings as st
        from model_radar.config import load_config
        conf = load_config()
        s = st.defaults(conf)
        if change:
            shipped = {k: conf["radar"]["boxes"]["rig_single"][k] for k in ("label", "usable_gb", "weights_gb")}
            s["boxes"] = {"rig_single": dict(shipped, **change)}
        self.assertEqual(st.validate(s, conf), [])
        return st.effective(conf, s)["radar"]["boxes"]

    def proof(self, **change):
        from model_radar.recipes import recipe_hardware_boxes
        return recipe_hardware_boxes(self.RECIPE, self.boxes(**change))

    def test_another_card_memory_or_kind_withholds_the_shipped_proof(self):
        for change in ({"label": "RTX 4090"}, {"usable_gb": 12, "weights_gb": 10}, {"kind": "apple"}):
            with self.subTest(change=change):
                self.assertEqual(self.proof(**change), [])

    def test_the_same_card_renamed_or_with_less_room_for_weights_keeps_it(self):
        for change in ({}, {"label": "My RTX 3090"}, {"weights_gb": 16}):
            with self.subTest(change=change):
                self.assertEqual(self.proof(**change), ["rig_single"])
