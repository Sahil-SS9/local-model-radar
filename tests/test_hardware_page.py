"""Compatibility fixtures captured under 657d47e, without live state."""
import json
import tempfile
import unittest
from pathlib import Path

from model_radar import settings, surface
from model_radar.config import load_config
from model_radar.sort import classify_model
from tests import test_page_window as fixtures
from tests.test_sort import model

GOLDEN = Path(__file__).with_name('fixtures')


def shipped_grading():
    conf = load_config()
    eff = settings.effective(conf, settings.defaults(conf))

    def upload(name, params, likes=700, tags=()):
        return model(id=f'fixture/{name}', params=params, likes=likes, tags=list(tags))

    cases = {
        'gguf': (upload('Example-4B-GGUF', 4e9, tags=['gguf']),
                 {'has_gguf': True, 'variants': [{'label': 'Q6_K', 'gb': 3.5}]}),
        'exl3': (upload('Example-8B-EXL3', 8e9, tags=['exl3']), None),
        'mlx': (upload('Example-4B-MLX', 4e9, tags=['mlx']), None),
        'onnx': (upload('Example-4B-ONNX', 4e9, tags=['onnx']), None),
        'too_big': (upload('Example-1000B', 1000e9, likes=10), None),
        'pair_only': (upload('Example-450B', 450e9), None),
    }
    return {case: classify_model(item, eff['radar'], eff['slots'], eff['watch'], variants=variants)
            for case, (item, variants) in cases.items()}


def built_fixture(out, custom=False):
    fixture = fixtures.DailyPageWindowTests()
    fixture.setUp()
    try:
        if custom:
            conf = load_config()
            s = settings.defaults(conf)
            s['machines'] = {m['id']: {'removed': True} for m in conf['slots']}
            s['boxes']['my-mac'] = dict(label='MacBook Pro 16 GB', usable_gb=16, weights_gb=12, kind='apple')
            s['machines']['mac'] = dict(label='Desk Mac', box='my-mac', modality='llm', purposes={'overall': 1.0})
            (fixture.state / 'settings.json').write_text(json.dumps(s))
        builder = fixtures._load(fixtures.PROTOTYPES / 'console' / 'build_console_data.py', 'phase8_page_fixture')
        builder.main(str(fixture.state), str(out / 'data.js'))
    finally:
        fixture.tearDown()


class HardwarePageTests(unittest.TestCase):
    def test_shipped_grading_verdicts_slots_and_fits_equal_the_base(self):
        # Pin the whole judgement as well as the fit: wording and flags can change what is suggested.
        expected = json.loads((GOLDEN / 'phase8-grading-base.json').read_text())
        self.assertEqual(shipped_grading(), expected)
        self.assertEqual(expected['pair_only']['slots'], ['pair'])
        self.assertEqual(expected['too_big']['disposition'], 'ignore')

    def test_shipped_page_fixture_is_byte_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            built_fixture(out)
            self.assertEqual((out / 'data.js').read_bytes(), (GOLDEN / 'phase8-page-base.js').read_bytes())

    def test_custom_page_displays_only_its_active_hardware_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            built_fixture(out, custom=True)
            data = surface.read_data(out)
            self.assertEqual(data['boxLabels'], {'my-mac': 'MacBook Pro 16 GB'})
            self.assertEqual(list(data['rules']['boxes']), ['my-mac'])
            self.assertEqual([b['label'] for b in data['bands']], ['MacBook Pro 16 GB'])
            self.assertEqual(data['slots'][0]['label'], 'Desk Mac')
            self.assertEqual(data['slots'][0]['box'], 'my-mac')
