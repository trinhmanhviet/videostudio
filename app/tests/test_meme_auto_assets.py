"""Automatic prop resolution uses local fixtures, never a model or browser."""
import copy
import importlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image
from videostudio import meme_editor, providers
from videostudio.core import Cancelled, PermanentError


class AutoPropsTests(unittest.TestCase):
    def setUp(self):
        # A missing implementation is a test failure during the initial TDD run.
        try:
            self.auto = importlib.import_module('videostudio.meme_auto_assets')
        except ModuleNotFoundError:
            self.fail('meme_auto_assets.ensure_props has not been implemented')
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        catalog = self.root / 'catalog'
        self.library = catalog / 'library'
        self.library.mkdir(parents=True)
        self.ms = self.root / 'props'
        self.ms.mkdir()
        self.catalog = catalog / 'library.json'
        self.catalog.write_text('{"items": []}', encoding='utf8')
        for p in (
            patch.multiple(meme_editor, CATALOG_DIR=catalog, LIBRARY_DIR=self.library,
                           LIBRARY_JSON=self.catalog, MS_PROPS_DIR=self.ms),
            patch.object(self.auto, 'DATA_ROOT', self.root / 'data'),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.job = {'id': 'test-job', 'output': str(self.root / 'job'), 'request': {}}
        Path(self.job['output']).mkdir()
        self.submitted = []
        self.pipeline = SimpleNamespace(comfy_asset=Mock(side_effect=self.comfy), store=Mock())
        self.graph = patch.object(providers, 'image_graph', side_effect=lambda prompt, seed, prefix, size: {
            'prompt': prompt, 'seed': seed, 'prefix': prefix, 'size': size})
        self.graph.start()
        self.addCleanup(self.graph.stop)
        self.check = Mock()

    def comfy(self, job, kind, graph, path, check):
        check()
        receipt = Path(job['output']) / (kind + '-receipt.json')
        if not receipt.exists():
            self.submitted.append(kind)
            receipt.write_text(json.dumps({'prompt_id': 'prompt-' + kind}))
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.png(path)
        return {'path': str(path), 'prompt_id': json.loads(receipt.read_text())['prompt_id']}

    @staticmethod
    def png(path):
        picture = Image.new('RGBA', (16, 16), (0, 0, 0, 0))
        picture.putpixel((8, 8), (255, 255, 255, 255))
        picture.save(path)

    def script(self, label='Ấm nước men trắng', pid='am_nuoc'):
        return {'props': {pid: {'asset': None, 'label': label}},
                'beats': [{'text': 'Giữ nguyên lời kể.', 'props': {pid: {'placement': 'held', 'owner': 'bo'}}}]}

    def run_props(self, script):
        return self.auto.ensure_props(self.pipeline, self.job, script, self.check)

    def add_asset(self, aid, label, file=None):
        self.png(self.library / (aid + '.png'))
        data = json.loads(self.catalog.read_text(encoding='utf8'))
        data['items'].append({'id': aid, 'label': label, 'kind': 'prop',
                              'file': file or 'library/' + aid + '.png'})
        self.catalog.write_text(json.dumps(data, ensure_ascii=False), encoding='utf8')

    def test_generate_register_and_copy_without_changing_literal_subject_or_white_object(self):
        script = self.script('Cần câu mới mua có gắn chuông', 'can_cau')
        original = copy.deepcopy(script)
        result = self.run_props(script)
        self.assertEqual(script, original)
        self.assertIsNot(result, script)
        self.assertEqual(result['beats'], script['beats'])
        aid = result['props']['can_cau']['asset']
        self.assertIn(aid, meme_editor.load_prop_library())
        prompt = providers.image_graph.call_args.args[0]
        self.assertIn('- Vật thể: Cần câu mới mua có gắn chuông\n', prompt)
        self.assertEqual(providers.image_graph.call_args.kwargs['size'], (1024, 1024))
        with Image.open(self.library / (aid + '.png')) as picture:
            self.assertEqual(picture.getpixel((8, 8)), (255, 255, 255, 255))
        self.pipeline.store.log.assert_called()

    def test_persistent_cache_reuses_across_jobs_and_prop_ids_even_with_ambiguous_labels(self):
        first = self.run_props(self.script())['props']['am_nuoc']['asset']
        self.add_asset('owner_duplicate', 'Ấm nước men trắng')
        self.job = {**self.job, 'id': 'other', 'output': str(self.root / 'other')}
        Path(self.job['output']).mkdir()
        result = self.run_props(self.script(pid='another'))
        self.assertEqual(result['props']['another']['asset'], first)
        self.assertEqual(len(self.submitted), 1)
        self.assertTrue(list((self.root / 'data' / 'meme-prop-cache').glob('*.json')))

    def test_resume_does_not_generate_or_register_twice(self):
        first = self.run_props(self.script())
        again = self.run_props(self.script())
        self.assertEqual(first, again)
        self.assertEqual(len(self.submitted), 1)
        self.assertEqual(len(json.loads(self.catalog.read_text())['items']), 1)

    def test_cancelled_comfy_poll_resumes_same_prompt_and_kind(self):
        def interrupted(job, kind, graph, path, check):
            receipt = Path(job['output']) / (kind + '-receipt.json')
            receipt.write_text(json.dumps({'prompt_id': 'already-submitted'}))
            raise Cancelled()
        self.pipeline.comfy_asset.side_effect = interrupted
        with self.assertRaises(Cancelled):
            self.run_props(self.script())
        before = self.pipeline.comfy_asset.call_args
        self.pipeline.comfy_asset.side_effect = self.comfy
        self.run_props(self.script())
        after = self.pipeline.comfy_asset.call_args
        self.assertEqual(before.args[1:4], after.args[1:4])
        self.assertEqual(self.submitted, [])

    def test_unshown_mentioned_and_hidden_props_are_not_generated(self):
        script = self.script()
        script['beats'] = [{'text': 'Nhắc đến lươn đồng và ấm nước.',
                            'props': {'am_nuoc': {'placement': 'hidden'}}}]
        script['props']['luon_dong'] = {'asset': None, 'label': 'Lươn đồng'}
        self.assertEqual(self.run_props(script), script)
        self.pipeline.comfy_asset.assert_not_called()

    def test_builtin_vat_door_straw_skip_only_their_matching_props(self):
        script = {'props': {pid: {'asset': None, 'label': pid} for pid in ('vat', 'door', 'straw')},
                  'beats': [{'props': {pid: {'placement': 'table'}},
                             'stage': [{'kind': pid, 'actor': 'bo', 'prop': pid}]}
                            for pid in ('vat', 'door', 'straw')]}
        # Each beat explicitly hides the previous builtins.
        for beat in script['beats']:
            for pid in script['props']:
                beat['props'].setdefault(pid, {'placement': 'hidden'})
        self.assertEqual(self.run_props(script), script)
        self.pipeline.comfy_asset.assert_not_called()

    def test_builtin_in_one_beat_does_not_hide_a_later_real_prop(self):
        script = self.script()
        script['beats'][0]['stage'] = [{'kind': 'vat', 'actor': 'bo', 'prop': 'am_nuoc'}]
        script['beats'].append({'props': {'am_nuoc': {'placement': 'table'}}})
        self.assertIsNotNone(self.run_props(script)['props']['am_nuoc']['asset'])

    def test_cue_and_real_stage_props_are_visible(self):
        script = {'props': {pid: {'asset': None, 'label': pid} for pid in ('cup', 'bed', 'pot', 'seat')},
                  'beats': [{'cue': {'props': {'cup': {'placement': 'held', 'owner': 'bo'}}},
                             'stage': [{'kind': 'bed', 'actor': 'bo', 'prop': 'bed'},
                                       {'kind': 'heated_seat', 'actor': 'bo', 'pot': 'pot', 'seat': 'seat'}]}]}
        result = self.run_props(script)
        self.assertTrue(all(card['asset'] for card in result['props'].values()))
        self.assertEqual(len(self.submitted), 4)

    def test_drink_stage_requires_real_prop_even_without_placement(self):
        script = self.script()
        script['beats'] = [{'stage': [{'kind': 'drink', 'actor': 'bo', 'prop': 'am_nuoc'}]}]
        self.assertIsNotNone(self.run_props(script)['props']['am_nuoc']['asset'])

    def test_existing_owner_asset_is_unchanged(self):
        script = self.script()
        script['props']['am_nuoc']['asset'] = 'owner-chosen-asset'
        self.assertEqual(self.run_props(script), script)
        self.pipeline.comfy_asset.assert_not_called()

    def test_exact_label_reuse_normalizes_only_whitespace(self):
        self.add_asset('owner', 'Ấm  nước\tmen trắng')
        result = self.run_props(self.script())
        self.assertEqual(result['props']['am_nuoc']['asset'], 'owner')
        self.pipeline.comfy_asset.assert_not_called()

    def test_ambiguous_or_keyword_label_is_not_guessed(self):
        for aid in ('a', 'b'):
            self.add_asset(aid, 'Ấm nước men trắng')
        self.add_asset('keyword', 'Ấm nước')
        result = self.run_props(self.script())
        self.assertNotIn(result['props']['am_nuoc']['asset'], ('a', 'b', 'keyword'))
        self.assertEqual(len(self.submitted), 1)

    def test_changed_cached_file_cannot_bypass_hash_via_exact_label(self):
        aid = self.run_props(self.script())['props']['am_nuoc']['asset']
        Image.new('RGBA', (16, 16), 'red').save(self.library / (aid + '.png'))
        result = self.run_props(self.script())
        self.assertNotEqual(result['props']['am_nuoc']['asset'], aid)
        self.assertTrue((self.library / (aid + '.png')).is_file())

    def test_cache_requires_catalog_presence(self):
        self.run_props(self.script())
        self.catalog.write_text('{"items": []}')
        for path in self.ms.glob('*.png'):
            path.unlink()
        result = self.run_props(self.script())
        self.assertIn(result['props']['am_nuoc']['asset'], meme_editor.load_prop_library())
        self.assertEqual(len(json.loads(self.catalog.read_text())['items']), 1)

    def test_unsafe_catalog_path_is_not_reused_even_if_file_exists(self):
        outside = self.root / 'outside.png'
        self.png(outside)
        self.add_asset('unsafe', 'Ấm nước men trắng', '../outside.png')
        result = self.run_props(self.script())
        self.assertNotEqual(result['props']['am_nuoc']['asset'], 'unsafe')

    def test_generation_budget_fails_before_gpu_work(self):
        script = {'props': {f'p{i}': {'asset': None, 'label': f'Vật {i}'} for i in range(9)},
                  'beats': [{'props': {f'p{i}': {'placement': 'table'} for i in range(9)}}]}
        with self.assertRaisesRegex(PermanentError, '8|limit|giới hạn'):
            self.run_props(script)
        self.pipeline.comfy_asset.assert_not_called()

    def test_unknown_visible_prop_and_missing_label_fail_actionably(self):
        for script in ({'props': {}, 'beats': [{'props': {'ghost': {'placement': 'table'}}}]},
                       self.script(label='')):
            with self.subTest(script=script), self.assertRaises(PermanentError):
                self.run_props(script)
        self.pipeline.comfy_asset.assert_not_called()

    def test_generation_failure_is_permanent_and_identifies_prop(self):
        self.pipeline.comfy_asset.side_effect = RuntimeError('Comfy unavailable')
        with self.assertRaisesRegex(PermanentError, 'am_nuoc.*Comfy unavailable'):
            self.run_props(self.script())

    def test_cancellation_check_propagates_without_work(self):
        self.check.side_effect = Cancelled()
        with self.assertRaises(Cancelled):
            self.run_props(self.script())
        self.pipeline.comfy_asset.assert_not_called()

    def test_job_receipt_reuses_asset_when_shared_cache_is_lost_and_labels_ambiguous(self):
        first = self.run_props(self.script())['props']['am_nuoc']['asset']
        self.add_asset('duplicate', 'Ấm nước men trắng')
        for path in (self.root / 'data' / 'meme-prop-cache').glob('*.json'):
            path.unlink()
        self.run_props(self.script())
        self.assertEqual(len(json.loads(self.catalog.read_text())['items']), 2)
        self.assertEqual(self.run_props(self.script())['props']['am_nuoc']['asset'], first)

    def test_cache_requires_catalog_entry_even_when_mirror_survives(self):
        first = self.run_props(self.script())['props']['am_nuoc']['asset']
        self.catalog.write_text('{"items": []}')
        self.assertTrue((self.ms / (first + '.png')).is_file())
        self.run_props(self.script())
        self.assertEqual(len(json.loads(self.catalog.read_text())['items']), 1)

    def test_generation_budget_persists_across_resume(self):
        for i in range(8):
            self.run_props(self.script(label=f'Đạo cụ {i}', pid=f'p{i}'))
        with self.assertRaisesRegex(PermanentError, '8|limit'):
            self.run_props(self.script(label='Đạo cụ thứ chín'))
        self.assertEqual(len(self.submitted), 8)

    def test_unknown_stage_is_rejected_before_generation(self):
        script = self.script()
        script['beats'][0]['stage'] = [{'kind': 'invented', 'actor': 'bo'}]
        with self.assertRaisesRegex(PermanentError, 'stage'):
            self.run_props(script)
        self.pipeline.comfy_asset.assert_not_called()

    def test_bed_without_declared_prop_and_jump_need_no_asset(self):
        script = {'props': {}, 'beats': [{'stage': [{'kind': 'bed', 'actor': 'bo'},
                                                  {'kind': 'jump', 'actor': 'bo'}]}]}
        self.assertEqual(self.run_props(script), script)
        self.pipeline.comfy_asset.assert_not_called()

    def test_duplicate_subjects_generate_once_and_logs_belong_to_images(self):
        script = self.script()
        script['props']['second'] = copy.deepcopy(script['props']['am_nuoc'])
        script['beats'][0]['props']['second'] = {'placement': 'table'}
        result = self.run_props(script)
        self.assertEqual(result['props']['second']['asset'], result['props']['am_nuoc']['asset'])
        self.assertEqual(len(self.submitted), 1)
        self.assertTrue(all(call.args[1] == 'images' for call in self.pipeline.store.log.call_args_list))

    def test_literal_label_containing_resolution_is_preserved(self):
        self.run_props(self.script(label='Tấm bảng 512x512 màu trắng'))
        self.assertIn('- Vật thể: Tấm bảng 512x512 màu trắng\n',
                      providers.image_graph.call_args.args[0])

    def test_owner_file_collision_is_never_overwritten(self):
        first = self.run_props(self.script())['props']['am_nuoc']['asset']
        Image.new('RGBA', (16, 16), 'blue').save(self.library / (first + '.png'))
        owner_bytes = (self.library / (first + '.png')).read_bytes()
        result = self.run_props(self.script())
        self.assertNotEqual(result['props']['am_nuoc']['asset'], first)
        self.assertEqual((self.library / (first + '.png')).read_bytes(), owner_bytes)

    def test_cache_json_path_is_ignored(self):
        first = self.run_props(self.script())['props']['am_nuoc']['asset']
        cache = next((self.root / 'data' / 'meme-prop-cache').glob('*.json'))
        record = json.loads(cache.read_text())
        record['path'] = str(self.root / 'unregistered.png')
        cache.write_text(json.dumps(record))
        self.assertEqual(self.run_props(self.script())['props']['am_nuoc']['asset'], first)
        self.assertEqual(len(self.submitted), 1)

if __name__ == '__main__':
    unittest.main()


