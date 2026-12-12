import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image, ImageDraw
from videostudio import meme_editor


class PropBackgroundTests(unittest.TestCase):
    def test_background_cleanup_preserves_enclosed_white_material(self):
        picture=Image.new('RGBA',(12,12),'white')
        ImageDraw.Draw(picture).rectangle((2,2,9,9),outline='black',width=2)
        data=io.BytesIO();picture.save(data,format='PNG')
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            with patch.multiple(meme_editor,LIBRARY_JSON=root/'library.json',LIBRARY_DIR=root/'lib',MS_PROPS_DIR=root/'props'):
                result=meme_editor.save_prop_asset('white_cup',data.getvalue(),'White cup')
            with Image.open(result['path']) as saved:
                self.assertEqual(saved.getpixel((0,0))[3],0)
                self.assertEqual(saved.getpixel((5,5)),(255,255,255,255))
