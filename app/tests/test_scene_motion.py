"""Tạo lại video một cảnh (scene_motion.py): the clip is made right away, under the shared worker lock, from the scene
as the next export will see it, and the owner watches it on the scene page."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_scene_editor import ready_job, picture
from videostudio.scene_editor import SceneEditor
from videostudio.scene_motion import SceneMotionJobs


class FakePipeline:
    def __init__(self):
        self.calls = []
        self.context = SimpleNamespace(job=None, text_provider=None)

    def _with_comfy_hold(self, job, stage, fn, check):
        return fn(job, check)


class SceneMotionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store, job = ready_job(self.tmp.name)
        with self.store.db() as c:
            c.execute('UPDATE jobs SET request=? WHERE id=?', (json.dumps(dict(job['request'], motion_mode='h3')), job['id']))
        self.job = self.store.get(job['id'])
        self.editor = SceneEditor(self.store)
        self.pipeline = FakePipeline()
        self.jobs = SceneMotionJobs(self.store, self.editor, self.pipeline)

    def test_queued_clip_refuses_a_source_image_changed_before_execution(self):
        view=self.editor.view(self.job['id']);row=view['scenes'][0]
        task=self.jobs.start(self.job['id'],0,expected_image_sha256=row['image_sha256'],editor_version=view['version'])
        self.editor.replace(self.job['id'],row['scene_id'],picture('green'),'cover',view['version'])
        with patch('videostudio.motion_clips.attach') as attach:
            self.assertTrue(self.jobs.step('owner'))
            attach.assert_not_called()
        self.assertEqual(self.jobs.get(task['id'])['state'],'failed')
        self.assertIn('đổi',self.jobs.get(task['id'])['error'])

    def test_a_retake_is_queued_with_the_owners_prompt_and_made_from_the_chosen_picture(self):
        view = self.editor.view(self.job['id'])
        self.editor.replace(self.job['id'], view['scenes'][1]['scene_id'], picture('green'), 'cover', view['version'])
        task = self.jobs.start(self.job['id'], 1, 'The crowd surges across the bridge.')
        self.assertEqual((task['state'], task['attempt'], task['prompt']), ('queued', 1, 'The crowd surges across the bridge.'))
        overrides = json.loads((Path(self.job['output']) / 'motion' / 'overrides.json').read_text(encoding='utf-8'))
        self.assertEqual(overrides, {'1': {'prompt': 'The crowd surges across the bridge.', 'attempt': 1}})
        seen = {}

        def attach(pipeline, job, scenes, wide, check, only=None, on_log=None):
            seen.update(only=only, paths=[s['path'] for s in scenes], context=pipeline.context.job)
            return [dict(s, motion_clip='clip.mp4') if i == only else s for i, s in enumerate(scenes)]
        with patch('videostudio.motion_clips.attach', side_effect=attach):
            self.assertTrue(self.jobs.step('owner'))
        self.assertEqual(seen['only'], 1)
        self.assertEqual(seen['paths'][1], self.editor.view(self.job['id'])['scenes'][1]['image_path'])   # the new picture
        self.assertEqual(seen['context'], self.job['id'])
        self.assertIsNone(self.pipeline.context.job)
        self.assertEqual(self.jobs.latest(self.job['id'])[1]['state'], 'completed')
        self.assertFalse(self.jobs.step('owner'))                                     # nothing left

    def test_a_clip_h3_could_not_make_is_reported_with_the_reason(self):
        self.jobs.start(self.job['id'], 0)

        def attach(pipeline, job, scenes, wide, check, only=None, on_log=None):
            on_log('Cảnh 1: H3 chưa làm được clip (RuntimeError: Insufficient free VRAM); giữ ảnh lia/zoom.')
            return scenes
        with patch('videostudio.motion_clips.attach', side_effect=attach):
            self.jobs.step('owner')
        latest = self.jobs.latest(self.job['id'])[0]
        self.assertEqual(latest['state'], 'failed')
        self.assertIn('Insufficient free VRAM', latest['error'])

    def test_refused_while_the_video_runs_twice_for_one_scene_or_without_h3(self):
        self.jobs.start(self.job['id'], 0)
        with self.assertRaisesRegex(ValueError, 'đang được làm clip'):
            self.jobs.start(self.job['id'], 0)
        with self.assertRaisesRegex(ValueError, 'Không có cảnh'):
            self.jobs.start(self.job['id'], 7)
        with self.store.db() as c:
            c.execute("UPDATE jobs SET state='running' WHERE id=?", (self.job['id'],))
        with self.assertRaisesRegex(ValueError, 'đang chạy'):
            self.jobs.start(self.job['id'], 1)
        with self.store.db() as c:
            c.execute("UPDATE jobs SET state='completed',request=? WHERE id=?", (json.dumps(dict(self.job['request'], motion_mode='still')), self.job['id']))
        with self.assertRaisesRegex(ValueError, 'không dùng chuyển động thật'):
            self.jobs.start(self.job['id'], 1)

    def test_the_worker_lock_is_shared(self):
        self.jobs.start(self.job['id'], 0)
        self.assertTrue(self.store.lock('someone-else'))
        self.assertFalse(self.jobs.step('owner'))                                     # a video job holds the lock
        self.assertEqual(self.jobs.latest(self.job['id'])[0]['state'], 'queued')


if __name__ == '__main__':
    unittest.main()
