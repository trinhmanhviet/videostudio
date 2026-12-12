import os
import tempfile
import unittest
from pathlib import Path
from PIL import Image

from videostudio import assistant_media


class AssistantMediaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_high_entropy_3mb_png_compresses_strictly_under_250kb(self):
        # Random RGB noise is worst-case high-entropy image (>3 MB PNG)
        noisy = Image.frombytes("RGB", (1920, 1080), os.urandom(1920 * 1080 * 3))
        src = self.root / "huge.png"
        noisy.save(src, format="PNG")
        self.assertGreater(src.stat().st_size, 2_500_000)

        cache_dir = self.root / "thumbs"
        thumb = assistant_media.make_adaptive_thumbnail(src, cache_dir, max_bytes=256_000)
        self.assertTrue(thumb.is_file())
        self.assertLessEqual(thumb.stat().st_size, 256_000)

        # Verify valid JPEG
        with Image.open(thumb) as im:
            self.assertEqual(im.format, "JPEG")

    def test_byte_range_parsing_and_chunked_streaming(self):
        sample = self.root / "clip.mp4"
        payload = bytes(range(256)) * 400  # 102,400 bytes
        sample.write_bytes(payload)
        total = len(payload)

        self.assertEqual(assistant_media.parse_byte_range("bytes=0-1023", total), (0, 1023, 1024))
        self.assertEqual(assistant_media.parse_byte_range("bytes=100000-", total), (100000, total - 1, total - 100000))
        self.assertEqual(assistant_media.parse_byte_range("bytes=-500", total), (total - 500, total - 1, 500))

        with self.assertRaises(ValueError):
            assistant_media.parse_byte_range("bytes=200000-200100", total)
        with self.assertRaises(ValueError):
            assistant_media.parse_byte_range("bytes=500-100", total)

        streamed = b"".join(assistant_media.iter_file_range(sample, 123, 4567, chunk_size=512))
        self.assertEqual(streamed, payload[123 : 4567 + 1])


if __name__ == "__main__":
    unittest.main()
