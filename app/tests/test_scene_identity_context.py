import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image
from videostudio import scene_review


class Director:
    def __init__(self, modern=True): self.modern = modern
    def manifest(self): return {'identity-context-test': 1}
    def has(self, name): return self.modern and name == 'shared/attention-control.md'
    def request(self, name, **values): return values['scenes']


class IdentityContextTests(unittest.TestCase):
    def test_a_changed_character_appearance_invalidates_the_review(self):
        first = scene_review.review_context(Director(), {}, 'He listens.', 'Style | A young black-haired man. | He listens.')
        second = scene_review.review_context(Director(), {}, 'He listens.', 'Style | An older grey-haired man. | He listens.')
        self.assertEqual(first['appearance'], 'A young black-haired man.')
        self.assertNotEqual(first['review_key'], second['review_key'])

    def test_legacy_reviews_keep_their_existing_context(self):
        first = scene_review.review_context(Director(False), {}, 'He listens.', 'Style | Young man. | He listens.')
        second = scene_review.review_context(Director(False), {}, 'He listens.', 'Style | Older man. | He listens.')
        self.assertNotIn('appearance', first)
        self.assertEqual(first['review_key'], second['review_key'])

    def test_picture_reviewer_receives_the_expected_appearance(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            Image.new('RGB', (64, 36)).save(out / 'images-0000.png')
            calls = []
            def llm(prompt, check, attachments=None):
                calls.extend(json.loads(prompt)); return {'pictures': []}
            scene = {'narration': 'The investigator listens.',
                     'visual_prompt': 'Cinematic style. | Investigator: 39, short black hair, clean-shaven, grey jacket. | He listens.'}
            with patch.object(scene_review.skill_loader, 'for_job', return_value=Director()), patch.object(scene_review, 'SCENE_REVIEW_ROOT', out / 'attachments'):
                scene_review.review_and_fix(SimpleNamespace(llm_json=llm), {'id':'test','output':tmp}, [scene], lambda *args:None,
                                           lambda:None, lambda text:None, plan={0:{}})
            self.assertEqual(calls[0]['appearance'], 'Investigator: 39, short black hair, clean-shaven, grey jacket.')


if __name__ == '__main__': unittest.main()
