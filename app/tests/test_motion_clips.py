"""Chuyển động thật: MiniMax H3 clips per news/case scene (motion_clips.py) and their use in media.visual_track."""
import io
import json
import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from PIL import Image

from videostudio import media, motion_clips
from videostudio.core import Cancelled, validate_request
from videostudio.providers import Pipeline


def make_clip(path, seconds, size=(1344, 768), fps=24):
    media.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'testsrc=size={size[0]}x{size[1]}:rate={fps}:duration={seconds}',
               '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', path], lambda: None)
    return Path(path)


def noisy_clip(path, good, noise, size=(1344, 768), fps=24):
    """A clip that turns into brown noise, the way a long H3 clip can end."""
    graph = (f'testsrc=size={size[0]}x{size[1]}:rate={fps}:duration={good}[a];'
             f'color=c=0x4a3a30:size={size[0]}x{size[1]}:rate={fps}:duration={noise},noise=alls=40:allf=t,format=yuv420p[b];'
             '[a][b]concat=n=2:v=1:a=0[v]')
    media.run(['ffmpeg', '-v', 'error', '-y', '-filter_complex', graph, '-map', '[v]',
               '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', path], lambda: None)
    return Path(path)


def video_info(path):
    data = media.probe(path)
    video = next(s for s in data['streams'] if s['codec_type'] == 'video')
    num, den = video['avg_frame_rate'].split('/')
    return video['width'], video['height'], float(num) / float(den), float(data['format']['duration'])


class FramesAndRequestTests(unittest.TestCase):
    def test_frames_follow_the_scene_within_h3_range(self):
        self.assertEqual(motion_clips.frames_for(3.2), 124)        # short scene: a 5 s clip, cut later
        self.assertEqual(motion_clips.frames_for(7.7), 192)        # 184.8 -> 185 -> next 17k+5
        self.assertEqual(motion_clips.frames_for(9.9), 243)
        self.assertEqual(motion_clips.frames_for(12.16), 243)      # longer scenes: 10 s clip, then the held frame
        self.assertEqual(motion_clips.frames_for(48.9), 243)
        for seconds in (1, 5.2, 7.7, 9.9, 14.2):
            self.assertEqual((motion_clips.frames_for(seconds) - 5) % 17, 0)
            self.assertGreaterEqual(motion_clips.frames_for(seconds) / 24, min(seconds, 10))

    def base(self, **extra):
        return {'idea': 'Một kịch bản.', 'voice_id': 'voice', 'duration_seconds': 60, **extra}

    def test_request_accepts_h3_for_news_and_keeps_old_payloads_unchanged(self):
        self.assertEqual(validate_request(self.base(motion_mode='h3', workflow_mode='provided_narration'))['motion_mode'], 'h3')
        self.assertEqual(validate_request(self.base(motion_mode='still'))['motion_mode'], 'still')
        self.assertNotIn('motion_mode', validate_request(self.base()))

    def test_request_refuses_unknown_mode_and_story_or_meme(self):
        with self.assertRaises(ValueError):
            validate_request(self.base(motion_mode='veo'))
        with self.assertRaises(ValueError):
            validate_request(self.base(motion_mode='h3', workflow_mode='meme', duration_seconds=60))
        with self.assertRaises(ValueError):
            validate_request(self.base(motion_mode='h3', workflow_mode='story_narration', story_snapshot='a' * 64))

    def test_the_shared_workflow_holds_the_chosen_settings(self):
        flow = motion_clips.workflow()
        self.assertEqual(flow['1']['inputs']['unet_name'], 'minimax_h3_fl2va_pruned_int8_convrot.safetensors')   # H3's own model
        self.assertEqual(flow['4']['inputs']['lora_name'], 'h3\\minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors')
        self.assertEqual((flow['11']['inputs']['steps'], flow['38']['inputs']['steps'], flow['38']['inputs']['denoise']), (8, 3, 0.3))
        self.assertEqual((flow['21']['inputs']['shift_video'], flow['21']['inputs']['shift_audio']), (12, 3))
        self.assertEqual(flow['8']['inputs']['format.codec.encoding.crf'], 10.0)
        h3 = flow['6']['inputs']
        self.assertEqual((h3['width'], h3['height'], h3['length'], h3['ref_images.ref_image_0']), (['29', 1], ['30', 1], ['20', 1], ['31', 0]))
        self.assertEqual((flow['32']['inputs']['image'], flow['36']['inputs']['image']), (['31', 0], ['31', 0]))
        self.assertEqual(flow['13']['inputs']['samples'], ['39', 0])                     # the picture comes from the second pass
        self.assertIn(('loras', flow['4']['inputs']['lora_name']), motion_clips.models(flow))
        self.assertIn(('latent_upscale_models', 'minimax_h3_latent_upscaler_2d_conv_v1_fp16.safetensors'), motion_clips.models(flow))
        self.assertIn(('vae', 'minimax_h3_audio_vae_fp32.safetensors'), motion_clips.models(flow))

    def test_the_prompt_keeps_the_picture_and_asks_for_no_fire(self):
        prompt = motion_clips.workflow()['6']['inputs']['prompt']
        self.assertIn('image 1', prompt)
        self.assertIn('No speech, no music', prompt)
        for word in ('flame', 'smoke', 'fire', 'narration'):    # these made H3 light fires and smear a whole clip
            self.assertNotIn(word, prompt.lower())

    def test_any_picture_shape_becomes_about_one_megapixel_in_steps_of_32(self):
        flow = motion_clips.workflow()

        def size(width, height, first=False):     # the workflow's own ComfyMathExpression nodes
            nodes = ('29', '30', '25') if first else ('27', '28', '26')
            names = {'a': width, 'b': height, 'c': flow[nodes[2]]['inputs']['value'], 'max': max, 'round': round, 'sqrt': math.sqrt}
            return tuple(eval(flow[node]['inputs']['expression'], {'__builtins__': {}}, names) for node in nodes[:2])
        self.assertEqual(size(1344, 768), (1344, 768))     # what videostudio sends: kept as is
        self.assertEqual(size(768, 1344), (768, 1344))
        self.assertEqual(size(1376, 768), (1344, 768))
        self.assertEqual(size(1080, 1920), (768, 1344))    # a phone picture
        self.assertEqual(size(3840, 2160), (1344, 768))    # a huge one cannot overload the card
        width, height = size(8000, 6000)
        self.assertLessEqual(width * height, 1344 * 800)
        self.assertEqual(size(1344, 768, first=True), (736, 416))   # the motion pass

    def test_graph_fills_in_the_scene_and_the_seconds_give_back_the_frames(self):
        flow = motion_clips.workflow()
        graph = motion_clips.graph(flow, 'videostudio/motion/j/x.png', 243, 7, 'videostudio/j-motion-0001')
        self.assertEqual(graph['5']['inputs']['image'], 'videostudio/motion/j/x.png')
        self.assertEqual(graph['9']['inputs']['noise_seed'], 7)
        self.assertEqual(graph['8']['inputs']['filename_prefix'], 'videostudio/j-motion-0001')
        self.assertEqual(flow['5']['inputs']['image'], 'example.png')                  # the shared copy is untouched
        expression = flow['20']['inputs']['expression']
        for frames in range(motion_clips.MIN_FRAMES, motion_clips.MAX_FRAMES + 1, 17):
            seconds = motion_clips.graph(flow, 'x.png', frames, 1, 'p')['19']['inputs']['value']
            self.assertEqual(eval(expression, {'__builtins__': {}}, {'a': seconds, 'max': max, 'round': round}), frames)

    def test_a_broken_workflow_file_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            broken = Path(folder) / 'w.json'
            broken.write_text(json.dumps({'8': {'class_type': 'SaveImage', 'inputs': {}}}))
            with patch.object(motion_clips, 'WORKFLOW', broken), self.assertRaises(motion_clips.PermanentError):
                motion_clips.workflow()


class AttachTests(unittest.TestCase):
    """attach() with the real comfy_asset against a fake ComfyUI."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.pipeline = Pipeline(SimpleNamespace(root=self.root))
        self.pipeline.gpu_ownership = self.root / 'gpu.json'
        self.logs = []
        self.pipeline.store = SimpleNamespace(log=lambda job, stage, text: self.logs.append(text))
        self.job = {'id': '0a5c1f9e-8f0e-4a51-9df2-1c7b0f7d2a11', 'output': str(self.root),
                    'checkpoints': {'script': {'scenes': [{'narration': 'Cảnh một.'}, {'narration': 'Cảnh hai.'}]}}}
        self.scenes = []
        for index in range(2):
            picture = self.root / f'images-{index:04}.png'
            Image.new('RGB', (1376, 768), (40 * index, 90, 140)).save(picture)
            self.scenes.append({'path': str(picture), 'duration': 3.0 + index, 'image_provider': 'comfy'})
        self.clip_bytes = make_clip(self.root / 'source.mp4', 5.2).read_bytes()
        self.graphs, self.uploads, self.fail_prompts = {}, [], False
        self.real_client = httpx.Client
        if self.legacy:
            # A video started before the director skills (2026-12-08): the one-message 1.0.0 flow, no Video QA.
            (self.root / 'speech.json').write_text('{}', encoding='utf-8')

    legacy = True

    def tearDown(self):
        self.temp.cleanup()

    def handle(self, request):
        path = request.url.path
        if path.startswith('/models/'):
            folder = path.rsplit('/', 1)[1]
            return httpx.Response(200, json=[name for kind, name in motion_clips.models(motion_clips.workflow()) if kind == folder])
        if path.startswith('/object_info/'):
            kind = path.rsplit('/', 1)[1]
            return httpx.Response(200, json={} if kind in getattr(self, 'absent_nodes', ()) else {kind: {}})
        if path == '/upload/image':
            body = request.content
            name = next(part.split(b'"')[0].decode() for part in body.split(b'filename="')[1:])
            self.uploads.append(name)
            return httpx.Response(200, json={'name': name, 'subfolder': 'videostudio/motion/' + self.job['id'], 'type': 'input'})
        if path == '/queue':
            if getattr(self, 'busy_queues', 0):
                self.busy_queues -= 1
                return httpx.Response(200, json={'queue_running': [[1, 'foreign']], 'queue_pending': []})
            return httpx.Response(200, json={'queue_running': [], 'queue_pending': []})
        if path == '/system_stats':
            return httpx.Response(200, json={'devices': [{'vram_free': 20 * 1024 ** 3, 'torch_vram_total': 0}]})
        if path == '/free':
            return httpx.Response(200, json={})
        if path == '/prompt':
            graph = json.loads(request.content)['prompt']
            pid = 'p%d' % (len(self.graphs) + 1)
            self.graphs[pid] = graph
            return httpx.Response(200, json={'prompt_id': pid})
        if path.startswith('/history/'):
            pid = path.rsplit('/', 1)[1]
            graph = self.graphs.get(pid)
            if not graph:
                return httpx.Response(200, json={})
            if self.fail_prompts:
                return httpx.Response(200, json={pid: {'prompt': [1, pid, graph], 'status': {'status_str': 'error'}, 'outputs': {}}})
            folder, name = graph['8']['inputs']['filename_prefix'].rsplit('/', 1)
            return httpx.Response(200, json={pid: {
                'prompt': [1, pid, graph], 'status': {'status_str': 'success'},
                'outputs': {'8': {'images': [{'type': 'output', 'subfolder': folder, 'filename': name + '_00001_.mp4'}], 'animated': [True]}}}})
        if path == '/view':
            if request.url.params.get('type') == 'input':
                return httpx.Response(404)
            return httpx.Response(200, content=self.clip_bytes)
        return httpx.Response(404, json={})

    def client(self):
        transport = httpx.MockTransport(self.handle)
        return patch('httpx.Client', side_effect=lambda **kw: self.real_client(**{k: v for k, v in kw.items() if k != 'trust_env'}, transport=transport))

    def test_each_scene_gets_a_clip_and_a_second_render_reuses_them(self):
        with self.client():
            out = motion_clips.attach(self.pipeline, self.job, self.scenes, True, lambda: None)
        self.assertEqual(len(self.graphs), 2)
        self.assertTrue(all(Path(s['motion_clip']).is_file() for s in out))
        self.assertAlmostEqual(out[0]['motion_seconds'], 5.2, delta=0.1)
        first = self.graphs['p1']
        self.assertAlmostEqual(first['19']['inputs']['value'] * 24, 124)
        self.assertEqual(first['6']['inputs']['prompt'], motion_clips.workflow()['6']['inputs']['prompt'])
        self.assertNotIn('Cảnh một.', json.dumps(first, ensure_ascii=False))       # the narration is not sent any more
        self.assertNotEqual(first['9']['inputs']['noise_seed'], self.graphs['p2']['9']['inputs']['noise_seed'])
        self.assertEqual(len(self.uploads), 2)
        with self.client():
            again = motion_clips.attach(self.pipeline, self.job, self.scenes, True, lambda: None)
        self.assertEqual(len(self.graphs), 2)                      # nothing redrawn
        self.assertEqual([s['motion_clip'] for s in again], [s['motion_clip'] for s in out])

    def test_chatgpt_writes_one_action_prompt_per_scene_and_it_is_kept(self):
        self.job['checkpoints']['script']['scenes'][0]['visual_prompt'] = 'A Viking on a bridge with an axe.'
        asked = []

        def llm_json(prompt, check):
            asked.append(prompt)
            return {'scenes': [{'index': 0, 'prompt': 'The Viking on the bridge swings his axe down onto the nearest shield.'},
                               {'index': 1, 'prompt': 'The crowd surges forward across the planks toward the camera.'}]}
        self.pipeline.llm_json = llm_json
        with self.client():
            out = motion_clips.attach(self.pipeline, self.job, self.scenes, True, lambda: None)
            motion_clips.attach(self.pipeline, self.job, self.scenes, True, lambda: None)
        self.assertEqual(len(asked), 1)                                     # the second render reuses the saved prompts
        self.assertIn('A Viking on a bridge with an axe.', asked[0])
        self.assertIn('Cảnh một.', asked[0])
        self.assertIn('ONE clear main action', asked[0])
        self.assertEqual(self.graphs['p1']['6']['inputs']['prompt'], 'The Viking on the bridge swings his axe down onto the nearest shield.')
        self.assertEqual(self.graphs['p2']['6']['inputs']['prompt'], 'The crowd surges forward across the planks toward the camera.')
        self.assertEqual(len(self.graphs), 2)
        self.assertTrue(all('motion_clip' in s for s in out))

    def test_without_chatgpt_the_calm_prompt_is_used(self):
        def llm_json(prompt, check):
            raise RuntimeError('ChatGPT tab closed')
        self.pipeline.llm_json = llm_json
        with self.client():
            out = motion_clips.attach(self.pipeline, self.job, self.scenes, True, lambda: None)
        self.assertTrue(all('motion_clip' in s for s in out))
        self.assertEqual(self.graphs['p1']['6']['inputs']['prompt'], motion_clips.workflow()['6']['inputs']['prompt'])
        self.assertTrue(any('dùng lời nhắc êm mặc định' in line for line in self.logs))

    def test_a_scene_chatgpt_skipped_keeps_the_calm_prompt(self):
        self.pipeline.llm_json = lambda prompt, check: {'scenes': [{'index': 1, 'prompt': 'The crowd surges forward across the planks.'}]}
        with self.client():
            motion_clips.attach(self.pipeline, self.job, self.scenes, True, lambda: None)
        self.assertEqual(self.graphs['p1']['6']['inputs']['prompt'], motion_clips.workflow()['6']['inputs']['prompt'])
        self.assertEqual(self.graphs['p2']['6']['inputs']['prompt'], 'The crowd surges forward across the planks.')
        self.assertTrue(any('bỏ sót 1 cảnh' in line for line in self.logs))

    def test_a_retake_redoes_only_that_scene_with_a_new_seed_and_the_owners_prompt(self):
        with self.client():
            motion_clips.attach(self.pipeline, self.job, self.scenes, True, lambda: None)
            self.assertEqual(len(self.graphs), 2)
            entry = motion_clips.request_retake(self.root / 'motion', 1, 'The crowd rushes across the bridge.')
            out = motion_clips.attach(self.pipeline, self.job, self.scenes, True, lambda: None)
        self.assertEqual(entry, {'prompt': 'The crowd rushes across the bridge.', 'attempt': 1})
        self.assertEqual(len(self.graphs), 3)                                # scene 1 kept its clip
        retake = self.graphs['p3']
        self.assertEqual(retake['6']['inputs']['prompt'], 'The crowd rushes across the bridge.')
        self.assertEqual(retake['9']['inputs']['noise_seed'], motion_clips.seed_for(self.job['id'], 1, 1))
        self.assertNotEqual(retake['9']['inputs']['noise_seed'], self.graphs['p2']['9']['inputs']['noise_seed'])
        rows = motion_clips.scene_clips(self.root, 2)
        self.assertEqual(rows[1]['clip'], out[1]['motion_clip'])
        self.assertEqual((rows[1]['prompt'], rows[1]['retake']), ('The crowd rushes across the bridge.', 1))

    def test_only_one_scene_is_made_for_the_scene_page(self):
        lines = []
        with self.client():
            out = motion_clips.attach(self.pipeline, self.job, self.scenes, True, lambda: None, only=1, on_log=lines.append)
        self.assertEqual(len(self.graphs), 1)
        self.assertNotIn('motion_clip', out[0])
        self.assertIn('motion_clip', out[1])
        self.assertFalse(any(line.startswith('Chuyển động thật') for line in lines))   # no whole-video summary

    def test_an_exported_video_keeps_its_parents_seeds(self):
        self.job['checkpoints']['images'] = {'motion_seed_job': 'parent-job'}
        with self.client():
            motion_clips.attach(self.pipeline, self.job, self.scenes, True, lambda: None)
        self.assertEqual(self.graphs['p1']['9']['inputs']['noise_seed'], motion_clips.seed_for('parent-job', 0))
        self.assertEqual(motion_clips.seed_for('parent-job', 0), motion_clips.seed_for('parent-job', 0, 0))

    def test_a_busy_comfyui_is_waited_for_once(self):
        self.busy_queues = 1
        with self.client(), patch.object(motion_clips, 'RETRY_WAIT', 0):
            out = motion_clips.attach(self.pipeline, self.job, self.scenes[:1], True, lambda: None)
        self.assertIn('motion_clip', out[0])
        self.assertTrue(any('chưa sẵn sàng' in line for line in self.logs))

    def test_noise_at_the_end_of_a_clip_is_cut_off(self):
        self.clip_bytes = noisy_clip(self.root / 'noisy.mp4', good=4.0, noise=1.2).read_bytes()
        with self.client():
            out = motion_clips.attach(self.pipeline, self.job, self.scenes[:1], True, lambda: None)
        self.assertAlmostEqual(out[0]['motion_seconds'], 3.75, delta=0.1)
        self.assertTrue(any('bị nhiễu từ giây' in line for line in self.logs))

    def test_a_clip_that_is_all_noise_keeps_the_pan_zoom(self):
        self.clip_bytes = noisy_clip(self.root / 'noisy.mp4', good=0.2, noise=5.0).read_bytes()
        with self.client():
            out = motion_clips.attach(self.pipeline, self.job, self.scenes[:1], True, lambda: None)
        self.assertNotIn('motion_clip', out[0])

    def test_vertical_video_sends_a_vertical_first_frame(self):
        sent = []

        def first_frame(source, size, flow=False):
            png = real(source, size, flow)
            with Image.open(io.BytesIO(png)) as picture:
                sent.append(picture.size)
            return png
        real = motion_clips.first_frame
        with self.client(), patch.object(motion_clips, 'first_frame', side_effect=first_frame):
            motion_clips.attach(self.pipeline, self.job, self.scenes[:1], False, lambda: None)
            motion_clips.attach(self.pipeline, {**self.job, 'output': str(self.root / 'wide')}, self.scenes[:1], True, lambda: None)
        self.assertEqual(sent, [(768, 1344), (1344, 768)])

    def test_a_comfyui_without_a_workflow_node_leaves_the_video_as_usual(self):
        self.absent_nodes = {'ComfyMathExpression'}
        with self.client():
            out = motion_clips.attach(self.pipeline, self.job, self.scenes, True, lambda: None)
        self.assertEqual(out, self.scenes)
        self.assertFalse(self.graphs)
        self.assertTrue(any('node ComfyMathExpression' in line for line in self.logs))

    def test_failed_clips_keep_the_pan_zoom_and_stop_trying_after_three(self):
        self.fail_prompts = True
        scenes = self.scenes + [dict(self.scenes[0]) for _ in range(3)]
        self.job['checkpoints'] = {}
        with self.client():
            out = motion_clips.attach(self.pipeline, self.job, scenes, True, lambda: None)
        self.assertEqual(out, scenes)
        self.assertEqual(len(self.graphs), motion_clips.GIVE_UP_AFTER)
        self.assertTrue(any('các cảnh còn lại dùng ảnh lia/zoom' in line for line in self.logs))
        self.assertFalse(list(self.root.glob('images-motion-*-receipt.json')))   # a later render tries afresh

    def test_missing_models_leave_the_video_as_usual(self):
        def handle(request):
            if request.url.path.startswith('/models/'):
                return httpx.Response(200, json=[])
            return self.handle(request)
        transport = httpx.MockTransport(handle)
        with patch('httpx.Client', side_effect=lambda **kw: self.real_client(**{k: v for k, v in kw.items() if k != 'trust_env'}, transport=transport)):
            out = motion_clips.attach(self.pipeline, self.job, self.scenes, True, lambda: None)
        self.assertEqual(out, self.scenes)
        self.assertFalse(self.graphs)
        self.assertTrue(any('ComfyUI thiếu' in line for line in self.logs))

    def test_cancel_stops_the_job(self):
        def check():
            raise Cancelled()
        with self.client(), self.assertRaises(Cancelled):
            motion_clips.attach(self.pipeline, self.job, self.scenes, True, check)


class DirectedAttachTests(AttachTests):
    """The same clips for a video with director skills 1.1.0: motion plan, prompts from the real pictures, Video QA."""
    legacy = False
    # These two check the one-message 1.0.0 request; the 1.1.0 requests are covered below and in test_sequence_plan.
    test_chatgpt_writes_one_action_prompt_per_scene_and_it_is_kept = None
    test_a_scene_chatgpt_skipped_keeps_the_calm_prompt = None

    def test_planned_prompts_then_video_qa_makes_a_broken_clip_once_more(self):
        from videostudio import cdp_images
        retake = ('The crowd stays on the bridge and only the front row takes one careful step forward while the camera stays still. ' * 3).strip()
        asked = []

        def llm_json(prompt, check, attachments=None):
            kind = 'plan' if 'Scenes to plan: ' in prompt else 'review' if 'Clips: ' in prompt else 'prompts'
            asked.append((kind, len(attachments or [])))
            if kind == 'plan':
                return {'scenes': [{'index': i, 'camera_move': ('static', 'push_in')[i], 'move_reason': 'Keeps the action readable.',
                                    'subject_motion': 'person', 'action': 'The crowd steps forward across the planks.',
                                    'end_frame': 'The crowd stands closer.', 'exception_reason': ''} for i in range(2)]}
            if kind == 'prompts':
                return {'scenes': [{'index': i, 'prompt': (f'Scene {i}: the crowd on the bridge steps forward together. ' * 6).strip()} for i in range(2)]}
            clips = json.loads(prompt.split('Clips: ', 1)[1].split('\n', 1)[0])
            return {'clips': [{'index': c['index'], 'ok': c['index'] == 0, 'severity': 'none' if c['index'] == 0 else 'severe',
                               'problems': [] if c['index'] == 0 else ['a second copy of the leader appears'],
                               'retake_prompt': '' if c['index'] == 0 else retake} for c in clips]}

        self.pipeline.llm_json = llm_json
        with self.client(), patch.object(cdp_images, 'SCENE_REVIEW_ROOT', self.root / 'review'):
            out = motion_clips.attach(self.pipeline, self.job, self.scenes, True, lambda: None)
            self.assertEqual(len(self.graphs), 3)                      # two clips, then one retake of scene 2
            self.assertEqual(self.graphs['p3']['6']['inputs']['prompt'], retake)
            self.assertNotEqual(self.graphs['p3']['9']['inputs']['noise_seed'], self.graphs['p2']['9']['inputs']['noise_seed'])
            self.assertEqual([k for k, _ in asked], ['plan', 'prompts', 'review', 'review'])
            self.assertEqual([n for _, n in asked], [0, 2, 2, 1])      # starting pictures, then 2x2 sheets
            self.assertTrue(all('motion_clip' in s for s in out))
            self.assertTrue(any(line.startswith('Video QA: 1 clip đạt') for line in self.logs))
            # A second render asks nothing and makes nothing: verdicts, prompts and clips are all kept.
            asked.clear()
            motion_clips.attach(self.pipeline, self.job, self.scenes, True, lambda: None)
        self.assertEqual(asked, [])
        self.assertEqual(len(self.graphs), 3)
        self.assertFalse((self.root / 'review').exists() and any((self.root / 'review').rglob('*.jpg')))


class VisualTrackTests(unittest.TestCase):
    def test_motion_scene_is_delivered_at_1080p_30fps_for_its_full_length(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            picture = root / 'still.png'
            Image.new('RGB', (1376, 768), 'navy').save(picture)
            clip = make_clip(root / 'motion.mp4', 1.0)
            scenes = [{'path': str(picture), 'duration': 0.6, 'motion_clip': str(clip), 'motion_seconds': 1.0},
                      {'path': str(picture), 'duration': 1.5, 'motion_clip': str(clip), 'motion_seconds': 1.0},
                      {'path': str(picture), 'duration': 0.5}]
            track = media.visual_track(scenes, root / 'visual-wide-track.mp4', lambda: None, wide=True)
            width, height, fps, seconds = video_info(track)
            self.assertEqual((width, height), (1920, 1080))
            self.assertAlmostEqual(fps, 30, places=2)
            self.assertAlmostEqual(seconds, 2.6, delta=0.1)
            for index, expected in enumerate((0.6, 1.5, 0.5)):
                self.assertAlmostEqual(video_info(root / f'visual-wide-{index:04}.mp4')[3], expected, delta=0.07)
            self.assertTrue((root / 'motion-held-1000.png').is_file())     # the held frame of the longer scene

    def test_a_clip_ending_in_noise_is_held_on_its_last_good_frame(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            picture = root / 'still.png'
            Image.new('RGB', (1376, 768), 'navy').save(picture)
            clip = noisy_clip(root / 'motion.mp4', good=2.0, noise=1.0)
            usable = motion_clips.usable_seconds(clip, lambda: None)
            self.assertAlmostEqual(usable, 2.0 - 0.25, delta=0.1)
            scene = {'path': str(picture), 'duration': 3.0, 'motion_clip': str(clip), 'motion_seconds': usable}
            media.visual_track([scene], root / 'track.mp4', lambda: None, wide=True)
            held = root / f'motion-held-{int(round(usable * 1000))}.png'
            with Image.open(held) as frame:
                grey = frame.convert('L').resize((32, 18))
                values = list(grey.tobytes())
            mean = sum(values) / len(values)
            self.assertGreater((sum((v - mean) ** 2 for v in values) / len(values)) ** .5, 20)   # a test pattern, not noise
            self.assertAlmostEqual(video_info(root / 'visual-wide-0000.mp4')[3], 3.0, delta=0.07)

    def test_good_clips_are_used_whole(self):
        with tempfile.TemporaryDirectory() as folder:
            clip = make_clip(Path(folder) / 'motion.mp4', 2.0)
            self.assertAlmostEqual(motion_clips.usable_seconds(clip, lambda: None), 2.0, delta=0.05)

    def test_a_new_clip_replaces_the_cached_scene(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            picture = root / 'still.png'
            Image.new('RGB', (1376, 768), 'navy').save(picture)
            scene = {'path': str(picture), 'duration': 0.5}
            media.visual_track([scene], root / 'track.mp4', lambda: None, wide=True)
            still = json.loads((root / 'visual-wide-0000.json').read_text())['identity']
            clip = make_clip(root / 'motion.mp4', 1.0)
            media.visual_track([{**scene, 'motion_clip': str(clip), 'motion_seconds': 1.0}], root / 'track.mp4', lambda: None, wide=True)
            self.assertNotEqual(json.loads((root / 'visual-wide-0000.json').read_text())['identity'], still)


class RenderUsesMotionTests(unittest.TestCase):
    def render(self, request):
        pipeline = Pipeline(SimpleNamespace(root=Path(tempfile.gettempdir())))
        pipeline.store = None
        job = {'id': 'job', 'output': tempfile.gettempdir(), 'request': request,
               'checkpoints': {'images': {'scenes': [{'path': 'a.png', 'duration': 2}]}, 'speech': {'path': 's'}, 'music': {'path': 'm'}}}
        seen = {}

        def attach(pipe, j, scenes, wide, check):
            seen['hold'] = pipe._comfy_hold
            return [{**s, 'motion_clip': 'c.mp4', 'motion_seconds': 2} for s in scenes]

        def render_pair(scenes, *args, **kwargs):
            seen['scenes'] = scenes
            return {'video': 'v', 'video_ngang': 'w', 'assets': []}
        with patch('videostudio.media.scenes_are_wide', return_value=True), \
                patch('videostudio.visual_quality.require_release', return_value={}), \
                patch('videostudio.motion_clips.attach', side_effect=attach), \
                patch('videostudio.media.render_pair', side_effect=render_pair), \
                patch('videostudio.output_layout.publish_pair', side_effect=lambda j, result: result), \
                patch('videostudio.providers.timeline_duration', return_value=2), \
                patch.object(Pipeline, '_two_format_captions', return_value={'short_title': 't'}), \
                patch.object(Pipeline, 'release_held_comfy', return_value=None):
            pipeline.render(job, lambda: None)
        return seen

    def test_h3_request_renders_from_the_clips_with_comfy_held(self):
        seen = self.render({'image_provider': 'comfy', 'motion_mode': 'h3'})
        self.assertEqual(seen['hold'], 'job')
        self.assertEqual(seen['scenes'][0]['motion_clip'], 'c.mp4')

    def test_still_request_is_unchanged(self):
        seen = self.render({'image_provider': 'comfy'})
        self.assertNotIn('hold', seen)
        self.assertNotIn('motion_clip', seen['scenes'][0])


if __name__ == '__main__':
    unittest.main()
