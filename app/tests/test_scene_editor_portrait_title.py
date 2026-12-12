import copy
import json
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock, patch

from test_scene_editor import ready_job
from videostudio.bilingual_captions import TITLE_MAX, caption_cues, translate
from videostudio.providers import Pipeline
from videostudio.scene_editor import SceneEditor
from videostudio.visual_quality import atomic_json


class PortraitTitleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store, self.parent = ready_job(self.temp.name)
        with self.store.db() as c:
            c.execute("UPDATE checkpoints SET value=? WHERE job=? AND stage='verify'",
                      (json.dumps(dict(self.parent['checkpoints']['verify'], duration_seconds=8)), self.parent['id']))
        self.parent = self.store.get(self.parent['id'])
        self.editor = SceneEditor(self.store)
        self.version = self.editor.view(self.parent['id'])['version']

    def export(self, key='title', **kwargs):
        return self.editor.export(self.parent['id'], self.version, key, **kwargs)

    def captions(self, job):
        pipeline = Pipeline.__new__(Pipeline)
        pipeline.llm_json = Mock(side_effect=AssertionError('Must reuse English cache'))
        result = pipeline._two_format_captions(job, lambda: None)
        pipeline.llm_json.assert_not_called()
        return result, Path(result['doc']).read_text(encoding='utf8')

    def cache(self):
        cues = caption_cues(self.parent['checkpoints']['speech']['utterances'])
        path = Path(self.parent['output']) / 'subtitles-bilingual.json'
        translate(lambda *_: {'english': ['Line one', 'Line two'], 'short_title': 'Cached title'},
                  '', [cue[2] for cue in cues], path, lambda: None)
        return path

    def test_override_renders_without_retranslation_or_parent_changes(self):
        cache = self.cache()
        original_result, original_ass = self.captions(self.parent)
        before = copy.deepcopy(self.store.get(self.parent['id']))
        files = {p: p.read_bytes() for p in Path(self.parent['output']).rglob('*') if p.is_file()}
        child = self.export(portrait_title='Tiêu đề mới')
        self.assertEqual(child['state'], 'queued')
        cp = child['checkpoints']['images']
        snapshot = json.loads(Path(cp['editor_snapshot']).read_text(encoding='utf8'))
        self.assertEqual(cp['portrait_title'], 'Tiêu đề mới')
        self.assertEqual(snapshot['portrait_title'], 'Tiêu đề mới')
        self.assertEqual(json.loads((Path(child['output']) / 'images.json').read_text(encoding='utf8')), cp)
        for stage in ('plan', 'research', 'script', 'speech', 'subtitles', 'music'):
            self.assertEqual(child['checkpoints'][stage], before['checkpoints'][stage])
        self.assertEqual(cp['reuse_audio']['path'], before['checkpoints']['render']['video'])
        child_cache = Path(child['output']) / cache.name
        self.assertEqual(child_cache.read_bytes(), files[cache])
        self.editor.require_user_review(child)
        result, edited_ass = self.captions(child)
        self.assertEqual(result['short_title'], 'Tiêu đề mới')
        self.assertEqual(original_result['short_title'], 'Cached title')
        self.assertIn('Tiêu đề mới', edited_ass)
        self.assertEqual([line for line in original_ass.splitlines() if ',Title,' not in line],
                         [line for line in edited_ass.splitlines() if ',Title,' not in line])
        self.assertEqual(child_cache.read_bytes(), files[cache])
        self.assertEqual(self.store.get(self.parent['id']), before)
        self.assertEqual({p for p in Path(self.parent['output']).rglob('*') if p.is_file()}, set(files))
        for path, data in files.items():
            self.assertEqual(path.read_bytes(), data)

    def test_absent_override_preserves_cached_title_and_legacy_review(self):
        self.cache()
        child = self.export()
        self.assertEqual(self.captions(child)[0]['short_title'], 'Cached title')
        # Existing revisions have neither key, and must still pass review.
        self.editor.require_user_review(child)
        self.assertEqual(self.export()['id'], child['id'])

    def test_inherits_parent_override_and_allows_a_new_override(self):
        child = self.export(portrait_title='First title')
        with self.store.db() as c:
            c.execute("UPDATE jobs SET state='failed' WHERE id=?", (child['id'],))
        version = self.editor.view(child['id'])['version']
        for key, kwargs, expected in [('omitted', {}, 'First title'),
                                      ('none', {'portrait_title': None}, 'First title'),
                                      ('replacement', {'portrait_title': 'Second title'}, 'Second title')]:
            with self.subTest(key=key):
                revision = self.editor.export(child['id'], version, key, **kwargs)
                self.assertEqual(revision['checkpoints']['images']['portrait_title'], expected)
                self.editor.require_user_review(revision)
        self.assertEqual(self.store.get(child['id'])['checkpoints'], child['checkpoints'])

    def test_idempotency_is_bound_to_effective_title(self):
        child = self.export(portrait_title='First title')
        self.assertEqual(self.export(portrait_title='First title')['id'], child['id'])
        for kwargs in ({'portrait_title': 'Second title'}, {}, {'portrait_title': None}):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, 'Idempotency'):
                self.export(**kwargs)
        self.assertEqual(len(self.store.list()), 2)

    def test_inherited_and_explicit_title_share_idempotency(self):
        with self.store.db() as c:
            cp = dict(self.parent['checkpoints']['images'], portrait_title='Inherited')
            c.execute("UPDATE checkpoints SET value=? WHERE job=? AND stage='images'",
                      (json.dumps(cp), self.parent['id']))
        child = self.export()
        self.assertEqual(self.export(portrait_title='Inherited')['id'], child['id'])

    def test_renderer_applies_override_after_loading_translation_cache(self):
        cache = self.cache()
        cached_bytes = cache.read_bytes()
        self.parent['checkpoints']['images']['portrait_title'] = 'Display title'
        result, ass = self.captions(self.parent)
        self.assertEqual(result['short_title'], 'Display title')
        self.assertIn('Display title', ass)
        self.assertEqual(cache.read_bytes(), cached_bytes)

    def test_invalid_titles_are_rejected_before_child_allocation(self):
        outputs = set(self.store.outputs.iterdir())
        invalid = ['', '   ', 'x' * (TITLE_MAX + 1), 1, True, [], {},
                   'one\ntwo', 'one\rtwo', 'title\n', 'tab\ttitle', 'a\x00b',
                   'a\u2028b', 'a\u2029b', 'a\u200bb', r'title\Nnext',
                   r'{\an8}title', '<b>title</b>']
        for title in invalid:
            with self.subTest(title=title):
                with patch('videostudio.scene_editor.uuid.uuid4', side_effect=AssertionError('No child allocation')):
                    with self.assertRaisesRegex(ValueError, 'portrait_title'):
                        self.export(portrait_title=title)
        self.assertEqual(len(self.store.list()), 1)
        self.assertEqual(set(self.store.outputs.iterdir()), outputs)

    def test_title_max_boundary_is_accepted(self):
        title = 'Đ' * TITLE_MAX
        child = self.export(portrait_title=title)
        self.assertEqual(child['checkpoints']['images']['portrait_title'], title)

    def test_review_rejects_checkpoint_title_tampering(self):
        child = self.export(portrait_title='Approved title')
        for title in ('Changed title', None):
            with self.subTest(title=title):
                tampered = copy.deepcopy(child)
                tampered['checkpoints']['images']['portrait_title'] = title
                with self.assertRaisesRegex(ValueError, 'provenance'):
                    self.editor.require_user_review(tampered)

    def test_review_rejects_snapshot_title_tampering(self):
        child = self.export(portrait_title='Approved title')
        path = Path(child['checkpoints']['images']['editor_snapshot'])
        snapshot = json.loads(path.read_text(encoding='utf8'))
        snapshot['portrait_title'] = 'Changed title'
        atomic_json(path, snapshot)
        with self.assertRaisesRegex(ValueError, 'provenance'):
            self.editor.require_user_review(child)

    def test_snapshot_and_images_file_exist_before_queued_insert(self):
        original_db = self.store.db
        insertions = []

        class Connection:
            def __init__(proxy, connection):
                proxy.connection = connection

            def execute(proxy, sql, params=()):
                if sql.startswith('INSERT INTO jobs('):
                    output = Path(params[5])
                    snapshot = json.loads((output / 'visual-edit-snapshot.json').read_text(encoding='utf8'))
                    images = json.loads((output / 'images.json').read_text(encoding='utf8'))
                    self.assertEqual(snapshot['portrait_title'], 'Frozen title')
                    self.assertEqual(images['portrait_title'], 'Frozen title')
                    with original_db() as observer:
                        self.assertIsNone(observer.execute('SELECT id FROM jobs WHERE id=?', (params[0],)).fetchone())
                    insertions.append(params[0])
                return proxy.connection.execute(sql, params)

        @contextmanager
        def observed_db():
            with original_db() as c:
                yield Connection(c)

        with patch.object(self.store, 'db', observed_db):
            child = self.export(portrait_title='Frozen title')
        self.assertEqual(insertions, [child['id']])

    def test_images_checkpoint_write_failure_never_inserts_a_queued_child(self):
        def failing_write(path, data):
            if Path(path).name == 'images.json':
                raise OSError('Checkpoint write failed')
            atomic_json(path, data)

        original_db = self.store.db
        queued = []

        class Connection:
            def __init__(proxy, connection):
                proxy.connection = connection

            def execute(proxy, sql, params=()):
                if sql.startswith('INSERT INTO jobs('):
                    queued.append(params[0])
                return proxy.connection.execute(sql, params)

        @contextmanager
        def observed_db():
            with original_db() as c:
                yield Connection(c)

        with patch.object(self.store, 'db', observed_db), patch('videostudio.scene_editor.atomic_json', failing_write):
            with self.assertRaisesRegex(OSError, 'Checkpoint write failed'):
                self.export(portrait_title='Frozen title')
        self.assertEqual(queued, [])
        self.assertEqual(len(self.store.list()), 1)
        with self.store.db() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM scene_exports').fetchone()[0], 0)
            self.assertEqual(c.execute('SELECT count(*) FROM checkpoints WHERE job!=?',
                                       (self.parent['id'],)).fetchone()[0], 0)


if __name__ == '__main__':
    unittest.main()
