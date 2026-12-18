import io
import json
import tempfile
import unittest
from pathlib import Path
from PIL import Image

from videostudio import archival_images, image_pool


def _fake_png(w=600, h=400, color=(40, 80, 120)):
    buf = io.BytesIO()
    Image.new('RGB', (w, h), color).save(buf, format='JPEG')
    return buf.getvalue()


class ArchivalImagesTests(unittest.TestCase):
    def test_ensure_archival_pool_fetches_interleaves_and_caches(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / 'pools'
            out = Path(folder) / 'job'
            out.mkdir()
            job = {
                'id': 'job-archival-1',
                'output': str(out),
                'request': {
                    'project': 'Bí ẩn tàu Mary Celeste',
                    'workflow_mode': 'provided_narration',
                    'content_style': 'case',
                },
            }
            scenes = [
                {'narration': 'Tàu Mary Celeste trôi dạt giữa Đại Tây Dương.'},
                {'narration': 'Thuyền trưởng Benjamin Briggs rời cảng New York.'},
            ]
            def fake_json(url):
                if 'list=search' in url:
                    if 'Mary' in url:
                        return {'query': {'search': [{'title': 'Mary Celeste'}]}}
                    return {'query': {'search': [{'title': 'Benjamin Briggs'}]}}
                if 'prop=images' in url:
                    if 'Mary' in url:
                        return {'query': {'pages': {'1': {'images': [
                            {'title': 'File:Mary_Celeste_1861.jpg'},
                            {'title': 'File:Icon_skip.svg'},
                        ]}}}}
                    return {'query': {'pages': {'2': {'images': [
                        {'title': 'File:Briggs_desk.jpg'},
                    ]}}}}
                if 'prop=imageinfo' in url:
                    if 'Mary_Celeste' in url:
                        return {'query': {'pages': {'10': {
                            'title': 'File:Mary_Celeste_1861.jpg',
                            'imageinfo': [{'url': 'https://example.org/mc.jpg', 'width': 800, 'height': 600, 'mime': 'image/jpeg'}],
                        }}}}
                    return {'query': {'pages': {'20': {
                        'title': 'File:Briggs_desk.jpg',
                        'imageinfo': [{'url': 'https://example.org/desk.jpg', 'width': 900, 'height': 700, 'mime': 'image/jpeg'}],
                    }}}}
                return {}

            downloads = []
            def fake_dl(url):
                downloads.append(url)
                return _fake_png()

            pid = archival_images.ensure_archival_pool(
                job,
                scenes,
                ask_chatgpt=lambda _p: {'topics': ['Mary Celeste', 'Benjamin Briggs']},
                root=root,
                http_json=fake_json,
                downloader=fake_dl,
                delay_seconds=0,
            )
            self.assertIsNotNone(pid)
            loaded = image_pool.load_pool(pid, root=root)
            self.assertEqual(len(loaded), 2)
            self.assertTrue(all(x.get('usage') == 'direct' for x in loaded))
            self.assertEqual(len(downloads), 2)

            # Second call hits cache without re-downloading
            pid2 = archival_images.ensure_archival_pool(
                job, scenes, ask_chatgpt=lambda _p: self.fail('should use cache'),
                root=root, http_json=fake_json, downloader=fake_dl, delay_seconds=0,
            )
            self.assertEqual(pid2, pid)
            self.assertEqual(len(downloads), 2)

    def test_skips_meme_and_preserves_existing_reference_pool(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            self.assertIsNone(archival_images.ensure_archival_pool(
                {'id': 'm1', 'output': str(out), 'request': {'workflow_mode': 'meme'}},
                [], delay_seconds=0,
            ))
            self.assertEqual(archival_images.ensure_archival_pool(
                {'id': 'm2', 'output': str(out), 'request': {'workflow_mode': 'provided_narration', 'reference_pool': 'a' * 32}},
                [], delay_seconds=0,
            ), 'a' * 32)


if __name__ == '__main__':
    unittest.main()
