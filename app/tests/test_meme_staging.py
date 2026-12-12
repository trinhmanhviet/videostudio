"""Finite staging contracts and real compiler geometry, without speech/GPU."""
import hashlib
import json
import re
import unittest
from copy import deepcopy

from memestudio.engine.scene_staging import describe_staging, validate_staging
from test_memestudio_consistency import EpisodeFixture


class StagingValidationTests(unittest.TestCase):
    def setUp(self):
        self.script = {'compiler_version': 'meme-cues-v1', 'cast': {'a': {}, 'b': {}},
                       'scenes': {'s': {'cast': ['a', 'b'], 'bg': 'room'}},
                       'props': {'p': {'source': None}, 'q': {'asset': None}},
                       'beats': [{'scene': 's', 'pose': {'a': 'lie_back'},
                                  'stage': [{'kind': 'bed', 'actor': 'a', 'prop': 'p'}]}]}

    def test_description_is_json_and_raw_nullable_cards_are_valid(self):
        contract = json.loads(json.dumps(describe_staging()))
        self.assertEqual(len(contract['recipes']), 7)
        self.assertEqual(contract['max_entries'], 3)
        self.assertEqual(validate_staging(self.script), [])
        self.script['props'] = None
        self.script['beats'][0]['stage'][0].pop('prop')
        self.assertEqual(validate_staging(self.script), [])

    def test_rejects_unknowns_nonfinite_times_postures_and_excess_entries(self):
        for patch in ({'kind': 'custom'}, {'actor': 'missing'}, {'prop': 'missing'},
                      {'custom': 1}, {'at': float('nan')}, {'at': True}, {'at': -1}):
            script = deepcopy(self.script)
            script['beats'][0]['stage'][0].update(patch)
            with self.subTest(patch=patch):
                self.assertTrue(validate_staging(script))
        self.script['beats'][0]['pose'] = {'a': 'stand'}
        self.assertTrue(validate_staging(self.script))
        self.script['beats'][0]['stage'] *= 4
        self.assertTrue(validate_staging(self.script))

    def test_posture_contract_for_all_recipes(self):
        for kind, pose, fields in (
                ('bed', 'lie_front', {}), ('heated_seat', ['sit', 'p'], {'seat': 'p', 'pot': 'q'}),
                ('vat', 'sit_ground', {}), ('door', 'stand', {'prop': 'p', 'state': 'closed'}),
                ('straw', 'lie_front', {}), ('jump', 'stand', {'at': 1}),
                ('drink', 'stand', {'prop': 'p', 'at': .7})):
            script = deepcopy(self.script)
            script['beats'][0].update(pose={'a': pose}, props={'p': {'placement': 'held', 'owner': 'a'}},
                                      stage=[dict(kind=kind, actor='a', **fields)])
            with self.subTest(kind=kind):
                self.assertEqual(validate_staging(script), [])
                script['beats'][0]['pose'] = {'a': 'kneel'}
                if kind != 'door':
                    self.assertTrue(validate_staging(script))

    def test_drink_checks_owner_at_cue_and_pose_persists(self):
        beat = self.script['beats'][0]
        beat.update(pose={'a': 'stand'}, props={'p': {'placement': 'held', 'owner': 'b'}},
                    cue={'at': .4, 'props': {'p': {'placement': 'held', 'owner': 'a'}}},
                    stage=[{'kind': 'drink', 'actor': 'a', 'prop': 'p', 'at': .7}])
        self.assertEqual(validate_staging(self.script), [])
        beat['stage'][0]['at'] = .2
        self.assertTrue(validate_staging(self.script))
        beat.pop('stage'); beat['pose'] = {'a': 'lie_back'}
        self.script['beats'].append({'scene': 's', 'stage': [{'kind': 'bed', 'actor': 'a'}]})
        self.assertEqual(validate_staging(self.script), [])


class StagingCompilerTests(EpisodeFixture):
    def setUp(self):
        super().setUp()
        self.script['compiler_version'] = 'meme-cues-v1'
        for row in self.voices:
            row['duration'] = 2

    def compile(self):
        self.save()
        voice = (self.episode / 'voice.json').read_bytes()
        hashes = [hashlib.sha256((self.episode / v['file']).read_bytes()).hexdigest() for v in self.voices]
        result = self.run_engine()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.episode / 'voice.json').read_bytes(), voice)
        self.assertEqual([hashlib.sha256((self.episode / v['file']).read_bytes()).hexdigest() for v in self.voices], hashes)
        html = (self.episode / 'index.html').read_text(encoding='utf8')
        self.assertEqual(html.count('<audio id="v'), 3)
        ids = re.findall(r'\bid="([^"]+)"', html)
        self.assertEqual(len(ids), len(set(ids)))
        return html, json.loads((self.episode / 'staging.json').read_text(encoding='utf8'))

    def test_bed_vat_straw_are_unit_siblings_with_head_cover_and_no_world_duplicate(self):
        self.script['props'] = {'bed_id': {'asset': 'bed', 'label': 'Bed'}}
        for beat, kind, pose in zip(self.script['beats'], ['bed', 'vat', 'straw'], ['lie_back', 'sit_ground', 'lie_front']):
            beat.update(pose={'bo': pose}, stage=[{'kind': kind, 'actor': 'bo'}])
        self.script['beats'][0]['stage'][0]['prop'] = 'bed_id'
        self.script['beats'][0]['props'] = {'bed_id': {'placement': 'table'}}
        html, _ = self.compile()
        self.assertIn('scale: 0.75', html)
        self.assertIn('_stage_pose", { y: -36.600', html)
        self.assertLess(html.index('id="block_0000_bo_stage_0_0_bed"'), html.index('id="block_0000_bo_pose"'))
        self.assertNotIn('id="block_0000_prop_bed_id_', html)
        self.assertIn('id="block_0000_bo_stage_1_0_vat"', html)
        straw = re.search(r'id="block_0000_bo_stage_2_0_straw"[^>]+', html)[0]
        self.assertNotIn('rotate', straw)
        self.assertIn('_headpos", { opacity: 0 }', html)

    def test_three_beds_scale_to_half(self):
        for cid in ('b', 'c'):
            self.script['cast'][cid] = dict(self.script['cast']['bo'])
        self.script['scenes']['room']['cast'] = ['bo', 'b', 'c']
        self.script['beats'][0].update(pose={c: 'lie_back' for c in ('bo', 'b', 'c')},
            stage=[{'kind': 'bed', 'actor': c} for c in ('bo', 'b', 'c')])
        html, _ = self.compile()
        self.assertEqual(html.count('scale: 0.5 }'), 3)

    def test_heated_support_stays_at_exact_seat_after_jump(self):
        self.script['props'] = {'seat': {'asset': 'plastic_stool', 'label': 'Seat'},
                                'pot': {'asset': 'cooking_pot', 'label': 'Pot'}}
        for beat in self.script['beats']:
            beat.update(pose={'bo': ['sit', 'seat']}, props={'pot': {'placement': 'table'}},
                stage=[{'kind': 'heated_seat', 'actor': 'bo', 'seat': 'seat', 'pot': 'pot'}])
        self.script['beats'][1]['stage'].append({'kind': 'jump', 'actor': 'bo', 'at': .25})
        html, _ = self.compile()
        pots = re.findall(r'id="block_0000_bo_stage_\d_0_heated_seat_pot"[^>]+left:([-\d.]+)px', html)
        self.assertEqual(len(pots), 3)
        self.assertEqual(len(set(pots)), 1)
        self.assertNotIn('id="block_0000_prop_pot_', html)
        self.assertRegex(html, r'fromTo\("#block_0000_bo", \{ x: 0.000, y: 0 \}, \{ x: -120.000, y: -60')
        self.assertIn('x: -120.000, y: 0', html)

    def test_transfer_then_drink_uses_original_wav_time_once(self):
        self.script['cast']['b'] = dict(self.script['cast']['bo'])
        self.script['scenes']['room']['cast'].append('b')
        self.script['props'] = {'bowl': {'asset': 'coffee_cup', 'label': 'Bowl'}}
        self.script['beats'][0].update(props={'bowl': {'placement': 'held', 'owner': 'bo'}},
            cue={'at': .4, 'act': 'transfer', 'actor_id': 'bo', 'target_prop': 'bowl',
                 'props': {'bowl': {'placement': 'held', 'owner': 'b'}}},
            stage=[{'kind': 'drink', 'actor': 'b', 'prop': 'bowl', 'at': .75}])
        html, staging = self.compile()
        self.assertEqual(html.count('rotation: -135'), 1)
        self.assertRegex(html, r'rotation: -135[^\n]+\}, 1.800\);')
        self.assertIn('id="block_0000_prop_bowl_0_cue"', html)
        self.assertEqual(len(staging['visual_beats']), 4)
        self.assertIn('zIndex: 10', html)

    def test_door_cache_survives_background_cuts_and_breaks_once(self):
        self.script['props'] = {'door': {'asset': None, 'label': 'Door'}}
        self.script['beats'][0].update(props={'door': {'placement': 'table'}},
            act=[['press', 'bo']], stage=[{'kind': 'door', 'actor': 'bo', 'prop': 'door', 'state': 'closed'}])
        self.script['beats'][1].update(background='bg_90s_rural_grocery_ruined',
            stage=[{'kind': 'door', 'actor': 'bo', 'prop': 'door', 'state': 'broken', 'at': .25}])
        self.script['beats'][2]['stage'] = [{'kind': 'door', 'actor': 'bo', 'prop': 'door', 'state': 'broken'}]
        html, staging = self.compile()
        self.assertEqual(len(staging['scenes']), 2)
        self.assertEqual(len({s['location'] for s in staging['scenes']}), 1)
        self.assertTrue(staging['scenes'][1]['engineBg'].endswith('bg_90s_rural_grocery_ruined.png'))
        self.assertEqual(html.count('_door_gas" class="clip"'), 1)
        self.assertEqual(html.count('rotation: -18, opacity: 0'), 1)
        self.assertNotIn('id="block_0000_prop_door_', html)
        self.assertNotIn('repeat: 5', html)

    def test_cue_unknown_world_size_is_grounded_legacy_unchanged(self):
        # A real image with deliberately absent size metadata.
        self.script['props'] = {'thing': {'asset': 'bed', 'label': 'Object'}}
        self.script['beats'][0]['props'] = {'thing': {'placement': 'table'}}
        from memestudio.engine.prop_layer import layer
        from pathlib import Path
        library = {'asset': Path(__file__).resolve().parents[1] / 'assets/Meme_Animation_Asset_Pack/catalog/library/bed.png'}
        scene = {'id': 's', 'end': 2, 'x': {}, 'beats': [{'i': 0, 'start': 0, 'end': 2, 'props': {'p': {'placement': 'table'}}}]}
        kwargs = dict(definitions={'p': {'asset': 'asset', 'label': 'Object'}}, scene=scene,
                      library=library, copy=lambda p,n:n, sizes={},
                      stage={'ground_y': 896.76, 'unit': 2.6, 'body_half': 104, 'center': 800})
        legacy = layer(**kwargs)
        modern = layer(**kwargs, record_boxes=True)
        self.assertNotEqual(legacy, modern)
        left, top, width, height = scene['beats'][0]['_prop_boxes']['p']
        self.assertAlmostEqual(top+height, 896.76, places=2)
        self.assertAlmostEqual(width, .18*192*2.6, places=2)


if __name__ == '__main__':
    unittest.main()
