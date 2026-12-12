"""Opt-in cue normalization against the local engine and real asset catalogs."""
import copy
import json
import unittest
from pathlib import Path

from videostudio.meme_animation_script import AnimationCatalog, MemeScriptError, validate


ROOT = Path(__file__).resolve().parents[1]
REQUEST = {'duration_seconds': 10, 'voice_id': 'fixture:selected'}
VERSION = 'meme-cues-v1'


class MemeCueContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = AnimationCatalog()
        cls.example = json.loads((ROOT / 'tests/fixtures/meme-animation-script.json').read_text(encoding='utf-8'))

    def script(self):
        data = copy.deepcopy(self.example)
        data['compiler_version'] = VERSION
        data['props'] = {'phone': {'asset': 'smartphone', 'label': 'Điện thoại'}}
        data['beats'] = data['beats'][:2]
        for beat in data['beats']:
            beat['act'] = []
        data['beats'][0]['props'] = {'phone': {'placement': 'held', 'owner': 'ban'}}
        data['beats'][0]['cue'] = {
            'at': .5, 'actor_id': 'toi', 'act': 'press', 'target_prop': 'phone',
            'pose': {'toi': 'stand'}, 'emo': {'toi': 'soc'},
            'props': {'phone': {'placement': 'held', 'owner': 'ban'}},
        }
        return data

    def normalize(self, data, **kwargs):
        return validate(data, self.catalog, REQUEST, enforce_beat_count=False, **kwargs)

    def test_version_and_cue_patch_survive_without_aliasing_or_input_changes(self):
        data = self.script()
        data['props']['spare'] = {'asset': 'smartphone', 'label': 'Điện thoại dự phòng'}
        data['beats'][0]['props']['spare'] = {'placement': 'table', 'near': 'ban'}
        before = copy.deepcopy(data)
        result = self.normalize(data)
        self.assertEqual(result.get('compiler_version'), VERSION)
        self.assertEqual(result['beats'][0].get('cue'), before['beats'][0]['cue'])
        self.assertEqual(result['beats'][0]['props']['phone'], {'placement': 'held', 'owner': 'ban'})
        self.assertNotIn('spare', result['beats'][0]['cue']['props'])
        self.assertEqual(result['beats'][0]['props']['spare']['placement'], 'table')
        self.assertEqual(data, before)
        result['beats'][0]['cue']['pose']['toi'] = 'sit_ground'
        result['beats'][0]['cue']['props']['phone']['placement'] = 'table'
        result['beats'][0]['cue']['props']['phone']['owner'] = 'toi'
        self.assertEqual(data, before)

    def test_actor_can_be_inferred_from_visible_focus(self):
        data = self.script()
        del data['beats'][0]['cue']['actor_id']
        result = self.normalize(data)
        self.assertEqual(result['beats'][0].get('cue'), data['beats'][0]['cue'])

    def test_actor_can_be_inferred_from_speaker_without_focus(self):
        data = self.script()
        data['beats'][0]['who'] = 'toi'
        del data['beats'][0]['focus']
        del data['beats'][0]['cue']['actor_id']
        result = self.normalize(data)
        self.assertEqual(result['beats'][0]['cue'], data['beats'][0]['cue'])

    def test_narrator_without_focus_cannot_invent_a_cue_actor(self):
        data = self.script()
        del data['beats'][0]['focus']
        del data['beats'][0]['cue']['actor_id']
        with self.assertRaises(MemeScriptError):
            self.normalize(data)

    def test_pose_and_emotion_only_cue_is_preserved(self):
        data = self.script()
        data['beats'][0]['cue'] = {'at': 0, 'pose': {'toi': ['run', 'left']}, 'emo': {'ban': 'soc'}}
        result = self.normalize(data)
        self.assertEqual(result['beats'][0].get('cue'), data['beats'][0]['cue'])

    def test_supported_setup_pose_is_preserved_exactly(self):
        data = self.script()
        data['beats'][0]['pose'] = {'toi': ['run', 'left']}
        data['beats'][0]['cue'] = {'at': 1, 'pose': {'toi': 'stand'}}
        before = copy.deepcopy(data)
        result = self.normalize(data)
        self.assertEqual(result['beats'][0]['pose'], before['beats'][0]['pose'])
        result['beats'][0]['pose']['toi'][1] = 'right'
        self.assertEqual(data, before)

    def test_fall_recipe_keeps_its_physical_cause_and_landing_pose(self):
        for landing in ('lie_back', 'lie_front', 'fall'):
            with self.subTest(landing=landing):
                data = self.script()
                data['beats'][0]['cue'] = {
                    'at': .6, 'actor_id': 'toi', 'act': 'fall', 'target_prop': 'phone',
                    'pose': {'toi': landing}, 'emo': {'toi': 'soc'},
                }
                result = self.normalize(data)
                self.assertEqual(result['beats'][0]['cue'], data['beats'][0]['cue'])

    def test_transfer_recipe_preserves_setup_owner_and_cue_patch(self):
        for actor in ('toi', 'ban'):
            with self.subTest(actor=actor):
                data = self.script()
                data['props']['phone']['asset'] = 'coffee_cup'
                data['beats'][0]['cue'] = {
                    'at': .5, 'actor_id': actor, 'act': 'transfer', 'target_prop': 'phone',
                    'props': {'phone': {'placement': 'held', 'owner': 'toi'}},
                }
                result = self.normalize(data)
                self.assertEqual(result['beats'][0]['props']['phone']['owner'], 'ban')
                self.assertEqual(result['beats'][0]['cue'], data['beats'][0]['cue'])

    def test_transfer_actor_must_be_donor_or_receiver(self):
        data = self.script()
        data['scenes']['quan_cafe']['cast'].append('vo')
        data['beats'][0]['cue'] = {
            'at': .5, 'actor_id': 'vo', 'act': 'transfer', 'target_prop': 'phone',
            'props': {'phone': {'placement': 'held', 'owner': 'toi'}},
        }
        with self.assertRaises(MemeScriptError):
            self.normalize(data)

    def test_press_rejects_table_target(self):
        for lenient in (False, True):
            with self.subTest(lenient=lenient):
                data = self.script()
                data['beats'][0]['props']['phone'] = {'placement': 'table', 'near': 'ban'}
                with self.assertRaisesRegex(MemeScriptError, 'UNSUPPORTED_CONTACT'):
                    self.normalize(data, lenient=lenient)

    def test_press_rejects_self_held_target(self):
        data = self.script()
        data['beats'][0]['props']['phone']['owner'] = 'toi'
        with self.assertRaisesRegex(MemeScriptError, 'UNSUPPORTED_CONTACT'):
            self.normalize(data)

    def test_press_rejects_hiding_target_at_contact(self):
        data = self.script()
        data['beats'][0]['cue']['props']['phone'] = {'placement': 'hidden'}
        with self.assertRaisesRegex(MemeScriptError, 'UNSUPPORTED_CONTACT'):
            self.normalize(data)

    def test_press_rejects_nonstanding_actor_at_contact(self):
        data = self.script()
        data['beats'][0]['cue']['pose']['toi'] = 'bend'
        with self.assertRaisesRegex(MemeScriptError, 'UNSUPPORTED_CONTACT'):
            self.normalize(data)

    def test_fall_rejects_starting_from_lying(self):
        data = self.script()
        data['beats'][0]['pose'] = {'toi': 'lie_back'}
        data['beats'][0]['cue'] = {
            'at': .5, 'actor_id': 'toi', 'act': 'fall', 'target_prop': 'phone',
            'pose': {'toi': 'lie_front'},
        }
        with self.assertRaisesRegex(MemeScriptError, 'UNSUPPORTED_CONTACT'):
            self.normalize(data)

    def test_contact_requires_a_renderable_asset(self):
        for action in ('press', 'transfer'):
            with self.subTest(action=action):
                data = self.script()
                data['props']['phone']['asset'] = None
                data['beats'][0]['cue'].update(
                    act=action, props={'phone': {'placement': 'held', 'owner': 'toi'}})
                with self.assertRaises(MemeScriptError):
                    self.normalize(data)

    def test_press_requires_a_smartphone_target(self):
        data = self.script()
        data['props']['phone']['asset'] = 'coffee_cup'
        with self.assertRaisesRegex(MemeScriptError, 'UNSUPPORTED_CONTACT'):
            self.normalize(data)

    def test_contact_requires_standing_partners_before_anticipation(self):
        for action in ('press', 'transfer'):
            for participant in ('toi', 'ban'):
                for inherited in (False, True):
                    with self.subTest(action=action, participant=participant, inherited=inherited):
                        data = self.script()
                        cue = data['beats'][0]['cue']
                        cue.update(act=action, pose={'toi': 'stand', 'ban': 'stand'})
                        if action == 'transfer':
                            cue['props'] = {'phone': {'placement': 'held', 'owner': 'toi'}}
                        # bend uses the rig, avoiding an unrelated missing-sprite/anchor rejection.
                        data['beats'][0]['pose'] = {participant: 'bend'}
                        if inherited:
                            data['beats'][1]['cue'] = data['beats'][0].pop('cue')
                        with self.assertRaisesRegex(MemeScriptError, 'UNSUPPORTED_CONTACT'):
                            self.normalize(data)

    def test_fall_rejects_standing_landing(self):
        data = self.script()
        data['beats'][0]['cue'] = {
            'at': .5, 'actor_id': 'toi', 'act': 'fall', 'target_prop': 'phone',
            'pose': {'toi': 'stand'},
        }
        with self.assertRaises(MemeScriptError):
            self.normalize(data)

    def test_invalid_cues_are_rejected_even_in_lenient_mode(self):
        cases = [None, [], {'at': True}, {'at': 1.1}, {'at': float('nan')},
                 {'at': .5, 'unexpected': True}, {'at': .5, 'act': 'dance'},
                 {'at': .5, 'act': 'press'},
                 {'at': .5, 'act': 'press', 'target_prop': 'missing'},
                 {'at': .5, 'act': 'fall', 'target_prop': 'missing'},
                 {'at': .5, 'act': 'transfer', 'target_prop': 'missing'},
                 {'at': .5, 'actor_id': 'vo'}, {'at': .5, 'emo': {'toi': 'missing'}},
                 {'at': .5, 'pose': {'toi': ['run', 'up']}},
                 {'at': .5, 'props': {'missing': {'placement': 'hidden'}}}]
        for cue in cases:
            for lenient in (False, True):
                with self.subTest(cue=cue, lenient=lenient):
                    data = self.script()
                    data['beats'][0]['cue'] = cue
                    with self.assertRaises(MemeScriptError):
                        self.normalize(data, lenient=lenient)

    def test_unknown_or_missing_compiler_version_cannot_discard_cues(self):
        for version in (None, '', 'meme-cues-v2', [], True):
            with self.subTest(version=version):
                data = self.script()
                data['compiler_version'] = version
                with self.assertRaises(MemeScriptError):
                    self.normalize(data)
        data = self.script()
        del data['compiler_version']
        with self.assertRaises(MemeScriptError):
            self.normalize(data)

    def test_opt_in_setup_pose_cannot_fall_back_or_discard_invalid_arguments(self):
        for pose in ('run', ['run', 'left'], ['sit', 'missing'], ['stand', 'left']):
            for lenient in (False, True):
                with self.subTest(pose=pose, lenient=lenient):
                    data = self.script()
                    del data['beats'][0]['cue']
                    data['cast']['toi']['costume'] = 'vest_den'
                    data['beats'][0]['pose'] = {'toi': pose}
                    with self.assertRaises(MemeScriptError):
                        self.normalize(data, lenient=lenient)

    def test_opt_in_cue_requires_supported_sprite_and_held_hand_anchor(self):
        data = self.script()
        data['cast']['toi']['costume'] = 'vest_den'
        data['beats'][0]['cue'] = {'at': .5, 'pose': {'toi': 'run'}}
        with self.assertRaises(MemeScriptError):
            self.normalize(data)
        data = self.script()
        data['beats'][0]['cue'] = {
            'at': .5, 'pose': {'toi': 'run'},
            'props': {'phone': {'placement': 'held', 'owner': 'toi'}},
        }
        from unittest.mock import patch
        sprites = copy.deepcopy(self.catalog.sprites)
        sprites[(data['cast']['toi']['costume'], 'run')].pop('hand_r', None)
        with patch.object(self.catalog, 'sprites', sprites), self.assertRaises(MemeScriptError):
            self.normalize(data)

    def test_setup_prop_unknown_fields_cannot_be_normalized_away(self):
        data = self.script()
        data['beats'][0]['props']['phone']['unexpected'] = True
        with self.assertRaises(MemeScriptError):
            self.normalize(data)

    def test_metadata_retains_explicit_version_without_enabling_it_by_default(self):
        data = self.script()
        del data['beats']
        result = validate(data, self.catalog, REQUEST, metadata_only=True)
        self.assertEqual(result.get('compiler_version'), VERSION)
        del data['compiler_version']
        self.assertNotIn('compiler_version', validate(data, self.catalog, REQUEST, metadata_only=True))

    def test_legacy_pose_fallback_and_output_remain_unchanged(self):
        data = self.script()
        del data['compiler_version']
        del data['beats'][0]['cue']
        data['cast']['toi']['costume'] = 'vest_den'
        data['beats'][0]['pose'] = {'toi': ['run', 'left']}
        result = self.normalize(data)
        self.assertEqual(result['beats'][0]['pose'], {'toi': 'stand'})
        self.assertNotIn('compiler_version', result)
        self.assertFalse(any('cue' in beat for beat in result['beats']))

    def test_planner_cue_guidance_is_explicit_and_catalog_grounded(self):
        default = json.loads(self.catalog.describe_for_prompt())
        self.assertNotIn('cue_contract', default)
        contract = json.loads(self.catalog.describe_for_prompt(include_cues=True))['cue_contract']
        self.assertEqual(contract['compiler_version'], VERSION)
        self.assertEqual(set(contract['actions']), {'press', 'fall', 'transfer'})
        self.assertIn('opt-in', contract['guidance'])
        self.assertIn('smartphone', contract['guidance'])
        self.assertIn('PATCH', contract['guidance'])
        self.assertIn('standing partner', contract['guidance'])
        self.assertIn('before anticipation', contract['guidance'])
        self.assertIn('lie_back/lie_front/fall', contract['guidance'])
        drawn = next(item for item in contract['sprites']
                     if item['costume'] == 'ao_phong_xanh' and item['pose'] == 'run')
        self.assertEqual(drawn['hand_r'], self.catalog.sprites[('ao_phong_xanh', 'run')].get('hand_r'))


if __name__ == '__main__':
    unittest.main()
