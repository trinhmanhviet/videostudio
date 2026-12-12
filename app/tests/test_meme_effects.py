import unittest
from memestudio.engine.scene_fx import validate_effects, layer


class EffectTests(unittest.TestCase):
    def test_rejects_unknown_assets_actors_and_invalid_timing(self):
        script = {'scenes': {'yard': {'cast': ['bo']}}, 'beats': [
            {'scene': 'yard', 'fx': [{'kind': 'flames', 'actor': 'bo', 'at': .25}]}]}
        self.assertEqual(validate_effects(script, {'flames': 'asset.png'}), [])
        for patch in ({'kind': 'unknown'}, {'actor': 'missing'}, {'at': float('nan')}):
            old = dict(script['beats'][0]['fx'][0]);script['beats'][0]['fx'][0].update(patch)
            self.assertTrue(validate_effects(script, {'flames': 'asset.png'}))
            script['beats'][0]['fx'][0] = old

    def test_uses_original_wav_timing_once_across_cue_segments(self):
        beat = {'i': 0, 'start': 1, 'dur': 4, 'display_end': 6,
                'fx': [{'kind': 'flames', 'actor': 'bo', 'at': .25}]}
        scene = {'id': 'block_0000', 'beats': [{'i': 0}, {'i': '0_cue'}], 'end': 6}
        js, sfx = [], []
        html = layer(scene, 'bo', [beat], {'flames': 'asset.png'}, lambda p,n:n, js, sfx)
        self.assertEqual(html.count('<img'), 1)
        self.assertIn('data-start="2.000"', html)
        self.assertIn('data-duration="4.000"', html)
        self.assertEqual(sfx, [('whoosh', 2, .65)])
