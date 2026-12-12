"""The ChatGPT roles as skills in the repository; each video asks with its own copy (skill_loader.py)."""
import hashlib
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from videostudio import motion_clips, scene_review, skill_loader
from videostudio.providers import DISTINCT_CHARACTERS, SHOT_VARIETY, WRITER_LANDSCAPE, Pipeline


def sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


# The texts every skill at 1.0.0 must send, byte for byte: the prompts written in the code before the skills existed.
# A failing fingerprint means a skill text changed: raise that skill's version and put the new fingerprint here.
FINGERPRINTS_1_0_0 = {
    'WRITER_LANDSCAPE': 'a8cc7073074535810b23e96c1310b66fcc345458c530fa711e21502578108896',
    'SHOT_VARIETY': 'd2b27a2e34f73a2f390417655d7a6232fb29a0b9e1f2b6c8e2f6b7612ebc6dcf',
    'DISTINCT_CHARACTERS': 'be6d25f43c96b1780c1356dc5bf77565615ae94355efebc09ae5026ffe96bdfc',
    'ACTION_REQUEST': '1925c32a1fa13f6305fab52fe2e2eb7149adb79b27043133d649af74220406d0',
    'REVIEW_REQUEST': '41f16736f0d4c371b34c81edc3e43c8ae8b2255ade6c57cf406ef6ef8da91ff9',
}


def sent_1_0_0():
    planner, image, motion = (skill_loader.archived(name) for name in ('scene-planner', 'image-director', 'motion-director'))
    return {'WRITER_LANDSCAPE': planner.text('shared/landscape-frame.md') + ' ', 'SHOT_VARIETY': planner.text('references/shot-variety.md') + ' ',
            'DISTINCT_CHARACTERS': planner.text('references/distinct-characters.md') + ' ',
            'ACTION_REQUEST': motion.text('requests/motion-prompts.md'),
            'REVIEW_REQUEST': image.text('requests/picture-review.md')}


class SameTextsAsBefore(unittest.TestCase):
    def test_the_archived_1_0_0_skills_send_exactly_what_the_code_sent(self):
        self.assertEqual({name: sha(text) for name, text in sent_1_0_0().items()}, FINGERPRINTS_1_0_0)

    def test_a_video_started_before_the_skills_keeps_the_1_0_0_texts(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'script.json').write_text('{}', encoding='utf-8')
            job = {'output': tmp}
            planner = skill_loader.for_job(job, 'scene-planner')
            motion = skill_loader.for_job(job, 'motion-director')
            self.assertEqual((planner.version, motion.version), ('1.0.0', '1.0.0'))
            self.assertEqual(sha(motion.text('requests/motion-prompts.md')),
                             FINGERPRINTS_1_0_0['ACTION_REQUEST'])

    def test_includes_and_named_placeholders(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'demo' / 'requests').mkdir(parents=True)
            (root / 'demo' / 'references').mkdir()
            (root / 'shared').mkdir()
            (root / 'demo' / 'SKILL.md').write_text('---\nname: demo\nversion: 1.1.0\nshared: rule\n---\nYou are the demo.\n', encoding='utf-8')
            (root / 'demo' / 'references' / 'how.md').write_text('Be brief.\n', encoding='utf-8')
            (root / 'shared' / 'rule.md').write_text('Wide frames.\n', encoding='utf-8')
            (root / 'demo' / 'requests' / 'ask.md').write_text(
                '@include SKILL.md\n@include references/how.md\n@include shared/rule.md\nTitle: <<title>>\n'
                'Return {"scenes":[]} for <<scenes>>; keep <<unknown>>.\n', encoding='utf-8')
            text = skill_loader.repo('demo', root).request('requests/ask.md', title='T {x}', scenes='[{"note":"<<title>>"}]')
        self.assertEqual(text, 'You are the demo.\nBe brief.\nWide frames.\nTitle: T {x}\n'
                               'Return {"scenes":[]} for [{"note":"<<title>>"}]; keep <<unknown>>.')

    def test_the_three_roles_and_their_versions(self):
        # Raised to 1.2.0 on 2026-12-10 (shared attention rules); 1.0.0 lives on in skills/archive/.
        self.assertEqual({name: skill_loader.repo(name).version for name in skill_loader.names()},
                         {'scene-planner': '1.2.0', 'image-director': '1.2.0', 'motion-director': '1.2.0'})
        self.assertEqual({name: skill_loader.archived(name).version for name in skill_loader.names()},
                         {'scene-planner': '1.0.0', 'image-director': '1.0.0', 'motion-director': '1.0.0'})

    def test_every_include_and_shared_file_exists(self):
        for name in skill_loader.names():
            skill = skill_loader.repo(name)
            for rel in skill.files:
                if rel.startswith('requests/'):
                    text = skill.request(rel)
                    self.assertNotIn('@include', text, rel)

    def test_windows_line_endings_in_a_checkout_change_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'skills'
            shutil.copytree(skill_loader.SKILLS_ROOT, root)
            for path in root.rglob('*.md'):
                path.write_bytes(path.read_bytes().replace(b'\n', b'\r\n'))
            for name in skill_loader.names(root):
                self.assertEqual(skill_loader.repo(name, root).files, skill_loader.repo(name).files)


class VideoCopies(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'skills'
        shutil.copytree(skill_loader.SKILLS_ROOT, self.root)
        self.out = Path(self.tmp.name) / 'job'
        self.out.mkdir()
        self.job = {'id': 'job-1', 'output': str(self.out)}
        self.request = 'motion-director'
        self.path = 'requests/motion-prompts.md'

    def edit_repo(self, text, version=None):
        (self.root / self.request / self.path).write_text(text, encoding='utf-8')
        if version:
            skill_md = self.root / self.request / 'SKILL.md'
            skill_md.write_text(re.sub(r'version: \S+', f'version: {version}', skill_md.read_text(encoding='utf-8')), encoding='utf-8')

    def test_the_first_use_copies_every_skill_into_the_video(self):
        skill = skill_loader.for_job(self.job, 'scene-planner', self.root)
        folders = sorted(p.name for p in (self.out / 'director-skills').iterdir())
        self.assertEqual(folders, ['image-director@1.2.0', 'motion-director@1.2.0', 'scene-planner@1.2.0'])
        self.assertEqual(skill.text('shared/attention-control.md') + ' ' + skill.text('references/shot-variety.md') + ' ', SHOT_VARIETY)
        saved = json.loads((self.out / 'director-skills' / 'scene-planner@1.2.0' / 'snapshot.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['version'], '1.2.0')
        self.assertIn('shared/landscape-frame.md', saved['files'])

    def test_a_video_under_way_keeps_its_text_when_the_repository_changes(self):
        before = skill_loader.for_job(self.job, self.request, self.root).text(self.path)
        self.edit_repo('A newer request {kind} {title} {scenes}', version='1.3.0')
        self.assertEqual(skill_loader.for_job(self.job, self.request, self.root).text(self.path), before)
        other = {'id': 'job-2', 'output': str(Path(self.tmp.name))}          # a video started afterwards
        self.assertEqual(skill_loader.for_job(other, self.request, self.root).text(self.path), 'A newer request {kind} {title} {scenes}')

    def test_a_changed_copy_is_replaced_and_noted(self):
        skill_loader.for_job(self.job, self.request, self.root)
        copy = self.out / 'director-skills' / 'motion-director@1.2.0' / self.path
        copy.write_text('tampered', encoding='utf-8')
        skill = skill_loader.for_job(self.job, self.request, self.root)
        self.assertEqual(skill.text(self.path), motion_clips.ACTION_REQUEST)
        saved = json.loads((self.out / 'director-skills' / 'motion-director@1.2.0' / 'snapshot.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['replaced'], 'copy changed or missing')
        self.assertTrue(any(p.name.startswith('.motion-director@1.2.0.replaced-') for p in (self.out / 'director-skills').iterdir()))

    def test_no_video_folder_means_the_repository_text(self):
        self.assertEqual(skill_loader.for_job(None, self.request, self.root).source, 'repo')
        self.assertEqual(skill_loader.for_job({'output': str(self.out / 'gone')}, self.request, self.root).source, 'repo')
        self.assertFalse((self.out / 'gone').exists())

    def test_a_video_made_from_another_uses_the_parents_copy(self):
        skill_loader.for_job(self.job, self.request, self.root)
        self.edit_repo('A newer request', version='1.3.0')
        child = Path(self.tmp.name) / 'child'
        child.mkdir()
        skill_loader.inherit(self.out, child)
        self.assertEqual(skill_loader.for_job({'output': str(child)}, self.request, self.root).text(self.path), motion_clips.ACTION_REQUEST)


class TheVideoCopyIsWhatChatGPTGets(unittest.TestCase):
    """The script, picture review and motion steps ask with the video's copy, not the repository text."""

    legacy = False

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / 'job'
        self.out.mkdir()
        if self.legacy:
            (self.out / 'speech.json').write_text('{}', encoding='utf-8')
        skill_loader.for_job({'output': str(self.out)}, 'scene-planner')     # the video's copy of the skills

    def mark(self, name, rel, marker):
        folder = next((self.out / 'director-skills').glob(f'{name}@*'))
        path = folder / rel
        text = path.read_text(encoding='utf-8').rstrip('\n') + marker
        path.write_text(text + '\n', encoding='utf-8')
        manifest = folder / 'snapshot.json'
        saved = json.loads(manifest.read_text(encoding='utf-8'))
        saved['files'][rel] = sha(text)
        manifest.write_text(json.dumps(saved), encoding='utf-8')

    def test_motion_prompts(self):
        # From 1.1.0 the first thing asked is the motion plan of the whole video.
        self.mark('motion-director', 'requests/motion-prompts.md' if self.legacy else 'requests/motion-plan.md', ' VIDEO-COPY')
        asked = []
        pipeline = Pipeline.__new__(Pipeline)
        pipeline.llm_json = lambda prompt, check, attachments=None: asked.append(prompt) or {'scenes': []}
        job = {'id': 'j', 'output': str(self.out), 'request': {}, 'checkpoints': {'script': {'scenes': [{'narration': 'Câu.', 'visual_prompt': 'A road.'}]}}}
        picture = self.out / 'images-0000.png'
        picture.write_bytes(b'png')
        folder = self.out / 'motion'
        folder.mkdir()
        motion_clips.action_prompts(pipeline, job, [{'path': str(picture), 'duration': 3.0}], folder, lambda: None, lambda text: None)
        self.assertTrue(asked[0].endswith(' VIDEO-COPY'))

    def test_picture_review(self):
        self.mark('image-director', 'requests/picture-review.md', ' VIDEO-COPY')
        from PIL import Image
        Image.new('RGB', (64, 36)).save(self.out / 'images-0000.png')
        asked = []
        pipeline = Pipeline.__new__(Pipeline)
        pipeline.llm_json = lambda prompt, check, attachments=None: asked.append(prompt) or {'pictures': []}
        with patch.object(scene_review, 'SCENE_REVIEW_ROOT', Path(self.tmp.name) / 'review'):
            scene_review.review_and_fix(pipeline, {'id': 'j', 'output': str(self.out), 'request': {}, 'checkpoints': {}},
                                        [{'narration': 'Câu.', 'visual_prompt': 'A road.'}], lambda *a: None, lambda: None, lambda text: None)
        self.assertTrue(asked[0].endswith(' VIDEO-COPY'))

    def test_script_rules(self):
        from videostudio.providers import _planner_rules
        self.mark('scene-planner', 'references/shot-variety.md', ' VIDEO-COPY')
        landscape, variety, distinct = _planner_rules({'output': str(self.out)})
        expected = sent_1_0_0() if self.legacy else {'WRITER_LANDSCAPE': WRITER_LANDSCAPE, 'DISTINCT_CHARACTERS': DISTINCT_CHARACTERS}
        self.assertEqual((landscape, distinct), (expected['WRITER_LANDSCAPE'], expected['DISTINCT_CHARACTERS']))
        self.assertTrue(variety.endswith(' VIDEO-COPY '))


class TheLegacyCopyIsWhatChatGPTGets(TheVideoCopyIsWhatChatGPTGets):
    """The same for a video started before the skills: it asks with its archived 1.0.0 copy."""
    legacy = True


if __name__ == '__main__':
    unittest.main()
