"""Director skills 1.1.0: the picture plan, the motion plan and Video QA (sequence_plan.py, video_review.py)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from videostudio import cdp_images, motion_clips, sequence_plan, video_review
from videostudio.sequence_plan import check_motion, check_visual, clean_motion, clean_visual
from director_fixtures import pin_skills


def vrow(index, shot='medium', location='office', people=1, exception='', function='action', blocking='A woman sits at the desk, both hands on the keyboard.'):
    return {'index': index, 'function': function, 'location': location, 'shot_size': shot, 'camera_angle': 'eye_level',
            'people_count': people, 'characters': [], 'blocking': blocking, 'gaze': 'screen', 'key_object': 'laptop',
            'light': 'desk lamp', 'reason': 'Shows the work.', 'exception_reason': exception}


def mrow(index, move='static', exception=''):
    return {'index': index, 'camera_move': move, 'move_reason': 'Keeps the hands readable.', 'subject_motion': 'person',
            'action': 'She types a short line and stops.', 'end_frame': 'Her hands rest on the keys.', 'exception_reason': exception}


class Rules(unittest.TestCase):
    def test_three_equal_shots_in_a_row_are_flagged(self):
        rows = [vrow(0, 'wide'), vrow(1), vrow(2), vrow(3)]
        self.assertEqual([i for i, rule in check_visual(rows) if rule.startswith('V1')], [3])

    def test_a_new_place_must_open_wide_even_when_it_is_called_establish(self):
        rows = [vrow(0, 'wide'), vrow(1, 'close', location='street', function='establish')]
        self.assertEqual([i for i, rule in check_visual(rows) if rule.startswith('V3')], [1])

    def test_one_size_in_more_than_35_percent_of_scenes(self):
        sizes = ['wide', 'medium', 'close', 'medium', 'full', 'medium', 'insert', 'medium', 'close', 'medium']
        rows = [vrow(i, s) for i, s in enumerate(sizes)]
        flagged = [i for i, rule in check_visual(rows) if rule.startswith('V2')]
        self.assertEqual(flagged, [9, 7])          # 5 of 10; the latest go back first

    def test_a_real_exception_reason_keeps_the_row_a_short_one_does_not(self):
        raw = [vrow(0, 'wide'), vrow(1), vrow(2), vrow(3, exception='variety'),
               vrow(4, 'close', location='street', exception='The phone in her hand is what this new place is about.')]
        rows, refused = clean_visual(raw, set(range(5)))
        self.assertEqual(refused, {})
        self.assertEqual(rows[3]['exception_reason'], '')
        self.assertEqual([i for i, _ in check_visual([rows[i] for i in range(5)])], [3])

    def test_people_without_body_positions_are_refused(self):
        rows, refused = clean_visual([vrow(0, blocking='standing'), vrow(1, people=0, blocking='')], {0, 1})
        self.assertEqual(list(rows), [1])
        self.assertIn('blocking', refused[0])

    def test_unknown_values_are_refused(self):
        rows, refused = clean_visual([dict(vrow(0), shot_size='cowboy')], {0})
        self.assertEqual(rows, {})
        rows, refused = clean_motion([dict(mrow(0), camera_move='orbit')], {0})
        self.assertEqual(rows, {})
        self.assertIn(0, refused)

    def test_motion_rules(self):
        moves = ['push_in', 'push_in', 'push_in', 'static', 'push_in', 'slow_pan', 'static', 'push_in', 'handheld']
        rows, _ = clean_motion([mrow(i, m) for i, m in enumerate(moves)], set(range(9)))
        flagged = check_motion([rows[i] for i in range(9)])
        self.assertIn((2, 'M1: camera_move "push_in" in 3 scenes in a row'), flagged)
        self.assertTrue(any(rule.startswith('M2') for _, rule in flagged))


class Job:
    def __init__(self, tmp, scenes=4, legacy=False):
        self.out = Path(tmp) / 'job'
        self.out.mkdir()
        if legacy:
            (self.out / 'script.json').write_text('{}', encoding='utf-8')
        else:
            pin_skills(self.out)
        self.job = {'id': 'job-1', 'output': str(self.out), 'request': {'content_style': 'news'},
                    'checkpoints': {'plan': {'visual_style': 'Documentary photograph',
                                             'characters': [{'character_id': 'c1', 'name': 'Lan', 'description': 'A woman of 30.'}]},
                                    'script': {'title': 'Case'}}}
        self.items = [{'narration': f'Câu {i}.', 'visual_prompt': f'Documentary photograph | Lan: a woman of 30 | Scene {i} as written.',
                       'duration': 6.0, 'character_ids': ['c1']} for i in range(scenes)]


class FakeChatGPT:
    def __init__(self, answers):
        self.answers = answers
        self.asked = []

    def llm_json(self, prompt, check, attachments=None):
        self.asked.append((prompt, list(attachments or [])))
        answer = self.answers(prompt, attachments)
        if isinstance(answer, Exception):
            raise answer
        return answer


def scenes_in(prompt, label):
    line = next(line for line in prompt.split('\n') if line.startswith(label))
    return json.loads(line[len(label):])


class Pictures(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_a_video_started_before_the_skills_keeps_its_old_flow(self):
        job = Job(self.tmp.name, legacy=True)
        chat = FakeChatGPT(lambda p, a: {})
        self.assertIsNone(sequence_plan.direct_pictures(chat, job.job, job.items, lambda: None, lambda t: None))
        self.assertFalse(sequence_plan.wants_motion(job.job))
        self.assertEqual(chat.asked, [])

    def test_plan_then_one_correction_then_texts_kept_for_a_resume(self):
        job = Job(self.tmp.name)
        logs = []

        def answers(prompt, attachments):
            if 'Scenes to plan: ' in prompt:
                fixes = scenes_in(prompt, 'Corrections requested: ')
                if fixes:   # the flagged scene comes back wide
                    return {'scenes': [dict(vrow(i['index'], 'wide'), characters=['c1']) for i in fixes]}
                return {'scenes': [dict(vrow(0, 'close'), characters=['c1'])] + [dict(vrow(i, s), characters=['c1']) for i, s in ((1, 'medium'), (2, 'wide'), (3, 'medium_close'))]}
            asked = scenes_in(prompt, 'Scenes requiring prompts: ')
            return {'scenes': [{'index': s['index'], 'scene_text': f'Medium shot, eye level: exactly one woman at a desk in scene {s["index"]}, medium_close detail.'} for s in asked]}

        chat = FakeChatGPT(answers)
        result = sequence_plan.direct_pictures(chat, job.job, job.items, lambda: None, logs.append)
        self.assertEqual(result['plan'][0]['shot_size'], 'wide')          # V3 fixed in the correction round
        self.assertEqual(result['summary']['flags_left'], 0)
        self.assertEqual(sorted(result['texts']), [0, 1, 2, 3])
        self.assertNotIn('medium_close', result['texts'][1])
        self.assertIn('medium close-up', result['texts'][1])
        kinds = ['plan' if 'Scenes to plan: ' in p else 'prompts' for p, _ in chat.asked]
        self.assertEqual(kinds, ['plan', 'plan', 'prompts'])
        corrections = scenes_in(chat.asked[1][0], 'Corrections requested: ')
        self.assertEqual(corrections[0]['index'], 0)
        self.assertTrue(corrections[0]['problems'][0].startswith('V3'))
        self.assertLess(len(chat.asked[0][0]), 16000)
        again = FakeChatGPT(lambda p, a: self.fail('asked again'))
        self.assertEqual(sequence_plan.direct_pictures(again, job.job, job.items, lambda: None, logs.append)['texts'], result['texts'])

    def test_when_planning_fails_the_writer_texts_stay_for_good(self):
        job = Job(self.tmp.name)
        logs = []
        chat = FakeChatGPT(lambda p, a: RuntimeError('browser closed'))
        result = sequence_plan.direct_pictures(chat, job.job, job.items, lambda: None, logs.append)
        self.assertEqual((result['texts'], result['summary']['status']), ({}, 'fallback'))
        self.assertTrue(any('Chưa lập được kế hoạch hình ảnh' in line for line in logs))
        later = FakeChatGPT(lambda p, a: self.fail('a resumed video must not plan and redraw now'))
        self.assertEqual(sequence_plan.direct_pictures(later, job.job, job.items, lambda: None, logs.append)['texts'], {})


    def test_a_browser_hiccup_is_retried_by_the_step_not_saved_as_a_fallback(self):
        # 2026-12-08, Satoshi: "Composer unavailable; no prompt sent" made the whole video skip its picture plan.
        from videostudio.providers import TransientBrowserError
        job = Job(self.tmp.name)
        chat = FakeChatGPT(lambda p, a: TransientBrowserError('browser_unavailable: Composer unavailable; no prompt sent'))
        with self.assertRaises(TransientBrowserError):
            sequence_plan.direct_pictures(chat, job.job, job.items, lambda: None, lambda t: None)
        saved = json.loads((job.out / sequence_plan.PLAN_FILE).read_text(encoding='utf-8')) if (job.out / sequence_plan.PLAN_FILE).exists() else {}
        self.assertNotIn('fallback', saved)

class Motion(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.job = Job(self.tmp.name, scenes=5)
        self.scenes = []
        for i in range(5):
            path = self.job.out / f'images-{i:04}.png'
            Image.new('RGB', (1376, 768), (40 * i, 80, 120)).save(path)
            self.scenes.append({'path': str(path), 'duration': 4.0 if i == 0 else 12.0})
        self.texts = [(f'Câu {i}.', f'Documentary | Lan | Scene {i}.') for i in range(5)]
        self.folder = self.job.out / 'motion'
        self.folder.mkdir()
        patcher = patch.object(cdp_images, 'SCENE_REVIEW_ROOT', Path(self.tmp.name) / 'review')
        patcher.start()
        self.addCleanup(patcher.stop)

    def answers(self, prompt, attachments):
        if 'Scenes to plan: ' in prompt:
            asked = scenes_in(prompt, 'Scenes to plan: ')
            return {'scenes': [mrow(s['index'], ('static', 'push_in', 'slow_pan', 'handheld', 'static')[s['index']]) for s in asked]}
        asked = scenes_in(prompt, 'Scenes: ')
        self.assertEqual(len(attachments), len(asked))
        self.assertTrue(all(Path(a).is_file() for a in attachments))
        return {'scenes': [{'index': s['index'], 'prompt': ('A woman sits at a desk and types one line. ' * 8).strip()} for s in asked]}

    def run_motion(self, chat):
        return sequence_plan.direct_motion(chat, self.job.job, self.scenes, self.texts, self.folder, True, lambda: None, lambda t: None)

    def test_plan_then_four_pictures_per_message(self):
        chat = FakeChatGPT(self.answers)
        prompts = self.run_motion(chat)
        self.assertEqual(len(prompts), 5)
        self.assertTrue(all(prompts))
        sizes = [len(a) for p, a in chat.asked if a]
        self.assertEqual(sizes, [4, 1])
        first = scenes_in(chat.asked[1][0], 'Scenes: ')
        self.assertEqual(first[0]['seconds'], 4.0)          # what the viewer sees of a short scene
        self.assertEqual(first[1]['seconds'], 10.1)         # H3's longest clip
        self.assertEqual(first[1]['motion_plan']['camera_move'], 'push_in')
        self.assertEqual(motion_clips.scene_clips(self.job.out, 5)[0]['prompt'], prompts[0])
        self.assertFalse((Path(self.tmp.name) / 'review' / 'job-1-motion').exists())

    def test_a_changed_picture_asks_again_for_that_scene_only(self):
        self.run_motion(FakeChatGPT(self.answers))
        Image.new('RGB', (1376, 768), (250, 10, 10)).save(self.scenes[3]['path'])
        chat = FakeChatGPT(self.answers)
        self.run_motion(chat)
        self.assertEqual(len(chat.asked), 1)
        self.assertEqual([s['index'] for s in scenes_in(chat.asked[0][0], 'Scenes: ')], [3])

    def test_without_a_plan_the_prompts_are_still_written_from_the_pictures(self):
        def answers(prompt, attachments):
            if 'Scenes to plan: ' in prompt:
                return {'nonsense': True}
            return self.answers(prompt, attachments)
        chat = FakeChatGPT(answers)
        prompts = self.run_motion(chat)
        self.assertTrue(all(prompts))
        self.assertEqual(scenes_in(chat.asked[-1][0], 'Scenes: ')[0]['motion_plan'], {})
        saved = json.loads((self.folder / sequence_plan.MOTION_FILE).read_text(encoding='utf-8'))
        self.assertIn('PlanFailed', saved['fallback'])


class VideoQA(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.job = Job(self.tmp.name, scenes=2)
        self.folder = self.job.out / 'motion'
        self.folder.mkdir()
        self.scenes = []
        for i in range(2):
            picture = self.job.out / f'images-{i:04}.png'
            Image.new('RGB', (64, 36)).save(picture)
            clip = self.folder / f'scene-{i:04}-abc.mp4'
            clip.write_bytes(b'clip %d' % i)
            clip.with_suffix('.json').write_text(json.dumps({'prompt': 'A woman types.'}), encoding='utf-8')
            self.scenes.append({'path': str(picture), 'duration': 6.0, 'motion_clip': str(clip), 'motion_seconds': 6.0})
        for target, value in ((cdp_images, 'SCENE_REVIEW_ROOT'),):
            patcher = patch.object(target, value, Path(self.tmp.name) / 'review')
            patcher.start()
            self.addCleanup(patcher.stop)

        def sheet(path, seconds, found, target, check, ffmpeg='ffmpeg'):
            Image.new('RGB', (1280, 720)).save(target)
            return [0.0, 2.0, 4.0, 5.9]
        for name, fake in (('flags', lambda *a, **k: [{'kind': 'frozen', 'at': 2.0, 'until': 5.0}]), ('contact_sheet', sheet)):
            patcher = patch.object(video_review, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_a_severe_fault_is_made_again_once(self):
        retake = ('Keep the woman at the desk and only let her type one line while the camera stays still. ' * 4).strip()

        def answers(prompt, attachments):
            clips = scenes_in(prompt, 'Clips: ')
            self.assertEqual(len(attachments), 2)
            self.assertEqual(clips[0]['ffmpeg_flags'][0]['kind'], 'frozen')
            return {'clips': [{'index': 0, 'ok': True, 'severity': 'none', 'problems': [], 'retake_prompt': ''},
                              {'index': 1, 'ok': True, 'severity': 'severe', 'problems': ['her face doubles'], 'retake_prompt': retake}]}
        chat = FakeChatGPT(answers)
        logs = []
        self.assertTrue(video_review.wanted(self.job.job))
        self.assertEqual(video_review.review(chat, self.job.job, self.scenes, [('', '')] * 2, lambda: None, logs.append), [1])
        self.assertEqual(motion_clips.overrides(self.folder)[1], {'prompt': retake, 'attempt': 1})
        verdict = json.loads(video_review.verdict_file(self.scenes[1]['motion_clip']).read_text(encoding='utf-8'))
        self.assertEqual((verdict['ok'], verdict['severity']), (False, 'severe'))   # ok follows severity
        # A resumed render reads the verdicts and never makes the clip a third time.
        again = FakeChatGPT(lambda p, a: self.fail('asked again'))
        self.assertEqual(video_review.review(again, self.job.job, self.scenes, [('', '')] * 2, lambda: None, logs.append), [])
        self.assertEqual(motion_clips.overrides(self.folder)[1]['attempt'], 1)

    def test_a_video_started_before_the_skills_has_no_video_qa(self):
        import shutil
        shutil.rmtree(self.job.out / 'director-skills')
        (self.job.out / 'speech.json').write_text('{}', encoding='utf-8')
        job = dict(self.job.job, output=str(self.job.out))
        self.assertFalse(video_review.wanted(job))


class Flags(unittest.TestCase):
    def test_sheet_times_around_the_first_flag(self):
        self.assertEqual(video_review.sheet_times(6.05, []), [0.0, 2.0, 4.0, 6.0])
        self.assertEqual(video_review.sheet_times(6.05, [{'kind': 'jump', 'at': 3.0}]), [0.0, 2.7, 3.3, 6.0])


if __name__ == '__main__':
    unittest.main()
