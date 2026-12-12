"""Meme rig phase 1: real-size props, floor placement and body poses (fixtures only, no TTS or render)."""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MS = ROOT / 'memestudio'
sys.path.insert(0, str(MS / 'engine'))
import prop_layer  # noqa: E402

LIBRARY = ROOT / 'assets/Meme_Animation_Asset_Pack/catalog/library'
STAGE = {'ground_y': 897, 'unit': 2.6, 'body_half': 104, 'center': 800, 'world_w': 1600}


def boxes(html):
    return [tuple(float(v) for v in m) for m in
            re.findall(r'left:([-\d.]+)px;top:([-\d.]+)px;width:([\d.]+)px;height:([\d.]+)px', html)]


class PropSizeTests(unittest.TestCase):
    sizes = prop_layer.load_sizes(MS / 'assets/prop_sizes.json')

    def test_size_table_covers_the_library_and_rejects_bad_rows(self):
        self.assertEqual(self.sizes['crutches'], (0.62, 'underarm'))
        self.assertGreater(len(self.sizes), 100)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'sizes.json'
            path.write_text(json.dumps({'_doc': 'x', 'a': [0.5, 'hand'], 'b': [9, 'hand'], 'c': [0.2, 'fly']}), encoding='utf-8')
            self.assertEqual(prop_layer.load_sizes(path), {'a': (0.5, 'hand')})
        self.assertEqual(prop_layer.load_sizes(Path('missing.json')), {})

    def test_crutch_is_held_at_real_length_with_its_top_near_the_armpit(self):
        path = LIBRARY / 'crutches.png'
        layout = prop_layer.sized_layout(path, self.sizes['crutches'])
        self.assertAlmostEqual(layout['grip_y'], 0.3, delta=0.1)
        props = {'nang': {'asset': 'crutches', 'label': 'Nạng'}}
        beat = {'i': 0, 'start': 0, 'end': 1, 'props': {'nang': {'placement': 'held', 'owner': 'bo'}}}
        scene = {'id': 's', 'start': 0, 'end': 1, 'x': {'bo': 800}, 'beats': [beat]}
        html = prop_layer.layer(props, scene, {'crutches': path}, lambda a, b: b, owner='bo', sizes=self.sizes)
        left, top, width, height = boxes(html)[0]
        _, (l, t, r, b) = prop_layer._image_geometry(path)
        shown = max(r - l, b - t) * width / prop_layer._image_geometry(path)[0][0]
        self.assertAlmostEqual(shown, 0.62 * 192, delta=2)          # rig units, about the size of a person's leg+torso
        self.assertLess(top, -20)                                   # starts above the hand
        self.assertGreater(top + height, 60)                        # and reaches the floor (soles at ~52)

    def test_floor_objects_stand_on_the_ground_next_to_their_character_without_overlaps(self):
        props = {'noi': {'asset': 'cooking_pot', 'label': 'Nồi'}, 'xo': {'asset': 'bucket', 'label': 'Xô'},
                 'ghe': {'asset': 'plastic_stool', 'label': 'Ghế'}}
        library = {k: LIBRARY / f'{k}.png' for k in ('cooking_pot', 'bucket', 'plastic_stool')}
        beat = {'i': 0, 'start': 0, 'end': 1, 'props': {
            'noi': {'placement': 'table', 'near': 'con'}, 'xo': {'placement': 'table', 'near': 'con'},
            'ghe': {'placement': 'held', 'owner': 'bo'}}}                 # too big to hold: stands on the floor
        scene = {'id': 's', 'start': 0, 'end': 1, 'x': {'bo': 560, 'con': 1040}, 'beats': [beat]}
        html = prop_layer.layer(props, scene, library, lambda a, b: b, sizes=self.sizes, stage=STAGE)
        placed = boxes(html)
        self.assertEqual(len(placed), 3)
        spans = []
        for (pid, asset), (left, top, width, height) in zip((('noi', 'cooking_pot'), ('xo', 'bucket'), ('ghe', 'plastic_stool')), placed):
            _, (l, t, r, b) = prop_layer._image_geometry(library[asset])
            k = width / prop_layer._image_geometry(library[asset])[0][0]
            self.assertAlmostEqual(top + b * k, STAGE['ground_y'], delta=0.5)   # visible bottom on the floor
            spans.append((left + l * k, left + r * k))
        bodies = [(x - 104, x + 104) for x in scene['x'].values()]
        for i, (a, b) in enumerate(spans):
            for c, d in spans[i + 1:] + bodies:
                self.assertTrue(b <= c or a >= d, (spans, bodies))
        self.assertLess(abs((spans[0][0] + spans[0][1]) / 2 - 1040), 260)     # the pot is next to "con"
        self.assertEqual(prop_layer.layer(props, scene, library, lambda a, b: b, owner='bo', sizes=self.sizes, stage=STAGE), '')


class PoseSpriteCatalogTests(unittest.TestCase):
    def test_lying_head_covers_the_drawn_neck_stub(self):
        import math
        import numpy as np
        from PIL import Image
        rig = MS / 'assets/rig'
        head = np.asarray(Image.open(rig/'faces/head_base.png').convert('RGBA'))[:, :, 3]
        items = json.loads((rig/'poses/poses.json').read_text(encoding='utf8'))['items']
        for item in items:
            if item['pose'] != 'lie_back': continue
            with self.subTest(costume=item['costume']):
                body = np.asarray(Image.open(rig/'poses'/item['file']).convert('RGBA'))
                stub = (body[:, :, 3] > 128) & (body[:, :, :3].min(axis=2) > 220)
                stub[:, int(body.shape[1]*.25):] = False
                yy, xx = np.nonzero(stub)
                dx, dy = (xx-item['neck'][0])*item['scale'], (yy-item['neck'][1])*item['scale']
                r = math.radians(item['head_rotation']); c, s = math.cos(r), math.sin(r)
                hx = np.rint((c*dx+s*dy)/.6372+86.5).astype(int)
                hy = np.rint((-s*dx+c*dy)/.6372+143).astype(int)
                valid = (hx>=0)&(hx<head.shape[1])&(hy>=0)&(hy<head.shape[0])
                covered = np.zeros(len(xx), dtype=bool)
                covered[valid] = head[hy[valid], hx[valid]] > 128
                self.assertGreater(float(covered.mean()), .99, 'White neck fragment protrudes past the assembled head')

    def test_head_pivot_meets_sprite_neck_in_both_directions(self):
        import ast
        import math
        source = (MS / 'engine/make_episode.py').read_text(encoding='utf8')
        fn = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == 'sprite_neck')
        scope = {'GROUND_UNITS': 52.6, 'NECK': (3, -52)}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), '<sprite-neck>', 'exec'), scope)
        preview_source = ast.parse((MS / 'tools/import_rig_poses.py').read_text(encoding='utf8'))
        preview_fn = next(n for n in preview_source.body if isinstance(n, ast.FunctionDef) and n.name == 'head_placement')
        exec(compile(ast.Module(body=[preview_fn], type_ignores=[]), '<preview-neck>', 'exec'), scope)
        items = json.loads((MS / 'assets/rig/poses/poses.json').read_text(encoding='utf8'))['items']
        for item in items:
            for side in (-1, 1):
                with self.subTest(costume=item['costume'], pose=item['pose'], side=side):
                    dx, dy, _ = scope['sprite_neck'](item, side)
                    neck_x = (item['neck'][0] - item['size'][0]/2)*item['scale']*side
                    neck_y = 52.6 - (item['ground'] - item['neck'][1])*item['scale']
                    # The chin pivot must meet the collar, not merely sit near a
                    # nontransparent pixel somewhere on the unassembled body.
                    self.assertLess(math.hypot(3+dx-neck_x, -52+dy-neck_y), .02)
                    preview_x, preview_y = scope['head_placement'](item)
                    self.assertLess(math.hypot(preview_x*side-neck_x, preview_y-neck_y), .02)

    def test_every_drawn_pose_exists_and_its_neck_sits_on_the_drawing(self):
        catalog = json.loads((MS / 'assets/rig/poses/poses.json').read_text(encoding='utf-8'))
        from PIL import Image
        seen = set()
        for item in catalog['items']:
            path = MS / 'assets/rig/poses' / item['file']
            with Image.open(path) as image:
                self.assertEqual(list(image.size), item['size'], item['file'])
                self.assertEqual(image.mode, 'RGBA')
                alpha = image.getchannel('A')
                x, y = (min(max(int(v), 0), s - 1) for v, s in zip(item['neck'], image.size))
                near = alpha.crop((max(0, x - 12), max(0, y - 12), x + 13, y + 13))
                self.assertGreater(max(near.getdata()), 0, f"{item['file']}: neck point off the drawing")
                self.assertGreaterEqual(item['ground'], image.height - 8)
            seen.add((item['costume'], item['pose']))
        for costume in ('ao_ba_lo_trang', 'ao_phong_xanh', 'so_mi_hoc_sinh', 'ao_ba_ba_nau'):
            self.assertEqual({p for c, p in seen if c == costume}, set(catalog['poses']), costume)


class PoseValidationTests(unittest.TestCase):
    def check(self, beats_extra, props=None, costume=None):
        script = json.loads((MS / 'episodes/ep1/script.json').read_text(encoding='utf-8'))
        if costume:
            script['cast']['bo']['costume'] = costume
        script['props'] = props or {'ghe': {'asset': 'plastic_stool', 'label': 'Ghế'}}
        script['beats'] = [dict(script['beats'][0], **beats_extra)]
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'script.json').write_text(json.dumps(script, ensure_ascii=False), encoding='utf-8')
            run = subprocess.run([sys.executable, '-I', str(MS / 'engine/make_episode.py'), folder, '--check'],
                                 capture_output=True, cwd=MS, timeout=120)
            return run.returncode, run.stdout.decode('utf-8', 'replace')

    def test_valid_poses_pass(self):
        code, out = self.check({'pose': {'bo': ['sit', 'ghe'], 'con': ['kneel', 'bo']}})
        self.assertEqual(code, 0, out)
        code, out = self.check({'pose': {'bo': 'lie_front', 'con': ['bend', 'left']}})
        self.assertEqual(code, 0, out)

    def test_drawn_only_poses_need_a_drawing_for_the_costume(self):
        # a costume with no drawn poses (vest): a rig cannot fake a butt pose
        code, out = self.check({'pose': {'bo': ['butt', 'con']}}, costume='vest_den')
        self.assertEqual(code, 1)
        self.assertIn('chưa có hình dáng "butt"', out)
        script_costume = 'ao_ba_lo_trang'
        sprites = json.loads((MS / 'assets/rig/poses/poses.json').read_text(encoding='utf-8'))['items']
        self.assertTrue(any(i['costume'] == script_costume and i['pose'] == 'butt' for i in sprites))

    def test_bad_poses_are_reported(self):
        for pose, words in (({'bo': 'fly'}, 'pose sai'), ({'yta': 'sit'}, 'pose sai'), ({'bo': ['sit', 'nope']}, 'ghế'),
                            ({'bo': ['bend', 'up']}, 'hướng'), ({'bo': ['sit_ground', 'left']}, 'không nhận')):
            code, out = self.check({'pose': pose})
            self.assertEqual(code, 1, pose)
            self.assertIn(words, out, pose)


if __name__ == '__main__':
    unittest.main()
