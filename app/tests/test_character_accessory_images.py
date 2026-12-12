import copy
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from fastapi.testclient import TestClient

from videostudio.api import create_app
from videostudio.character_store import apply_roster_to_cast, load_roster
from videostudio.core import Store
from videostudio.meme_animation_script import AnimationCatalog, validate


class CharacterAccessoryImageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        source = Path(__file__).resolve().parents[1] / 'memestudio/assets'
        self.pack = self.root / 'memestudio/assets'
        self.wardrobe = self.pack / 'rig/wardrobe'
        self.wardrobe.mkdir(parents=True)
        shutil.copyfile(source / 'rig/wardrobe/wardrobe.json', self.wardrobe / 'wardrobe.json')
        (self.pack / 'rig/faces').mkdir()
        shutil.copyfile(source / 'rig/faces/faces.json', self.pack / 'rig/faces/faces.json')
        (self.pack / 'backgrounds').mkdir()
        (self.pack / 'backgrounds/bg_test.png').touch()
        self.original = next(i for i in self.catalog()['items'] if i['id'] == 'rau_quai_non')
        self.source_png = self.wardrobe / self.original['file']
        self.source_png.parent.mkdir()
        shutil.copyfile(source / 'rig/wardrobe' / self.original['file'], self.source_png)
        self.store_file = self.root / 'characters.json'
        # Only fixture paths are patched; the real wardrobe and owner roster stay untouched.
        for target, value in [
            ('videostudio.character_store.DEFAULT_STORE_PATH', self.store_file),
            ('videostudio.wardrobe_variants.WARDROBE_ROOT', self.wardrobe),
            ('videostudio.meme_animation_script.AnimationCatalog',
             lambda: AnimationCatalog(self.root / 'memestudio')),
        ]:
            p = patch(target, value)
            p.start()
            self.addCleanup(p.stop)
        self.client = TestClient(create_app(
            store=Store(self.root / 'jobs.db', self.root / 'videos'), worker_enabled=False))
        self.roster_before = copy.deepcopy(load_roster())

    def catalog(self):
        return json.loads((self.wardrobe / 'wardrobe.json').read_text(encoding='utf8'))

    def png(self, size=None, opaque=False, format='PNG'):
        im = Image.new('RGBA', size or tuple(self.original['size']), (30, 30, 30, 255))
        if not opaque:
            im.putpixel((0, 0), (0, 0, 0, 0))
        out = io.BytesIO()
        im.save(out, format=format)
        return out.getvalue()

    def upload(self, content, **kwargs):
        return self.client.post('/api/characters/accessories/rau_quai_non/image',
                                content=content, headers={'Content-Type': 'image/png'}, **kwargs)

    def test_upload_copies_metadata_without_changing_source_or_roster(self):
        source_before = self.source_png.read_bytes()
        image = self.png()
        res = self.upload(image)
        self.assertEqual(res.status_code, 200, res.text)
        item = res.json()['accessory']
        self.assertNotEqual(item['id'], self.original['id'])
        self.assertRegex(item['id'], r'^[a-z_][a-z0-9_]{0,63}$')
        self.assertEqual({k: v for k, v in item.items() if k not in ('id', 'file')},
                         {k: v for k, v in self.original.items() if k not in ('id', 'file')})
        self.assertEqual((self.wardrobe / item['file']).read_bytes(), image)
        self.assertEqual(self.source_png.read_bytes(), source_before)
        self.assertEqual(load_roster(), self.roster_before)
        self.assertIn(item, self.catalog()['items'])
        self.assertIn(item, self.client.get('/api/characters').json()['catalog']['accessories'])
        downloaded = self.client.get(f"/api/characters/accessories/{item['id']}/image")
        self.assertEqual(downloaded.content, image)
        self.assertIn('attachment', downloaded.headers['content-disposition'])
        another = self.upload(image).json()['accessory']
        self.assertNotEqual(item['id'], another['id'])
        self.assertIn(item, self.catalog()['items'])

    def test_invalid_images_leave_catalog_and_source_unchanged(self):
        catalog_before = (self.wardrobe / 'wardrobe.json').read_bytes()
        source_before = self.source_png.read_bytes()
        for label, content in [
            ('not an image', b'not png'),
            ('wrong canvas', self.png(size=(10, 10))),
            ('opaque', self.png(opaque=True)),
            ('not PNG', self.png(format='WEBP')),
            ('truncated', self.png()[:60]),
        ]:
            with self.subTest(label=label):
                self.assertEqual(self.upload(content).status_code, 422)
        self.assertEqual(self.upload(b'x' * (10 * 1024 * 1024 + 1)).status_code, 413)
        self.assertEqual((self.wardrobe / 'wardrobe.json').read_bytes(), catalog_before)
        self.assertEqual(self.source_png.read_bytes(), source_before)
        self.assertFalse((self.wardrobe / 'custom').exists())

    def test_upload_checks_origin_type_and_accessory_id(self):
        url = '/api/characters/accessories/rau_quai_non/image'
        self.assertEqual(self.client.post(url, content=self.png(), headers={
            'Origin': 'http://untrusted.test', 'Content-Type': 'image/png'}).status_code, 403)
        self.assertEqual(self.client.post(url, content=self.png(), headers={
            'Content-Type': 'image/jpeg'}).status_code, 415)
        for aid in ('missing', 'ao_ba_lo_trang'):
            self.assertEqual(self.client.post(f'/api/characters/accessories/{aid}/image',
                content=self.png(), headers={'Content-Type': 'image/png'}).status_code, 404)
        self.assertEqual(self.client.get(url).content, self.source_png.read_bytes())

    def test_variant_save_reload_and_render_asset_handoff(self):
        image = self.png()
        res = self.upload(image)
        self.assertEqual(res.status_code, 200, res.text)
        item = res.json()['accessory']
        bo = copy.deepcopy(self.roster_before[0])
        offset = {'dx': -12, 'dy': -3, 'scale': 1.17, 'rotation': 7}
        bo['acc'] = [{'id': item['id'], **offset}, {'id': 'rau_mep', 'scale': 1.59}]
        saved = self.client.post('/api/characters', json=bo)
        self.assertEqual(saved.status_code, 200, saved.text)
        reloaded = next(c for c in self.client.get('/api/characters').json()['characters'] if c['id'] == 'bo')
        cast = apply_roster_to_cast({'bo': {'name': 'Bo'}}, [reloaded])
        catalog = AnimationCatalog(self.root / 'memestudio')
        result = validate({'title': ['A', 'B'], 'payoff': ['A', 'B'], 'cast': cast,
            'scenes': {'check': {'bg': 'bg_test', 'cast': ['bo']}}}, catalog,
            {'voice_id': 'validation', 'duration_seconds': 15}, metadata_only=True)
        accessory = result['cast']['bo']['acc'][0]
        self.assertEqual(accessory, {'id': item['id'], **offset})
        # Same catalog ID -> WARD/item['file'] lookup used by make_episode.character().
        render_item = catalog.accessories[accessory['id']]
        self.assertEqual(render_item['per_face'], self.original['per_face'])
        self.assertEqual((self.wardrobe / render_item['file']).read_bytes(), image)


if __name__ == '__main__':
    unittest.main()
