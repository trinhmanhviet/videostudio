"""Owner-uploaded accessory variants in the shared renderer wardrobe."""
import copy
import io
import json
import re
import threading
import uuid
from pathlib import Path

from PIL import Image, UnidentifiedImageError

WARDROBE_ROOT = Path(__file__).resolve().parents[1] / 'memestudio/assets/rig/wardrobe'
MAX_IMAGE_BYTES = 10 * 1024 * 1024
_LOCK = threading.RLock()


def load_wardrobe():
    with _LOCK:
        return json.loads((WARDROBE_ROOT / 'wardrobe.json').read_text(encoding='utf8'))


def accessory_image(asset_id):
    if not re.fullmatch(r'[a-z_][a-z0-9_]{0,63}', asset_id):
        raise KeyError(asset_id)
    item = next((i for i in load_wardrobe()['items']
                 if i['id'] == asset_id and i['kind'] != 'costume'), None)
    if item is None:
        raise KeyError(asset_id)
    path = (WARDROBE_ROOT / item['file']).resolve()
    if not path.is_relative_to(WARDROBE_ROOT.resolve()) or path.suffix.lower() != '.png' or not path.is_file():
        raise KeyError(asset_id)
    return item, path


def save_accessory_variant(asset_id, png_bytes):
    """Keep the uploaded bytes and all placement metadata; never change the roster."""
    if not png_bytes or len(png_bytes) > MAX_IMAGE_BYTES:
        raise ValueError('PNG phải có dung lượng từ 1 byte đến 10 MB')
    with _LOCK:
        original, _ = accessory_image(asset_id)
        try:
            with Image.open(io.BytesIO(png_bytes)) as im:
                if im.format != 'PNG':
                    raise ValueError('Chỉ nhận ảnh PNG')
                if list(im.size) != original['size']:
                    w, h = original['size']
                    raise ValueError(f'Giữ nguyên khung ảnh {w} × {h} pixel, không cắt hoặc đổi kích thước')
                if getattr(im, 'n_frames', 1) != 1:
                    raise ValueError('Chỉ nhận PNG tĩnh')
                im.verify()
            with Image.open(io.BytesIO(png_bytes)) as im:
                if im.convert('RGBA').getchannel('A').getextrema()[0] == 255:
                    raise ValueError('PNG phải giữ nền trong suốt; không tô nền trắng khi lưu từ Paint')
        except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as error:
            raise ValueError('Ảnh PNG không hợp lệ hoặc bị hỏng') from error

        item = copy.deepcopy(original)
        item['id'] = f'{asset_id[:25]}_edit_{uuid.uuid4().hex}'
        item['file'] = f'custom/{item["id"]}.png'
        catalog = load_wardrobe()
        catalog['items'].append(item)
        path = WARDROBE_ROOT / item['file']
        path.parent.mkdir(exist_ok=True)
        temp = WARDROBE_ROOT / f'wardrobe.{uuid.uuid4().hex}.tmp'
        created = False
        try:
            with path.open('xb') as output:
                created = True
                output.write(png_bytes)
            temp.write_text(json.dumps(catalog, ensure_ascii=False, indent=1), encoding='utf8')
            temp.replace(WARDROBE_ROOT / 'wardrobe.json')
        except Exception:
            if created:
                path.unlink(missing_ok=True)
            raise
        finally:
            temp.unlink(missing_ok=True)
        return item
