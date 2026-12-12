"""Cue timing and attachment contracts; no speech models or render required."""
import copy
import unittest

from memestudio.engine.action_cues import expand_beats, validate_cues


class ActionCueTests(unittest.TestCase):
    def setUp(self):
        self.script = {
            'compiler_version': 'meme-cues-v1',
            'cast': {'bo': {'costume': 'brown'}, 'con': {'costume': 'brown'}},
            'props': {'phone': {'asset': 'smartphone', 'label': 'Phone'}},
            'scenes': {'room': {'cast': ['bo', 'con']}},
            'beats': [{'scene': 'room', 'who': 'N', 'focus': 'bo',
                       'props': {'phone': {'placement': 'held', 'owner': 'con'}},
                       'cue': {'at': .6, 'act': 'press', 'target_prop': 'phone',
                               'emo': {'bo': 'soc'}}}],
        }

    def errors(self, script=None, sprites=None):
        return validate_cues(script or self.script, {'noi', 'soc'}, sprites or {})

    def test_target_must_exist_and_be_visible_before_contact(self):
        self.assertEqual(self.errors(), [])
        self.script['beats'][0]['cue']['target_prop'] = 'hammer'
        self.assertIn('PLANNING_MISSING_PROP', ' '.join(self.errors()))
        self.script['beats'][0]['cue']['target_prop'] = 'phone'
        self.script['beats'][0]['props'] = {}
        self.assertIn('PLANNING_MISSING_PROP', ' '.join(self.errors()))

    def test_unknown_fields_and_nonfinite_timing_are_rejected(self):
        self.script['beats'][0]['cue']['at'] = float('nan')
        self.assertTrue(self.errors())
        self.script['beats'][0]['cue'] = {'at': .5, 'mystery': True}
        self.assertTrue(self.errors())

    def test_legacy_cannot_silently_ignore_a_cue(self):
        del self.script['compiler_version']
        self.assertTrue(self.errors())
        del self.script['beats'][0]['cue']
        self.assertEqual(self.errors(), [])

    def test_drawn_pose_with_held_prop_requires_hand_anchor(self):
        b = self.script['beats'][0]
        b.pop('cue')
        b['props']['phone'] = {'placement': 'held', 'owner': 'bo'}
        b['pose'] = {'bo': 'run'}
        self.assertIn('UNSUPPORTED_POSE', ' '.join(self.errors()))
        self.assertIn('MISSING_ATTACHMENT', ' '.join(self.errors(sprites={('brown', 'run'): {}})))
        self.assertEqual(self.errors(sprites={('brown', 'run'): {'hand_r': [100, 40]}}), [])

    def test_expansion_places_patch_at_measured_contact_and_keeps_source_untouched(self):
        beat = dict(self.script['beats'][0], i=0, start=1.2, end=4.2, dur=3, display_end=5)
        before = copy.deepcopy(beat)
        result = expand_beats([beat], enabled=True)
        self.assertEqual(beat, before)
        self.assertEqual(len(result), 2)
        self.assertAlmostEqual(result[1]['start'], 3)
        self.assertEqual(result[0]['display_end'], result[1]['start'])
        self.assertNotIn('emo', result[0])
        self.assertEqual(result[1]['emo'], {'bo': 'soc'})
        self.assertTrue(result[1]['_visual_only'])
        self.assertEqual(result[1]['display_end'], 5)

    def test_contact_needs_room_for_anticipation_and_recovery(self):
        beat = dict(self.script['beats'][0], i=0, start=1, end=1.1, dur=.1, display_end=1.2)
        with self.assertRaisesRegex(ValueError, 'CUE_TIMING'):
            expand_beats([beat], enabled=True)

    def test_no_cue_preserves_legacy_timing(self):
        beats = [{'i': 0, 'start': 1, 'end': 2}]
        self.assertEqual(expand_beats(beats, enabled=False), beats)

    def test_malformed_nested_values_return_errors_instead_of_crashing(self):
        for cue in ({'at': .5, 'act': 'press', 'target_prop': []},
                    {'at': .5, 'emo': {'bo': []}},
                    {'at': .5, 'pose': {'bo': ['sit', []]}},
                    {'at': .5, 'act': 'fall', 'target_prop': 'phone', 'pose': None}):
            with self.subTest(cue=cue):
                self.script['beats'][0]['cue'] = cue
                self.assertTrue(self.errors())


if __name__ == '__main__':
    unittest.main()
