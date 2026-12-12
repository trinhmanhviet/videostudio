"""Compile measured fixture WAVs through the real engine, without GPU or speech."""
import json
from test_memestudio_consistency import EpisodeFixture


class CueRenderTests(EpisodeFixture):
    def test_contact_changes_owner_midbeat_and_preserves_other_props(self):
        self.script['compiler_version'] = 'meme-cues-v1'
        self.script['cast']['con'] = dict(self.script['cast']['bo'], costume='ao_phong_xanh')
        self.script['scenes']['room']['cast'].append('con')
        self.script['props'] = {'cup': {'asset': 'coffee_cup', 'label': 'Cup'},
                                'phone': {'asset': 'smartphone', 'label': 'Phone'}}
        self.voices[0]['duration'] = 2
        self.script['beats'][0].update(
            props={'cup': {'placement': 'held', 'owner': 'bo'}, 'phone': {'placement': 'table'}},
            cue={'at': .5, 'act': 'transfer', 'actor_id': 'bo', 'target_prop': 'cup',
                 'props': {'cup': {'placement': 'held', 'owner': 'con'}}})
        self.save()
        result = self.run_engine()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        staging = json.loads((self.episode / 'staging.json').read_text(encoding='utf8'))
        visual = staging.get('visual_beats', [])
        self.assertEqual(len(visual), 4)
        self.assertEqual(visual[0]['_prop_states']['cup']['owner'], 'bo')
        self.assertEqual(visual[1]['_prop_states']['cup']['owner'], 'con')
        self.assertIn('phone', visual[1]['_prop_states'])
        self.assertEqual(visual[2]['_prop_states']['cup']['owner'], 'con')
        html = (self.episode / 'index.html').read_text(encoding='utf8')
        self.assertEqual(html.count('<audio id="v'), 3)

    def test_single_press_emits_one_contact_click_not_a_wav_length_loop(self):
        self.script['compiler_version'] = 'meme-cues-v1'
        self.script['cast']['con'] = dict(self.script['cast']['bo'], costume='ao_phong_xanh')
        self.script['scenes']['room']['cast'].insert(0, 'con')
        self.script['props'] = {'phone': {'asset': 'smartphone', 'label': 'Phone'}}
        self.voices[0]['duration'] = 2
        self.script['beats'][0].update(props={'phone': {'placement': 'held', 'owner': 'con'}},
                                      cue={'at': .5, 'act': 'press', 'target_prop': 'phone'})
        self.save()
        result = self.run_engine()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        events = json.loads((self.episode / 'sfx.json').read_text(encoding='utf8'))['events']
        clicks = [e for e in events if e['asset'] == 'click' and e['t'] < 2.3]
        self.assertEqual(len(clicks), 1)
        self.assertAlmostEqual(clicks[0]['t'], 1.3, places=3)

    def test_held_prop_has_independent_drawn_sprite_attachment(self):
        self.script['compiler_version'] = 'meme-cues-v1'
        self.script['props'] = {'cup': {'asset': 'coffee_cup', 'label': 'Cup'}}
        self.script['beats'][0].update(pose={'bo': ['run', 'right']},
                                      props={'cup': {'placement': 'held', 'owner': 'bo'}})
        self.save()
        result = self.run_engine()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        html = (self.episode / 'index.html').read_text(encoding='utf8')
        self.assertIn('id="block_0000_bo_sprite_grip"', html)
        self.assertIn('block_0000_sprite_prop_cup_0', html)
