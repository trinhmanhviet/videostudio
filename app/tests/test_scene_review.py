"""ChatGPT looks at each drawn scene picture; wrong ones are drawn again (scene_review.py)."""
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from videostudio import cdp_images, motion_clips, scene_review
from videostudio.core import Cancelled, digest
from videostudio.providers import Pipeline, scene_image_prompt
from director_fixtures import pin_skills

STYLE = 'Realistic documentary, warm light.'
LOOK = 'Mai: A 31-year-old woman, standing 162 cm tall, teal windbreaker.'


def picture(path, shade):
    Image.new('RGB', (1376, 768), (shade, 90, 120)).save(path)


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name) / 'job'
        self.out.mkdir()
        pin_skills(self.out)
        self.review_root = Path(self.tmp.name) / 'scene-review'
        patcher = patch.object(scene_review, 'SCENE_REVIEW_ROOT', self.review_root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.job = {'id': 'job-1', 'output': str(self.out), 'request': {'content_style': 'news'},
                    'checkpoints': {'script': {'title': 'DARVO'}}}
        self.scenes = [{'narration': f'Câu {i}.', 'visual_prompt': f'{STYLE} | {LOOK} | Wide shot {i}: Mai waits at a red light.',
                        'duration': 3.0, 'character_ids': ['mai']} for i in range(5)]
        for i in range(5):
            picture(self.out / f'images-{i:04}.png', 10 + i)
            (self.out / f'images-{i:04}.checkpoint.json').write_text(json.dumps({'prompt': self.scenes[i]['visual_prompt']}), encoding='utf8')
        self.logs, self.asks, self.redraws = [], [], []
        self.verdicts = {}          # index -> list of verdicts, one per look

    def tearDown(self):
        self.tmp.cleanup()

    def llm_json(self, prompt, check, attachments=None):
        self.asks.append((prompt, list(attachments or [])))
        for path in attachments:
            self.assertTrue(Path(path).is_file())
            self.assertTrue(Path(path).is_relative_to(self.review_root))
        items = json.loads(re.split(r'(?:Pictures|Picture-to-scene data): ', prompt, maxsplit=1)[1].split('\n', 1)[0])
        rows = []
        for item in items:
            queue = self.verdicts.get(item['index'], [])
            ok = queue.pop(0) if queue else True
            rows.append({'index': item['index'], 'ok': ok, 'shows': f'Mai sits astride her scooter ({item["index"]}).' if ok else 'Mai stands in the road between two empty scooters.',
                         'problems': [] if ok else ['She stands beside the scooter instead of riding it.'],
                         'fixed_prompt': '' if ok else 'Medium shot, Mai sits astride her scooter, both hands on the handlebars, waiting at the red light.'})
        return {'pictures': rows}

    def redraw(self, index, scene_text, attempt):
        self.redraws.append((index, scene_text, attempt))
        path = self.out / f'images-{index:04}.png'
        picture(path, 200 + attempt * 10 + index)
        checkpoint = path.with_suffix('.checkpoint.json')
        saved = json.loads(checkpoint.read_text(encoding='utf8'))
        saved.update(review_redraws=attempt, sha256=digest(path))
        checkpoint.write_text(json.dumps(saved), encoding='utf8')

    def run_review(self):
        pipeline = Pipeline.__new__(Pipeline)
        pipeline.llm_json = self.llm_json
        return scene_review.review_and_fix(pipeline, self.job, self.scenes, self.redraw, lambda: None, self.logs.append)


class ReviewTests(Fixture):
    def test_pictures_go_four_at_a_time_and_copies_are_removed(self):
        summary = self.run_review()
        self.assertEqual([len(files) for _, files in self.asks], [4, 1])
        self.assertIn('Wide shot 0: Mai waits at a red light.', self.asks[0][0])
        self.assertNotIn(STYLE, self.asks[0][0])               # only the moment, not the whole style text
        self.assertIn('Redrawing cannot reliably fix these', ' '.join(self.asks[0][0].split()))   # garbled text is no reason to redraw
        self.assertFalse(any(self.review_root.rglob('*.jpg')))
        self.assertEqual(summary['ok'], 5)
        self.assertEqual(self.redraws, [])

    def test_a_wrong_picture_is_drawn_again_from_the_corrected_text_and_checked_again(self):
        self.verdicts = {1: [False, True]}
        summary = self.run_review()
        self.assertEqual(self.redraws, [(1, 'Medium shot, Mai sits astride her scooter, both hands on the handlebars, waiting at the red light.', 1)])
        self.assertEqual(len(self.asks), 3)                     # 4 + 1, then only the new picture
        self.assertEqual(len(self.asks[2][1]), 1)
        self.assertEqual((summary['ok'], summary['redrawn_ok'], summary['still_wrong']), (4, 1, []))
        self.assertIn('scooter (1)', scene_review.shows(self.out, 1, self.out / 'images-0001.png'))

    def test_redraws_stop_after_the_limit_and_the_video_goes_on(self):
        self.verdicts = {2: [False] * 10}
        summary = self.run_review()
        self.assertEqual([r[2] for r in self.redraws], list(range(1, scene_review.MAX_REDRAWS + 1)))
        self.assertEqual(summary['still_wrong'], [3])
        self.assertTrue(any('vẫn chưa ổn' in line for line in self.logs))

    def test_a_finished_review_is_not_asked_again(self):
        self.run_review()
        self.asks.clear()
        self.run_review()
        self.assertEqual(self.asks, [])

    def test_no_chatgpt_leaves_the_pictures_as_they_are(self):
        def broken(prompt, check, attachments=None):
            raise RuntimeError('browser closed')
        pipeline = Pipeline.__new__(Pipeline)
        pipeline.llm_json = broken
        summary = scene_review.review_and_fix(pipeline, self.job, self.scenes, self.redraw, lambda: None, self.logs.append)
        self.assertEqual(summary, {'status': 'unavailable'})
        self.assertEqual(self.redraws, [])

    def test_cancel_still_stops_the_job(self):
        def cancelled(prompt, check, attachments=None):
            raise Cancelled()
        pipeline = Pipeline.__new__(Pipeline)
        pipeline.llm_json = cancelled
        with self.assertRaises(Cancelled):
            scene_review.review_and_fix(pipeline, self.job, self.scenes, self.redraw, lambda: None, self.logs.append)

    def test_a_changed_picture_loses_its_description(self):
        self.run_review()
        picture(self.out / 'images-0000.png', 250)
        self.assertEqual(scene_review.shows(self.out, 0, self.out / 'images-0000.png'), '')


class PromptPieceTests(unittest.TestCase):
    def test_the_corrected_moment_keeps_style_and_looks(self):
        fixed = scene_review.with_scene(f'{STYLE} | {LOOK} | Old moment.', 'New moment.')
        self.assertEqual(fixed, f'{STYLE} | {LOOK} | New moment.')
        self.assertEqual(scene_review.with_scene('Only a scene.', 'New.'), 'New.')
        self.assertEqual(scene_review.moment(f'{STYLE} | {LOOK} | The moment.'), 'The moment.')

    def test_the_chatgpt_browser_may_attach_review_copies_and_only_it_gets_pictures(self):
        from types import SimpleNamespace
        import httpx
        from videostudio import cdp_images
        from videostudio.core import PermanentError
        self.assertIn(cdp_images.SCENE_REVIEW_ROOT, cdp_images.ATTACHMENT_ROOTS)
        pipeline = Pipeline.__new__(Pipeline)
        pipeline.context = SimpleNamespace(job='job-1', text_provider=None)
        sent = []
        def post(url, json, **kwargs):
            sent.append(json)
            return httpx.Response(200, json={'ok': True, 'data': {'pictures': []}})
        with patch.dict('os.environ', {'VS_LLM_TRANSPORT': 'cdp'}), patch('videostudio.providers.httpx.post', post):
            pipeline.llm_json('look', lambda: None, attachments=[Path('a.jpg')])
            pipeline.llm_json('text only', lambda: None)
        self.assertEqual(sent[0]['attachments'], ['a.jpg'])
        self.assertNotIn('attachments', sent[1])
        with patch.dict('os.environ', {'VS_LLM_TRANSPORT': 'extension'}), self.assertRaises(PermanentError):
            pipeline.llm_json('look', lambda: None, attachments=['a.jpg'])

    def test_a_look_never_fixes_a_pose(self):
        sent = scene_image_prompt(f'{STYLE} | {LOOK} | Mai sits astride her scooter.')
        self.assertIn('162 cm tall', sent)
        self.assertNotIn('standing 162', sent)


class MotionUsesTheRealPictureTests(Fixture):
    def test_motion_prompts_describe_what_chatgpt_saw(self):
        # Skills 1.1.0: the motion plan gets "shows"; a picture changed after the review falls back to its own text.
        self.run_review()
        self.job['checkpoints']['script']['scenes'] = [{'narration': s['narration'], 'visual_prompt': s['visual_prompt']} for s in self.scenes]
        scenes = [{'path': str(self.out / f'images-{i:04}.png'), 'duration': 3.0} for i in range(5)]
        picture(self.out / 'images-0004.png', 251)
        asked = []
        pipeline = Pipeline.__new__(Pipeline)
        pipeline.llm_json = lambda prompt, check, attachments=None: asked.append(prompt) or {'scenes': []}
        folder = self.out / 'motion'
        folder.mkdir()
        with patch.object(cdp_images, 'SCENE_REVIEW_ROOT', self.review_root):
            motion_clips.action_prompts(pipeline, self.job, scenes, folder, lambda: None, lambda text: None)
        items = json.loads(asked[0].split('Scenes to plan: ', 1)[1].split('\n', 1)[0])
        self.assertEqual(items[0]['shows'], 'Mai sits astride her scooter (0).')
        self.assertEqual(items[4]['shows'], 'Wide shot 4: Mai waits at a red light.')

    def test_a_video_started_before_the_skills_asks_as_before(self):
        # This fixture explicitly predates all versioned skills, rather than the default pinned 1.1.0.
        import shutil
        shutil.rmtree(self.out / 'director-skills')
        (self.out / 'speech.json').write_text('{}', encoding='utf-8')
        self.run_review()
        self.job['checkpoints']['script']['scenes'] = [{'narration': s['narration'], 'visual_prompt': s['visual_prompt']} for s in self.scenes]
        scenes = [{'path': str(self.out / f'images-{i:04}.png'), 'duration': 3.0} for i in range(5)]
        picture(self.out / 'images-0004.png', 251)           # scene 5 changed after the review: back to the script text
        asked = []
        pipeline = Pipeline.__new__(Pipeline)
        pipeline.llm_json = lambda prompt, check: asked.append(prompt) or {'scenes': []}
        folder = self.out / 'motion'
        folder.mkdir()
        motion_clips.action_prompts(pipeline, self.job, scenes, folder, lambda: None, lambda text: None)
        items = json.loads(asked[0].split('Scenes: ', 1)[1])
        self.assertEqual(items[0]['picture'], 'As drawn: Mai sits astride her scooter (0).')
        self.assertTrue(items[4]['picture'].startswith(STYLE))


if __name__ == '__main__':
    unittest.main()
