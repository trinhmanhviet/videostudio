"""Blind attention requests use a separate, recoverable CDP conversation scope."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from videostudio.cdp_daemon import ChromeChatGPTBridge, lane_of
from videostudio.core import PermanentError
from videostudio.providers import Pipeline


VIDEO_JOB = '3f2a6c1e-0000-4000-8000-000000000000'
RESPONSE = SimpleNamespace(status_code=200, json=lambda: {'ok': True, 'data': {'pictures': []}})


def pipeline():
    instance = Pipeline.__new__(Pipeline)
    instance.context = SimpleNamespace(job=VIDEO_JOB, text_provider='chatgpt')
    return instance


class AttentionTransportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.picture = Path(self.tmp.name) / 'scene.png'
        self.picture.write_bytes(b'first picture bytes')
        self.pipeline = pipeline()
        env = patch.dict('os.environ', {'VS_LLM_TRANSPORT': 'cdp',
                                       'VS_CDP_DAEMON_URL': 'http://127.0.0.1:8879'})
        env.start()
        self.addCleanup(env.stop)
        post = patch('videostudio.providers.httpx.post', return_value=RESPONSE)
        self.post = post.start()
        self.addCleanup(post.stop)

    def isolated_body(self, prompt='Observe actual attention.', attachments=None):
        result = self.pipeline.llm_json(prompt, lambda: None,
                                        attachments=[self.picture] if attachments is None else attachments,
                                        isolated=True)
        self.assertEqual(result, {'pictures': []})
        return self.post.call_args.kwargs['json']

    def test_isolated_scope_is_separate_stable_and_preserves_original_context(self):
        first = self.isolated_body()
        second = self.isolated_body()
        prefix = 'attention-' + hashlib.sha256(VIDEO_JOB.encode()).hexdigest()[:16] + '-'
        self.assertRegex(first['job_id'], '^' + prefix + '[0-9a-f]{20}$')
        self.assertNotEqual(first['job_id'], VIDEO_JOB)
        self.assertEqual(second, first)
        self.assertEqual(set(first), {'prompt', 'job_id', 'attachments'})
        self.assertEqual(first['prompt'], 'Observe actual attention.')
        self.assertEqual(first['attachments'], [str(self.picture)])
        self.assertEqual(self.pipeline.context.job, VIDEO_JOB)
        self.assertEqual(self.post.call_args.args[0], 'http://127.0.0.1:8879/api/chat')

    def test_changing_any_attachment_bytes_changes_the_isolated_scope(self):
        other = Path(self.tmp.name) / 'other.png'
        other.write_bytes(b'second picture bytes')
        attachments = [self.picture, other]
        first = self.isolated_body(attachments=attachments)['job_id']
        other.write_bytes(b'changed second picture')
        second = self.isolated_body(attachments=attachments)['job_id']
        self.picture.write_bytes(b'changed first picture')
        third = self.isolated_body(attachments=attachments)['job_id']
        self.assertNotEqual(first, second)
        self.assertNotEqual(second, third)
        self.assertEqual(self.pipeline.context.job, VIDEO_JOB)

    def test_identical_picture_bytes_at_another_path_keep_the_same_scope(self):
        first = self.isolated_body()['job_id']
        copy = Path(self.tmp.name) / 'copied-scene.png'
        copy.write_bytes(self.picture.read_bytes())
        self.assertEqual(self.isolated_body(attachments=[copy])['job_id'], first)

    def test_changed_prompt_or_original_job_changes_the_scope(self):
        first = self.isolated_body()['job_id']
        second = self.isolated_body('Observe another question.')['job_id']
        self.pipeline.context.job = 'another-video-job'
        third = self.isolated_body()['job_id']
        self.assertNotEqual(first, second)
        self.assertNotEqual(first, third)
        self.assertEqual(self.pipeline.context.job, 'another-video-job')

    def test_normal_calls_keep_the_original_request_body(self):
        # Ordinary calls must not gain attachment hashing or a new scope.
        missing = Path(self.tmp.name) / 'not-opened.png'
        self.pipeline.llm_json('ordinary', lambda: None, attachments=[missing])
        self.assertEqual(self.post.call_args.kwargs['json'],
                         {'prompt': 'ordinary', 'job_id': VIDEO_JOB, 'attachments': [str(missing)]})
        self.pipeline.llm_json('ordinary', lambda: None)
        self.assertEqual(self.post.call_args.kwargs['json'], {'prompt': 'ordinary', 'job_id': VIDEO_JOB})

    def test_isolated_requests_require_attachments(self):
        for attachments in (None, []):
            with self.subTest(attachments=attachments), self.assertRaises(PermanentError):
                self.pipeline.llm_json('observe', lambda: None, attachments=attachments, isolated=True)
        self.post.assert_not_called()
        self.assertEqual(self.pipeline.context.job, VIDEO_JOB)

    def test_isolated_requests_refuse_non_cdp_transports(self):
        self.pipeline.context.text_provider = None
        for transport in ('gemini', 'extension', 'chrome', 'webauth', 'local'):
            with self.subTest(transport=transport), patch.dict('os.environ', {'VS_LLM_TRANSPORT': transport}):
                with self.assertRaises(PermanentError):
                    self.isolated_body()
        self.post.assert_not_called()
        self.assertEqual(self.pipeline.context.job, VIDEO_JOB)

    def test_isolated_requests_refuse_gemini_selected_in_the_job(self):
        self.pipeline.context.text_provider = 'gemini'
        with self.assertRaises(PermanentError):
            self.isolated_body()
        self.post.assert_not_called()


class AttentionLaneTests(unittest.IsolatedAsyncioTestCase):
    def test_attention_jobs_share_a_dedicated_non_video_lane(self):
        self.assertEqual(lane_of('attention-a-1'), 'attention')
        self.assertEqual(lane_of('attention-b-2'), 'attention')
        self.assertEqual(lane_of(VIDEO_JOB), 'video')

    async def test_send_prompt_starts_the_derived_scope_fresh_but_keeps_video_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            picture = Path(tmp) / 'scene.png'
            picture.write_bytes(b'actual attachment bytes')
            instance = pipeline()
            with patch.dict('os.environ', {'VS_LLM_TRANSPORT': 'cdp',
                                           'VS_CDP_DAEMON_URL': 'http://127.0.0.1:8879'}), \
                    patch('videostudio.providers.httpx.post', return_value=RESPONSE) as post:
                instance.llm_json('Observe.', lambda: None, attachments=[picture], isolated=True)
            isolated_job = post.call_args.kwargs['json']['job_id']
            bridge = ChromeChatGPTBridge.__new__(ChromeChatGPTBridge)
            bridge.note = MagicMock()
            for job, fresh in ((isolated_job, True), (VIDEO_JOB, False)):
                with self.subTest(job=job):
                    bridge.page_ready = AsyncMock(side_effect=RuntimeError('stop before browser access'))
                    with self.assertRaisesRegex(RuntimeError, 'stop before browser access'):
                        await bridge._send_prompt(job, 'request-id', 'marker', 'Observe.', [picture])
                    bridge.page_ready.assert_awaited_once_with(job, 'marker', fresh=fresh)
            self.assertEqual(instance.context.job, VIDEO_JOB)


if __name__ == '__main__':
    unittest.main()
